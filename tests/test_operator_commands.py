import hashlib
import io
import json
import os
import types

import pytest

from ferryclient.osc.v1 import misc
from ferryclient.osc.v1 import quota
from ferryclient.osc.v1 import support
from ferryclient.v1 import client as v1_client

BUNDLE_ID = "5f2b1c4d-0000-4000-8000-000000000001"
ARCHIVE = b"\x1f\x8b support bundle"
DIGEST = hashlib.sha256(ARCHIVE).hexdigest()


class FakeClient:
    def __init__(self, responses):
        self.calls = []
        self.responses = responses

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def call(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            value = self.responses.get(name, {})
            if isinstance(value, list):
                return value.pop(0)
            return value
        return call

    def support_bundle_archive(self, bundle_id, handle):
        self.calls.append(("support_bundle_archive", (bundle_id,), {}))
        handle.write(ARCHIVE)
        return self.responses.get("digest", DIGEST)

    def named(self, name):
        return [(a, k) for n, a, k in self.calls if n == name]

    def one(self, name):
        calls = self.named(name)
        assert len(calls) == 1, f"{name} not called once: {self.calls}"
        return calls[0]


def run(cls, argv, **responses):
    client = FakeClient(responses)
    app = types.SimpleNamespace(
        client_manager=types.SimpleNamespace(backup=client))
    cmd = cls(app=app, app_args=None)
    parsed = cmd.get_parser("openstack test").parse_args(argv)
    return client, cmd.take_action(parsed)


def test_quota_show_reads_the_callers_project_or_one_scope():
    client, _ = run(quota.ShowQuota, [])
    assert client.one("quota_show") == ((), {"project": None, "domain": None,
                                             "defaults": False})
    client, _ = run(quota.ShowQuota, ["--domain", "acme"])
    assert client.one("quota_show")[1]["domain"] == "acme"
    with pytest.raises(SystemExit):
        run(quota.ShowQuota, ["--domain", "acme", "--defaults"])


def test_quota_set_reads_sizes_and_lifts_a_limit():
    client, _ = run(quota.SetQuota,
                    ["--project", "b2f4", "--source-bytes", "5Ti",
                     "--resources", "unlimited", "--stored-bytes", "200G"])
    assert client.one("quota_set") == (
        ({"source_bytes": 5 << 40, "resources": -1,
          "stored_bytes": 200 << 30},),
        {"project": "b2f4", "domain": None, "defaults": False})

    client, _ = run(quota.SetQuota, ["--defaults", "--resources", "40"])
    assert client.one("quota_set") == (
        ({"resources": 40},),
        {"project": None, "domain": None, "defaults": True})

    for argv in (["--project", "b2f4"], ["--source-bytes", "5T"],
                 ["--project", "b2f4", "--source-bytes", "lots"],
                 ["--project", "b2f4", "--resources", "1.5"]):
        with pytest.raises(SystemExit):
            run(quota.SetQuota, argv)


def test_quota_unset_removes_one_scopes_row():
    client, result = run(quota.UnsetQuota, ["--domain", "acme"])
    assert client.one("quota_unset") == ((), {"project": None,
                                              "domain": "acme",
                                              "defaults": False})
    assert result is None
    with pytest.raises(SystemExit):
        run(quota.UnsetQuota, [])


def test_project_purge_names_the_project():
    client, (columns, values) = run(
        misc.PurgeProject, ["b2f4"],
        project_purge={"project_id": "b2f4", "plans": 2, "backups": 9})
    assert client.one("project_purge") == (("b2f4",), {})
    assert dict(zip(columns, values))["backups"] == 9


def test_support_bundle_dry_run_lists_and_collects_nothing():
    client, (columns, values) = run(
        support.CreateSupportBundle,
        ["--dry-run", "--since", "6d", "--plan", "web", "--project", "b2f4",
         "--hash-names"],
        plan_find="plan-web",
        support_bundle_create={"id": BUNDLE_ID, "state": "planned",
                               "manifest": {"files": 3}})
    assert client.one("support_bundle_create")[0][0] == {
        "since_seconds": 6 * 86400, "hash_names": True, "dry_run": True,
        "plan_id": "plan-web", "project_id": "b2f4"}
    assert not client.named("support_bundle_show")
    assert dict(zip(columns, values))["manifest"] == '{"files": 3}'


def test_support_bundle_waits_and_saves_a_verified_archive(tmp_path,
                                                           monkeypatch):
    monkeypatch.setattr(support.time, "sleep", lambda s: None)
    target = tmp_path / "bundle.tar.gz"
    names = tmp_path / "names.json"
    ready = {"id": BUNDLE_ID, "state": "ready", "sha256": DIGEST,
             "names": {"h1": "payments"}}
    client, (columns, values) = run(
        support.CreateSupportBundle,
        ["--hash-names", "--file", str(target), "--names-file", str(names)],
        support_bundle_create={"id": BUNDLE_ID, "state": "collecting"},
        support_bundle_show=[{"id": BUNDLE_ID, "state": "building"}, ready])
    assert client.one("support_bundle_create")[0][0] == {
        "since_seconds": 72 * 3600, "hash_names": True, "dry_run": False}
    assert len(client.named("support_bundle_show")) == 2
    assert target.read_bytes() == ARCHIVE
    assert json.loads(names.read_text()) == {"h1": "payments"}
    assert os.stat(names).st_mode & 0o777 == 0o600
    shown = dict(zip(columns, values))
    assert shown["file"] == str(target) and shown["names"] == str(names)


def test_support_bundle_refuses_an_archive_that_does_not_match(tmp_path):
    target = tmp_path / "bundle.tar.gz"
    with pytest.raises(SystemExit):
        run(support.ShowSupportBundle, [BUNDLE_ID, "--file", str(target)],
            support_bundle_show={"id": BUNDLE_ID, "state": "ready",
                                 "sha256": DIGEST},
            digest="0" * 64)
    assert not target.exists()


def test_support_bundle_stops_on_failure_and_on_timeout(monkeypatch):
    monkeypatch.setattr(support.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit) as stopped:
        run(support.CreateSupportBundle, ["--wait"],
            support_bundle_create={"id": BUNDLE_ID, "state": "collecting"},
            support_bundle_show=[{"id": BUNDLE_ID, "state": "failed",
                                  "error": "secret scan matched"}])
    assert str(stopped.value) == (
        f"support bundle {BUNDLE_ID} failed: secret scan matched")

    clock = iter([0, 0, 700])
    monkeypatch.setattr(support.time, "monotonic", lambda: next(clock))
    with pytest.raises(SystemExit) as stopped:
        run(support.CreateSupportBundle, ["--wait"],
            support_bundle_create={"id": BUNDLE_ID, "state": "collecting"},
            support_bundle_show=[{"id": BUNDLE_ID, "state": "collecting"}])
    assert "still collecting" in str(stopped.value)

    with pytest.raises(SystemExit):
        run(support.CreateSupportBundle, ["--since", "3 days"])


def test_support_bundle_show_without_a_file_only_shows(tmp_path):
    client, (columns, values) = run(
        support.ShowSupportBundle, [BUNDLE_ID],
        support_bundle_show={"id": BUNDLE_ID, "state": "collecting"})
    assert client.one("support_bundle_show") == ((BUNDLE_ID,), {})
    assert not client.named("support_bundle_archive")
    with pytest.raises(SystemExit):
        run(support.ShowSupportBundle,
            [BUNDLE_ID, "--file", str(tmp_path / "x")],
            support_bundle_show={"id": BUNDLE_ID, "state": "collecting"})


def test_key_export_writes_the_envelope_to_a_file(tmp_path):
    target = tmp_path / "key.json"
    envelope = {"domain": "default", "wrapped": "abc"}
    client, (columns, values) = run(
        misc.ExportDomainKey,
        ["--repository", "cold", "--domain", "default", "--passphrase", "pw",
         "--file", str(target)],
        key_export={"fingerprint": "fp", "envelope": envelope})
    assert json.loads(target.read_text()) == envelope
    assert os.stat(target).st_mode & 0o777 == 0o600
    assert dict(zip(columns, values))["envelope"] == str(target)


def test_key_import_reads_the_envelope_from_a_file(tmp_path):
    source = tmp_path / "key.json"
    source.write_text('{"domain": "default"}')
    client, _ = run(misc.ImportDomainKey,
                    ["--repository", "cold", "--domain", "default",
                     "--passphrase", "pw", "--file", str(source)])
    assert client.one("key_import")[0] == (
        "cold", {"domain": "default", "passphrase": "pw",
                 "envelope": {"domain": "default"}})
    with pytest.raises(SystemExit):
        run(misc.ImportDomainKey,
            ["--repository", "cold", "--domain", "default",
             "--passphrase", "pw", "--envelope-file", str(source)])


class RecordingClient(v1_client.Client):
    def __init__(self):
        self.sent = []
        self._timeout = None
        self._base = ""

    def request(self, method, path, body=None, params=None):
        self.sent.append((method, path, body, params))
        return None

    def last(self):
        return self.sent[-1]


def test_the_quota_purge_and_support_routes():
    client = RecordingClient()
    client.quota_show()
    assert client.last() == ("GET", "/v1/quotas", None, None)
    client.quota_show(project="b2f4")
    assert client.last() == ("GET", "/v1/quotas/projects/b2f4", None, None)
    client.quota_set({"resources": 4}, domain="acme")
    assert client.last() == ("PUT", "/v1/quotas/domains/acme",
                             {"resources": 4}, None)
    client.quota_unset(defaults=True)
    assert client.last() == ("DELETE", "/v1/quotas/defaults", None, None)
    client.project_purge("b2f4")
    assert client.last() == ("POST", "/v1/projects/b2f4/purge", None, None)
    client.support_bundle_create({"dry_run": True})
    assert client.last() == ("POST", "/v1/support-bundles",
                             {"dry_run": True}, None)
    client.support_bundle_show(BUNDLE_ID)
    assert client.last() == ("GET", f"/v1/support-bundles/{BUNDLE_ID}",
                             None, None)


def test_an_archive_is_streamed_and_hashed():
    client = RecordingClient()
    requested = []

    def request(url, method, **kwargs):
        requested.append((url, method, kwargs.get("stream")))
        return types.SimpleNamespace(
            status_code=200,
            iter_content=lambda chunk_size: iter([ARCHIVE[:5], ARCHIVE[5:]]))

    client.http = types.SimpleNamespace(request=request)
    handle = io.BytesIO()
    assert client.support_bundle_archive(BUNDLE_ID, handle) == DIGEST
    assert handle.getvalue() == ARCHIVE
    assert requested == [(f"/v1/support-bundles/{BUNDLE_ID}/archive", "GET",
                          True)]
