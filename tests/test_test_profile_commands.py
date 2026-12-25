import pathlib
import types

import pytest

from ferryclient.osc.v1 import testprofile
from ferryclient.v1 import client as v1_client

TEST_PROFILE_ID = "44444444-4444-4444-8444-444444444444"
PROJECT_ID = "5b6c7d8e9f0a4b1c8d2e3f4a5b6c7d8e"
PROFILE = {"id": TEST_PROFILE_ID, "name": "dr-lab", "project_id": PROJECT_ID,
          "network_cidrs": ["10.250.0.0/16"], "strict": True,
          "jump_host": True, "max_duration": 5400000000000,
          "permitted_checks": ["tcp", "http"],
          "isolation_canaries": ["10.0.0.10:5432"],
          "created_at": "2026-10-03T09:00:00Z",
          "updated_at": "2026-10-03T09:00:00Z"}


class FakeClient:
    def __init__(self, responses):
        self.calls = []
        self.responses = responses

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def call(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return self.responses.get(name, {})
        return call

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


def test_list_shows_the_duration_the_way_it_is_typed():
    client, (columns, rows) = run(testprofile.ListTestProfile, [],
                                  test_profile_list=[PROFILE])
    assert client.one("test_profile_list") == ((), {})
    row = dict(zip(columns, rows[0]))
    assert row["Max Duration"] == "1h30m0s"
    assert row["Project ID"] == PROJECT_ID
    assert row["Canaries"] == '["10.0.0.10:5432"]'

    _, (columns, rows) = run(testprofile.ListTestProfile, ["-f", "json"],
                             test_profile_list=[PROFILE])
    assert dict(zip(columns, rows[0]))["max_duration"] == 5400000000000


def test_create_sends_only_what_it_was_given():
    client, (columns, values) = run(
        testprofile.CreateTestProfile,
        ["dr-lab", "--target-project", PROJECT_ID,
         "--network-cidr", "10.250.0.0/16", "--network-cidr", "10.251.0.0/16"],
        test_profile_create=PROFILE)
    assert client.one("test_profile_create") == ((
        {"name": "dr-lab", "project_id": PROJECT_ID,
         "network_cidrs": ["10.250.0.0/16", "10.251.0.0/16"]},), {})
    shown = dict(zip(columns, values))
    assert shown["id"] == TEST_PROFILE_ID and shown["max_duration"] == "1h30m0s"


def test_create_sends_every_field():
    client, _ = run(
        testprofile.CreateTestProfile,
        ["dr-lab", "--target-project", PROJECT_ID,
         "--network-cidr", "10.250.0.0/16",
         "--no-strict", "--jump-host", "--jump-host-image", "ferry-probe",
         "--jump-host-flavor", "m1.small", "--max-duration", "2h",
         "--permitted-check", "tcp", "--isolation-canary", "10.0.0.10:5432",
         "--isolation-canary", "db.prod.internal:443"],
        test_profile_create=PROFILE)
    assert client.one("test_profile_create")[0][0] == {
        "name": "dr-lab", "project_id": PROJECT_ID,
        "network_cidrs": ["10.250.0.0/16"], "strict": False,
        "jump_host": True, "jump_host_image": "ferry-probe",
        "jump_host_flavor": "m1.small", "max_duration": "2h",
        "permitted_checks": ["tcp"],
        "isolation_canaries": ["10.0.0.10:5432", "db.prod.internal:443"]}


@pytest.mark.parametrize("argv", [
    ["dr-lab", "--network-cidr", "10.250.0.0/16"],
    ["dr-lab", "--target-project", PROJECT_ID],
    ["dr-lab", "--target-project", PROJECT_ID,
     "--network-cidr", "10.250.0.0/16", "--permitted-check", "icmp"],
    ["dr-lab", "--target-project", PROJECT_ID,
     "--network-cidr", "10.250.0.0/16", "--strict", "--no-strict"],
    ["dr-lab", "--project", PROJECT_ID, "--network-cidr", "10.250.0.0/16"],
    ["dr-lab", "--target-project", PROJECT_ID,
     "--network-cidr", "10.250.0.0/16", "--no-isolation-canary"],
])
def test_create_refuses_what_it_cannot_send(argv):
    with pytest.raises(SystemExit):
        run(testprofile.CreateTestProfile, argv)


def test_set_changes_only_the_options_given():
    client, _ = run(testprofile.SetTestProfile,
                    ["--no-jump-host", "--max-duration", "168h", "dr-lab"],
                    test_profile_update=PROFILE)
    assert client.one("test_profile_update") == ((
        "dr-lab", {"jump_host": False, "max_duration": "168h"}), {})

    client, _ = run(testprofile.SetTestProfile,
                    ["--name", "dr-lab-2", "--permitted-check", "http",
                     TEST_PROFILE_ID], test_profile_update=PROFILE)
    assert client.one("test_profile_update") == ((
        TEST_PROFILE_ID, {"name": "dr-lab-2", "permitted_checks": ["http"]}), {})


def test_unset_clears_the_canaries_and_the_jump_host_choices():
    client, _ = run(testprofile.UnsetTestProfile,
                    ["--isolation-canary", "--jump-host-image",
                     "--jump-host-flavor", "dr-lab"],
                    test_profile_update=PROFILE)
    assert client.one("test_profile_update") == ((
        "dr-lab", {"isolation_canaries": [], "jump_host_image": "",
                   "jump_host_flavor": ""}), {})


@pytest.mark.parametrize("cls", ["SetTestProfile", "UnsetTestProfile"])
def test_set_with_nothing_to_change_sends_nothing(cls):
    client = FakeClient({})
    app = types.SimpleNamespace(
        client_manager=types.SimpleNamespace(backup=client))
    cmd = getattr(testprofile, cls)(app=app, app_args=None)
    with pytest.raises(SystemExit):
        cmd.take_action(cmd.get_parser("openstack test").parse_args(
            [TEST_PROFILE_ID]))
    assert client.calls == []


def test_delete_takes_several():
    client, _ = run(testprofile.DeleteTestProfile, ["dr-lab", TEST_PROFILE_ID])
    assert client.named("test_profile_delete") == [
        (("dr-lab",), {}), ((TEST_PROFILE_ID,), {})]


def test_the_test_profile_help_speaks_of_test_networks():
    for cls in (testprofile.ListTestProfile, testprofile.CreateTestProfile,
                testprofile.SetTestProfile, testprofile.UnsetTestProfile,
                testprofile.DeleteTestProfile):
        text = cls(app=None, app_args=None).get_parser(
            "openstack test").format_help()
        doc = cls.__doc__.lower()
        assert "test profile" in doc
        assert "bubble" not in text.lower() and "bubble" not in doc


class RecordingClient(v1_client.Client):
    def __init__(self):
        self.sent = []
        self._timeout = None
        self._base = ""

    def request(self, method, path, body=None, params=None):
        self.sent.append((method, path, body, params))
        if method == "GET" and path == "/v1/test-profiles":
            return {"items": [{"id": TEST_PROFILE_ID, "name": "dr-lab"}],
                    "limit": 50}
        return None

    def last(self):
        return self.sent[-1]


def test_the_test_profile_routes():
    client = RecordingClient()
    assert client.test_profile_list() == [{"id": TEST_PROFILE_ID,
                                           "name": "dr-lab"}]
    assert client.last() == ("GET", "/v1/test-profiles", None, None)

    client.test_profile_create({"name": "dr-lab"})
    assert client.last() == ("POST", "/v1/test-profiles",
                             {"name": "dr-lab"}, None)

    client.test_profile_update("dr-lab", {"strict": False})
    assert client.last() == ("PATCH", f"/v1/test-profiles/{TEST_PROFILE_ID}",
                             {"strict": False}, None)

    client.sent = []
    client.test_profile_delete(TEST_PROFILE_ID)
    assert client.sent == [("DELETE", f"/v1/test-profiles/{TEST_PROFILE_ID}",
                            None, None)]

    source = pathlib.Path(v1_client.__file__).read_text()
    assert "bubble" not in source
