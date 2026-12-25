# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
import json
import pathlib
import types

import pytest

from ferryclient import exceptions
from ferryclient.osc.v1 import backup
from ferryclient.osc.v1 import hold
from ferryclient.osc.v1 import misc
from ferryclient.osc.v1 import plan
from ferryclient.osc.v1 import policy
from ferryclient.osc.v1 import repository
from ferryclient.osc.v1 import restore
from ferryclient.osc.v1 import vault
from ferryclient.v1 import client as v1_client

POLICY_ID = "11111111-1111-4111-8111-111111111111"
PLAN_ID = "22222222-2222-4222-8222-222222222222"
OTHER_POLICY_ID = "55555555-5555-4555-8555-555555555555"
REPO_ID = "66666666-6666-4666-8666-666666666666"
VAULT_ID = "77777777-7777-4777-8777-777777777777"
BACKUP_ID = "88888888-8888-4888-8888-888888888888"
SITE_ID = "99999999-9999-4999-8999-999999999999"
LOCAL_SITE_ID = "aaaaaaaa-0000-4000-8000-000000000001"

RETIRED_PLAN_FIELDS = ("schedule", "jitter", "window_start", "window_end",
                       "intent", "placement_pin")

RETIRED_PLAN_FLAGS = ("--schedule", "--jitter", "--window-start",
                      "--window-end", "--daily", "--weekly",
                      "--monthly", "--yearly", "--immutable",
                      "--instant-restore-within", "--rpo-target",
                      "--placement-pin")


class FakeClient:
    def __init__(self):
        self.calls = []

    def _record(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))

    def named(self, name):
        return [(a, k) for n, a, k in self.calls if n == name]

    def one(self, name):
        calls = self.named(name)
        assert len(calls) == 1, f"{name} not called once: {self.calls}"
        return calls[0]

    def policy_find(self, ref):
        self._record("policy_find", ref)
        return POLICY_ID

    def plan_find(self, ref):
        self._record("plan_find", ref)
        return PLAN_ID

    def vault_find(self, ref):
        self._record("vault_find", ref)
        return VAULT_ID

    def vault_list(self, **filters):
        self._record("vault_list", **filters)
        return [{"id": VAULT_ID, "name": "Immutable", "immutable": True,
                 "summary": "A backup taken here by hand is kept from a day "
                            "to 90 days."}]

    def vault_show(self, ref):
        self._record("vault_show", ref)
        return {"id": VAULT_ID, "name": "Immutable"}

    def repository_find(self, ref):
        self._record("repository_find", ref)
        return "repo-" + ref

    def site_find(self, ref):
        self._record("site_find", ref)
        return "site-" + ref

    def policy_list(self, **filters):
        self._record("policy_list", **filters)
        return [{"id": POLICY_ID, "name": "gold", "state": "active",
                 "mandatory": True, "summary": "every hour; kept two days"}]

    def policy_show(self, ref, **params):
        self._record("policy_show", ref, **params)
        return {"id": POLICY_ID, "name": "gold"}

    def policy_create(self, body):
        self._record("policy_create", body)
        return {"id": POLICY_ID, "name": body.get("name")}

    def policy_update(self, ref, body, apply_to_existing=False):
        self._record("policy_update", ref, body,
                     apply_to_existing=apply_to_existing)

    def policy_assign(self, ref, body):
        self._record("policy_assign", ref, body)
        return {"id": POLICY_ID, "name": "gold"}

    def policy_unassign(self, ref, body):
        self._record("policy_unassign", ref, body)
        return {"id": POLICY_ID, "name": "gold"}

    def policy_deprecate(self, ref):
        self._record("policy_deprecate", ref)
        return {"id": POLICY_ID, "state": "deprecated"}

    def policy_retire(self, ref, successor=None):
        self._record("policy_retire", ref, successor=successor)
        return {"id": POLICY_ID, "state": "retired"}

    def plan_list(self, **filters):
        self._record("plan_list", **filters)
        return [{"id": PLAN_ID, "name": "nightly", "enabled": True,
                 "resource_kind": "volume",
                 "next_run_at": "2026-09-13T02:00:00Z",
                 "blockers": ["backup_repository_gone"],
                 "policy": {"id": POLICY_ID, "name": "gold",
                            "summary": "every hour"}}]

    def plan_create(self, body):
        self._record("plan_create", body)
        return {"id": PLAN_ID}

    def plan_update(self, ref, body):
        self._record("plan_update", ref, body)

    def plan_show(self, ref):
        return {"id": PLAN_ID, "labels": {"env": "prod", "team": "payments"}}

    def plan_undelete(self, ref):
        self._record("plan_undelete", ref)
        return {"id": PLAN_ID, "deleted_at": None}

    def plan_missed_backups(self, ref, **filters):
        self._record("plan_missed_backups", ref, **filters)
        return [{"scheduled_for": "2026-09-12T02:00:00Z",
                 "deadline": "2026-09-12T04:00:00Z",
                 "reason": "start_within_elapsed",
                 "recorded_at": "2026-09-12T04:00:01Z"}]

    def plan_exceptions(self, ref):
        self._record("plan_exceptions", ref)
        return [{"resource_id": "vol-1", "resource_kind": "volume",
                 "disposition": "refused", "reason": "non_rbd_backend"},
                {"resource_id": "inst-1", "resource_kind": "instance",
                 "disposition": "at_cost", "reason": "local_disk_via_compute",
                 "detail": "root read through the compute agent"},
                {"resource_id": "vol-2", "resource_kind": "volume",
                 "disposition": "degraded", "reason": "fast_diff_unavailable"}]

    def resource_list(self, **filters):
        self._record("resource_list", **filters)
        return [{"id": "vol-1", "kind": "volume", "protectable": False,
                 "exception": {"resource_id": "vol-1",
                               "resource_kind": "volume",
                               "disposition": "refused",
                               "reason": "non_rbd_backend"}},
                {"id": "vol-2", "kind": "volume", "protectable": True}]

    def backup_create(self, body):
        self._record("backup_create", body)
        return {"backup_id": "backup", "job_id": "job"}

    def backup_verify(self, backup_id):
        self._record("backup_verify", backup_id)
        return {"id": "job", "kind": "verify", "state": "pending",
                "backup_id": backup_id}

    def backup_list(self, **filters):
        self._record("backup_list", **filters)
        return [{"id": BACKUP_ID, "plan_id": PLAN_ID, "state": "committed",
                 "copies": "both"}]

    def backup_undelete(self, backup_id):
        self._record("backup_undelete", backup_id)
        return {"id": backup_id, "state": "committed"}

    def vault_create(self, body):
        self._record("vault_create", body)
        return {"id": VAULT_ID, "name": body.get("name")}

    def vault_update(self, ref, body):
        self._record("vault_update", ref, body)
        return {"id": VAULT_ID}

    def vault_delete(self, ref):
        self._record("vault_delete", ref)

    def restore_create(self, body):
        self._record("restore_create", body)
        return {"id": "restore", "job_id": "job"}

    def attachment_create(self, body):
        self._record("attachment_create", body)
        return {"id": "attachment", "job_id": "job"}

    def repository_create(self, body):
        self._record("repository_create", body)
        return {"id": "repo", "name": body.get("name")}

    def repository_update(self, ref, body):
        self._record("repository_update", ref, body)

    def legal_hold_create(self, body):
        self._record("legal_hold_create", body)
        return {"id": "hold", "active": True}

    def legal_hold_list(self, **filters):
        self._record("legal_hold_list", **filters)
        return [{"id": "hold", "scope": "plan", "target_id": PLAN_ID,
                 "reason": "litigation", "active": True}]

    def legal_hold_delete(self, hold_id):
        self._record("legal_hold_delete", hold_id)

    def coverage(self, **params):
        self._record("coverage", **params)
        return {"generated_at": "2026-09-12T00:00:00Z", "projects": []}

    def retention_simulate(self, body):
        self._record("retention_simulate", body)
        return {"policy_id": POLICY_ID, "kept": 3, "expired": 1}


def run(cls, argv):
    client = FakeClient()
    app = types.SimpleNamespace(
        client_manager=types.SimpleNamespace(backup=client))
    cmd = cls(app=app, app_args=None)
    parsed = cmd.get_parser("openstack test").parse_args(argv)
    return client, cmd.take_action(parsed)


FULL_POLICY = [
    "gold",
    "--description", "hourly, a month of dailies",
    "--visibility", "assigned",
    "--mandatory",
    "--every", "1h",
    "--at", "02:00",
    "--window-start", "22:00",
    "--window-end", "06:00",
    "--jitter", "30m",
    "--start-within", "2h",
    "--keep-all", "48h",
    "--keep-daily", "30",
    "--keep-weekly", "12",
    "--keep-monthly", "12",
    "--keep-yearly", "7",
    "--calendar", "week=sunday",
    "--calendar", "month=first",
    "--calendar", "year=january",
    "--backup-repository", "s3-frankfurt",
    "--instant-repository", "ceph-tier-fra",
    "--instant-within", "168h",
    "--copy-repository", "s3-bucharest",
    "--copy-keep", "daily=7",
    "--copy-keep", "monthly=12",
    "--recovery-site", "cloud-b",
    "--recovery-tier", "warm",
    "--transport", "repository",
    "--rpo-target", "1h",
    "--rto-target", "30m",
    "--test-every", "720h",
    "--verify-every", "720h",
]


def test_policy_create_sends_the_whole_spec():
    client, _ = run(policy.CreatePolicy, FULL_POLICY)
    (args, _kwargs) = client.one("policy_create")
    assert args[0] == {
        "name": "gold",
        "description": "hourly, a month of dailies",
        "visibility": "assigned",
        "mandatory": True,
        "spec": {
            "schedule": {"every": "1h", "at": "02:00",
                         "window_start": "22:00", "window_end": "06:00",
                         "jitter": "30m", "start_within": "2h"},
            "keep": {"all": "48h", "daily": 30, "weekly": 12, "monthly": 12,
                     "yearly": 7,
                     "calendar": {"week": "sunday", "month": "first",
                                  "year": "january"}},
            "tiers": {
                "backup": {"repository_id": "repo-s3-frankfurt"},
                "instant": {"repository_id": "repo-ceph-tier-fra",
                            "within": "168h"},
                "copy": {"repository_id": "repo-s3-bucharest",
                         "keep": {"daily": 7, "monthly": 12}},
            },
            "recovery": {
                "site_id": "site-cloud-b",
                "tier": "warm", "transport": "repository",
                "rpo_target": "1h", "rto_target": "30m",
                "test": {"every": "720h"},
            },
            "verify": {"every": "720h"},
        },
    }


def test_policy_transport_reaches_the_recovery_section():
    client, _ = run(policy.CreatePolicy,
                    ["platinum", "--every", "1h", "--backup-repository",
                     "cold", "--recovery-tier", "hot",
                     "--transport", "rbd-mirror"])
    recovery = client.one("policy_create")[0][0]["spec"]["recovery"]
    assert recovery == {"tier": "hot", "transport": "rbd-mirror"}

    client, _ = run(policy.SetPolicy, ["gold", "--transport", "repository"])
    assert client.one("policy_update")[0][1] == {
        "spec": {"recovery": {"transport": "repository"}}}

    client, _ = run(policy.CreatePolicy,
                    ["bronze", "--every", "24h", "--backup-repository",
                     "cold", "--recovery-tier", "cold"])
    assert "transport" not in \
        client.one("policy_create")[0][0]["spec"]["recovery"]

    for cls, argv in ((policy.CreatePolicy,
                       ["gold", "--every", "1h", "--backup-repository",
                        "cold"]),
                      (policy.SetPolicy, ["gold"])):
        for old in ("--recovery-rung", "--rung"):
            with pytest.raises(SystemExit):
                run(cls, argv + [old, "warm"])

    with pytest.raises(SystemExit):
        run(policy.CreatePolicy,
            ["gold", "--every", "1h", "--backup-repository", "cold",
             "--transport", "snapshot"])


def test_policy_test_failover_has_only_a_cadence():
    client, _ = run(policy.CreatePolicy,
                    ["gold", "--every", "1h", "--backup-repository", "cold",
                     "--test-every", "720h"])
    recovery = client.one("policy_create")[0][0]["spec"]["recovery"]
    assert recovery == {"test": {"every": "720h"}}
    for cls, argv in ((policy.CreatePolicy,
                       ["gold", "--every", "1h", "--backup-repository",
                        "cold"]),
                      (policy.SetPolicy, ["gold"])):
        with pytest.raises(SystemExit):
            run(cls, argv + ["--test-bubble-policy",
                             "44444444-4444-4444-8444-444444444444"])


def test_policy_create_durations_stay_strings_and_counts_stay_integers():
    client, _ = run(policy.CreatePolicy,
                    ["bronze", "--every", "24h", "--keep-all", "48h",
                     "--keep-daily", "7", "--backup-repository", "cold",
                     "--copy-repository", "far", "--copy-keep", "all=72h",
                     "--copy-keep", "daily=7", "--calendar", "week=0"])
    spec = client.one("policy_create")[0][0]["spec"]
    assert spec["schedule"]["every"] == "24h"
    assert spec["keep"]["all"] == "48h"
    assert spec["keep"]["daily"] == 7
    assert spec["keep"]["calendar"] == {"week": "0"}
    assert "anchors" not in spec["keep"]
    assert spec["tiers"]["copy"]["keep"] == {"all": "72h", "daily": 7}


def test_the_calendar_is_no_longer_called_anchors():
    for cls, argv in ((policy.CreatePolicy,
                       ["gold", "--every", "1h", "--backup-repository",
                        "cold"]),
                      (policy.SetPolicy, ["gold"]),
                      (misc.SimulateRetention, ["--policy", "gold"])):
        for old in ("--anchor", "--anchors"):
            with pytest.raises(SystemExit):
                run(cls, argv + [old, "week=sunday"])


def test_policy_create_needs_a_cadence_and_a_repository():
    with pytest.raises(SystemExit):
        run(policy.CreatePolicy, ["gold"])
    with pytest.raises(SystemExit):
        run(policy.CreatePolicy, ["gold", "--every", "1h"])
    with pytest.raises(SystemExit):
        run(policy.CreatePolicy,
            ["gold", "--every", "1h", "--cron", "0 2 * * *",
             "--backup-repository", "cold"])


def test_policy_set_sends_the_edit_and_the_apply_flag():
    client, _ = run(policy.SetPolicy,
                    ["gold", "--keep-all", "72h", "--keep-daily", "30",
                     "--apply"])
    args, kwargs = client.one("policy_update")
    assert args[0] == "gold"
    assert args[1] == {"spec": {"keep": {"all": "72h", "daily": 30}}}
    assert kwargs["apply_to_existing"] is True
    with pytest.raises(SystemExit):
        run(policy.SetPolicy, ["gold", "--keep-all", "72h",
                               "--apply-to-existing"])


def test_policy_set_without_apply_leaves_existing_backups_alone():
    client, _ = run(policy.SetPolicy, ["gold", "--no-mandatory"])
    args, kwargs = client.one("policy_update")
    assert args[1] == {"mandatory": False}
    assert kwargs["apply_to_existing"] is False
    with pytest.raises(SystemExit):
        run(policy.SetPolicy, ["gold", "--not-mandatory"])


def test_policy_set_refuses_an_empty_edit():
    with pytest.raises(SystemExit):
        run(policy.SetPolicy, ["gold"])
    with pytest.raises(SystemExit):
        run(policy.UnsetPolicy, ["gold"])


def test_policy_unset_clears_the_optional_blocks():
    client, _ = run(policy.UnsetPolicy,
                    ["gold", "--instant-repository", "--copy-repository",
                     "--recovery", "--verify"])
    assert client.one("policy_update") == (
        ("gold", {"spec": {"clear_instant_tier": True,
                           "clear_copy_tier": True, "clear_recovery": True,
                           "clear_verify": True}}),
        {"apply_to_existing": False})
    client, _ = run(policy.UnsetPolicy, ["gold", "--copy-repository"])
    assert client.one("policy_update")[0][1] == {
        "spec": {"clear_copy_tier": True}}
    for old in ("--instant-tier", "--clear-instant-tier", "--clear-verify"):
        with pytest.raises(SystemExit):
            run(policy.SetPolicy, ["gold", old])


def test_policy_assign_and_unassign_take_their_own_routes():
    client, _ = run(policy.AssignPolicy,
                    ["gold", "--project", "b2f4", "--domain", "acme"])
    args, kwargs = client.one("policy_assign")
    assert args == ("gold", {"projects": ["b2f4"], "domains": ["acme"]})
    assert kwargs == {}
    assert client.named("policy_unassign") == []

    client, _ = run(policy.UnassignPolicy, ["gold", "--project", "b2f4"])
    assert client.one("policy_unassign") == (
        ("gold", {"projects": ["b2f4"]}), {})
    assert client.named("policy_assign") == []

    with pytest.raises(SystemExit):
        run(policy.AssignPolicy, ["gold", "--project", "b2f4", "--remove"])


@pytest.mark.parametrize("cls", [policy.AssignPolicy, policy.UnassignPolicy])
def test_policy_assign_needs_a_target(cls):
    with pytest.raises(SystemExit):
        run(cls, ["gold"])


def test_policy_retire_resolves_a_successor_by_name():
    client, _ = run(policy.RetirePolicy, ["gold", "--successor", "platinum"])
    assert client.one("policy_retire")[1]["successor"] == "platinum"
    client, _ = run(policy.DeprecatePolicy, ["gold"])
    assert client.one("policy_deprecate")[0] == ("gold",)


def test_policy_list_withholds_what_a_tenant_may_not_see():
    for withheld in ("tiers", "spec", "assigned_to", "recovery",
                     "repository_id", "plan_count"):
        assert withheld not in policy.COLUMNS
    client, (columns, rows) = run(policy.ListPolicy,
                                  ["--status", "active", "--blocked"])
    assert columns == ("ID", "Name", "Status", "Mandatory", "Summary")
    assert "Sentence" not in columns
    assert rows[0][columns.index("Summary")] == "every hour; kept two days"
    filters = client.one("policy_list")[1]
    assert filters["blocked"] == "true"
    assert filters["state"] == "active"
    assert "unsatisfied" not in filters

    for old in (["--unsatisfied"], ["--state", "active"]):
        with pytest.raises(SystemExit):
            run(policy.ListPolicy, old)


def test_policy_list_can_be_read_as_a_tenant_would_see_it():
    client, _ = run(policy.ListPolicy, ["--view", "tenant"])
    filters = client.one("policy_list")[1]
    assert filters["view"] == "tenant"
    assert "scope" not in filters
    client, _ = run(policy.ShowPolicy, ["gold", "--view", "tenant"])
    assert client.one("policy_show")[1] == {"view": "tenant"}
    for cls, argv in ((policy.ListPolicy, []), (policy.ShowPolicy, ["gold"])):
        with pytest.raises(SystemExit):
            run(cls, argv + ["--scope", "tenant"])


def test_plan_create_names_a_policy_and_nothing_the_policy_owns():
    client, _ = run(plan.CreatePlan,
                    ["nightly", "--resource-kind", "volume",
                     "--resource", "vol-1", "--policy", "gold"])
    body = client.one("plan_create")[0][0]
    assert body == {"name": "nightly", "resource_kind": "volume",
                    "resource_ids": ["vol-1"], "policy_id": POLICY_ID}
    for field in RETIRED_PLAN_FIELDS:
        assert field not in body


def test_a_plan_states_its_own_consistency():
    client, _ = run(plan.CreatePlan,
                    ["nightly", "--resource-kind", "volume",
                     "--resource", "vol-1", "--policy", "gold",
                     "--consistency", "crash"])
    assert client.one("plan_create")[0][0]["consistency"] == "crash"
    client, _ = run(plan.SetPlan, ["nightly", "--consistency", "filesystem"])
    assert client.one("plan_update")[0][1] == {"consistency": "filesystem"}


def test_a_policy_takes_no_consistency():
    with pytest.raises(SystemExit):
        run(policy.CreatePolicy, FULL_POLICY + ["--consistency", "filesystem"])


def test_plan_create_refuses_every_retired_flag():
    for flag in RETIRED_PLAN_FLAGS:
        with pytest.raises(SystemExit):
            run(plan.CreatePlan,
                ["nightly", "--resource-kind", "volume", "--resource", "v",
                 "--policy", "gold", flag, "x"])


def test_plan_create_requires_a_policy():
    with pytest.raises(SystemExit):
        run(plan.CreatePlan,
            ["nightly", "--resource-kind", "volume", "--resource", "v"])


def test_plan_create_sends_labels_exclusions_and_a_coverage_acceptance():
    client, _ = run(plan.CreatePlan,
                    ["nightly", "--resource-kind", "instance",
                     "--resource", "inst-1", "--policy", "gold",
                     "--encryption", "barbican",
                     "--exclude-disk", "vol-9:scsi0",
                     "--exclude-disk", "vol-10",
                     "--property", "app=payments", "--property", "tier=1",
                     "--accept-partial-coverage", "sha256:abc"])
    body = client.one("plan_create")[0][0]
    assert body["labels"] == {"app": "payments", "tier": "1"}
    assert body["excluded_disks"] == [{"resource_id": "vol-9",
                                       "locator": "scsi0"},
                                      {"resource_id": "vol-10"}]
    assert body["partial_coverage"] == {"accept": True, "digest": "sha256:abc"}
    assert body["encryption"] == "barbican"
    with pytest.raises(SystemExit):
        run(plan.CreatePlan,
            ["nightly", "--resource-kind", "volume", "--resource", "v",
             "--policy", "gold", "--label", "app=payments"])


def test_plan_set_replaces_the_disks_left_out_and_unset_protects_all():
    client, _ = run(plan.SetPlan, ["nightly", "--exclude-disk", "vol-9:scsi0",
                                   "--exclude-disk", "vol-10"])
    assert client.one("plan_update")[0][1] == {"excluded_disks": [
        {"resource_id": "vol-9", "locator": "scsi0"},
        {"resource_id": "vol-10"}]}

    client, _ = run(plan.UnsetPlan, ["nightly", "--exclude-disk"])
    assert client.one("plan_update")[0] == ("nightly", {"excluded_disks": []})
    client, _ = run(plan.UnsetPlan, ["nightly", "--consistency"])
    assert client.one("plan_update")[0] == ("nightly", {"consistency": ""})
    client, _ = run(plan.UnsetPlan, ["nightly", "--resource"])
    assert client.one("plan_update")[0] == ("nightly", {"resource_ids": []})
    client, _ = run(plan.SetPlan, ["nightly", "--resource", "inst-2",
                                   "--resource", "inst-3"])
    assert client.one("plan_update")[0][1] == {"resource_ids": ["inst-2",
                                                                "inst-3"]}
    with pytest.raises(SystemExit):
        run(plan.UnsetPlan, ["nightly"])
    with pytest.raises(SystemExit):
        run(plan.SetPlan, ["nightly", "--exclude-disk", ":scsi0"])


def test_plan_set_and_unset_property_send_the_whole_label_set():
    client, _ = run(plan.SetPlan, ["nightly", "--property", "env=staging",
                                   "--property", "tier=gold"])
    assert client.one("plan_update")[0][1] == {"labels": {
        "env": "staging", "team": "payments", "tier": "gold"}}

    client, _ = run(plan.UnsetPlan, ["nightly", "--property", "team"])
    assert client.one("plan_update")[0] == ("nightly", {"labels": {
        "env": "prod"}})


def test_plan_set_moves_the_plan_to_another_policy():
    client, _ = run(plan.SetPlan, ["nightly", "--policy", "platinum"])
    args = client.one("plan_update")[0]
    assert args[1] == {"policy_id": POLICY_ID}
    assert client.one("policy_find")[0] == ("platinum",)


def test_plan_set_refuses_every_retired_flag():
    for flag in RETIRED_PLAN_FLAGS:
        with pytest.raises(SystemExit):
            run(plan.SetPlan, ["nightly", flag, "x"])


def test_plan_list_shows_a_policy_name_rather_than_a_uuid():
    _client, (columns, rows) = run(plan.ListPlan, [])
    assert columns == ("ID", "Name", "Enabled", "Resource Kind", "Policy",
                       "Next Run", "Blockers")
    assert rows[0][columns.index("Policy")] == "gold"
    assert rows[0][columns.index("Blockers")] == '["backup_repository_gone"]'
    assert "Unsatisfied" not in columns
    assert "Status" not in columns

    _client, (columns, rows) = run(plan.ListPlan, ["-f", "json"])
    assert columns == plan.COLUMNS
    assert rows[0][columns.index("blockers")] == ["backup_repository_gone"]


def test_plan_undelete_lifts_a_soft_delete():
    client, _ = run(plan.UndeletePlan, [PLAN_ID])
    assert client.one("plan_undelete")[0] == (PLAN_ID,)
    assert not hasattr(plan, "RestorePlan")


def test_plan_missed_backups_report_why_a_backup_never_ran():
    client, (columns, rows) = run(plan.ListPlanMissedBackup,
                                  ["nightly", "--limit", "5"])
    assert columns == ("Scheduled For", "Deadline", "Reason", "Recorded At")
    assert rows[0][columns.index("Reason")] == "start_within_elapsed"
    assert client.one("plan_missed_backups")[1]["limit"] == 5


def test_plan_exceptions_show_each_disposition():
    client, (columns, rows) = run(plan.ListPlanException, ["nightly"])
    assert columns == ("Resource ID", "Resource Kind", "Disposition",
                       "Reason", "Detail")
    assert client.one("plan_exceptions")[0] == ("nightly",)
    assert [r[columns.index("Disposition")] for r in rows] == [
        "refused", "at_cost", "degraded"]
    assert rows[1][columns.index("Reason")] == "local_disk_via_compute"
    assert rows[0][columns.index("Detail")] == ""


def test_resource_list_reads_the_reason_from_the_exception():
    client, (columns, rows) = run(misc.ListResource, ["--kind", "volume"])
    assert columns == ("ID", "Kind", "Name", "Protectable", "Reason", "Size")
    assert client.one("resource_list")[1]["kind"] == "volume"
    assert rows[0][columns.index("Reason")] == "non_rbd_backend"
    assert rows[1][columns.index("Reason")] == ""


def test_backup_create_in_a_plan_sends_the_date_it_is_kept_until():
    client, _ = run(backup.CreateBackup,
                    ["--plan", "nightly", "--keep-until", "2027-01-31T23:59:59Z"])
    body = client.one("backup_create")[0][0]
    assert body == {"plan_id": PLAN_ID, "keep_until": "2027-01-31T23:59:59Z"}


def test_backup_create_without_a_date_leaves_it_to_the_policy():
    client, _ = run(backup.CreateBackup, ["--plan", "nightly"])
    body = client.one("backup_create")[0][0]
    assert "keep" not in body and "keep_until" not in body


def test_backup_create_into_a_vault_names_the_resource_and_vault():
    client, _ = run(backup.CreateBackup,
                    ["--resource", "vol-9", "--resource-kind", "volume",
                     "--vault", "Immutable", "--consistency", "crash",
                     "--keep-until", "2027-01-31T23:59:59Z"])
    body = client.one("backup_create")[0][0]
    assert body == {"resource_id": "vol-9", "resource_kind": "volume",
                    "vault_id": VAULT_ID, "consistency": "crash",
                    "keep_until": "2027-01-31T23:59:59Z"}


def test_backup_create_until_deleted_sends_no_date():
    client, _ = run(backup.CreateBackup,
                    ["--resource", "vol-9", "--resource-kind", "volume",
                     "--vault", "Standard", "--until-deleted"])
    body = client.one("backup_create")[0][0]
    assert body["until_deleted"] is True and "keep_until" not in body


def test_backup_create_by_policy_still_names_the_policy_for_one_release():
    client, _ = run(backup.CreateBackup,
                    ["--resource", "vol-9", "--resource-kind", "volume",
                     "--policy", "gold"])
    body = client.one("backup_create")[0][0]
    assert body["policy_id"] == POLICY_ID and "vault_id" not in body


def test_backup_create_outside_a_plan_needs_its_kind_and_vault():
    with pytest.raises(SystemExit):
        run(backup.CreateBackup,
            ["--resource", "vol-9", "--resource-kind", "volume"])


def test_a_date_and_until_deleted_are_not_both():
    with pytest.raises(SystemExit):
        run(backup.CreateBackup,
            ["--resource", "vol-9", "--resource-kind", "volume",
             "--vault", "Standard", "--until-deleted",
             "--keep-until", "2027-01-31T23:59:59Z"])


def test_backup_verify_queues_a_job_and_shows_it():
    client, (columns, values) = run(backup.VerifyBackup, [BACKUP_ID])
    assert client.one("backup_verify")[0] == (BACKUP_ID,)
    assert dict(zip(columns, values))["kind"] == "verify"


def test_backup_verify_needs_a_backup():
    with pytest.raises(SystemExit):
        run(backup.VerifyBackup, [])


def test_backup_undelete_lifts_a_soft_delete():
    client, (columns, values) = run(backup.UndeleteBackup, [BACKUP_ID])
    assert client.one("backup_undelete")[0] == (BACKUP_ID,)
    assert dict(zip(columns, values))["state"] == "committed"


def test_backup_list_shows_where_the_copies_are():
    _client, (columns, rows) = run(backup.ListBackup, [])
    assert columns == ("ID", "Plan ID", "Resource Kind", "Resource ID",
                       "Status", "Copies", "Retention", "Created At")
    assert rows[0][columns.index("Copies")] == "both"
    assert rows[0][columns.index("Status")] == "committed"


def test_backup_list_filters_by_status():
    client, _ = run(backup.ListBackup, ["--status", "committed"])
    assert client.one("backup_list")[1]["state"] == "committed"
    with pytest.raises(SystemExit):
        run(backup.ListBackup, ["--state", "committed"])


def test_backup_list_asks_for_the_tenant_view():
    client, _ = run(backup.ListBackup, ["--view", "tenant"])
    filters = client.one("backup_list")[1]
    assert filters["view"] == "tenant" and "scope" not in filters
    with pytest.raises(SystemExit):
        run(backup.ListBackup, ["--scope", "tenant"])


def test_restore_create_sends_the_shape_of_a_restore_as_new():
    client, _ = run(restore.CreateRestore,
                    ["--backup", BACKUP_ID, "--mode", "instance",
                     "--name", "web-restored", "--flavor", "m1.large",
                     "--network", "net-a", "--network", "net-b",
                     "--key-name", "ops",
                     "--security-group", "default",
                     "--security-group", "web",
                     "--disk", "vol-1", "--disk", "vol-2"])
    assert client.one("restore_create")[0][0] == {
        "backup_id": BACKUP_ID, "mode": "instance", "name": "web-restored",
        "flavor": "m1.large", "networks": ["net-a", "net-b"],
        "key_name": "ops", "security_groups": ["default", "web"],
        "resource_ids": ["vol-1", "vol-2"]}
    for old in ("--networks", "--security-groups", "--disks"):
        with pytest.raises(SystemExit):
            run(restore.CreateRestore, ["--backup", BACKUP_ID, old, "x"])


def test_restore_create_needs_a_backup_and_defaults_to_a_new_volume():
    with pytest.raises(SystemExit):
        run(restore.CreateRestore, ["--mode", "volume"])
    client, _ = run(restore.CreateRestore, ["--backup", BACKUP_ID])
    assert client.one("restore_create")[0][0] == {"backup_id": BACKUP_ID,
                                                  "mode": "volume"}


def test_restore_create_restores_a_bucket_into_a_new_one():
    client, _ = run(restore.CreateRestore,
                    ["--backup", BACKUP_ID, "--mode", "bucket",
                     "--name", "logs-restored", "--tier", "chunk"])
    assert client.one("restore_create")[0][0] == {
        "backup_id": BACKUP_ID, "mode": "bucket", "name": "logs-restored",
        "tier": "chunk"}


def test_restore_create_refuses_a_mode_or_tier_the_api_does_not_have():
    for argv in (["--mode", "cross_cloud"], ["--mode", "attach"],
                 ["--tier", "ceph"]):
        with pytest.raises(SystemExit):
            run(restore.CreateRestore, ["--backup", BACKUP_ID] + argv)


def test_restore_create_no_longer_targets_another_cloud():
    with pytest.raises(SystemExit):
        run(restore.CreateRestore,
            ["--backup", BACKUP_ID, "--target-cloud", "cloud-b"])


def test_restore_create_names_a_mapping_profile_and_what_it_confirms():
    client, _ = run(restore.CreateRestore,
                    ["--backup", BACKUP_ID, "--mapping-profile", "a-to-b",
                     "--confirm-unresolved", "network:net-1",
                     "--confirm-unresolved", "key_pair"])
    body = client.one("restore_create")[0][0]
    assert body["mapping_profile"] == "a-to-b"
    assert body["confirm_unresolved"] == ["network:net-1", "key_pair"]
    assert "target_cloud" not in body


def test_attachment_create_attaches_for_four_hours_by_default():
    client, _ = run(restore.CreateAttachment,
                    ["--backup", BACKUP_ID, "--instance", "inst-1"])
    assert client.one("attachment_create")[0][0] == {
        "backup_id": BACKUP_ID, "target_instance_id": "inst-1",
        "expires_in": "4h"}


def test_attachment_create_picks_one_disk_and_a_ttl():
    client, _ = run(restore.CreateAttachment,
                    ["--backup", BACKUP_ID, "--instance", "inst-1",
                     "--disk", "vol-2", "--device", "/dev/vdc",
                     "--ttl", "30m"])
    assert client.one("attachment_create")[0][0] == {
        "backup_id": BACKUP_ID, "target_instance_id": "inst-1",
        "resource_id": "vol-2", "device": "/dev/vdc", "expires_in": "30m"}


def test_attachment_create_needs_an_instance_and_is_always_read_only():
    with pytest.raises(SystemExit):
        run(restore.CreateAttachment, ["--backup", BACKUP_ID])
    with pytest.raises(SystemExit):
        run(restore.CreateAttachment,
            ["--backup", BACKUP_ID, "--instance", "inst-1", "--read-only"])


def _response(status, body=None, text=None, headers=None):
    def decode():
        if body is None:
            raise ValueError("not json")
        return body
    return types.SimpleNamespace(
        status_code=status, headers=headers or {}, json=decode,
        text=text if text is not None else json.dumps(body))


def test_a_validation_error_says_which_field_and_why():
    exc = exceptions.from_response(_response(422, {
        "type": "urn:ferry:error:validation_failed",
        "title": "request failed validation", "status": 422,
        "code": "validation_failed",
        "fields": {"name": "required",
                   "encryption": 'no key manager here; send "none"'}},
        headers={"X-Request-Id": "req-1"}))
    assert exc.fields == {"name": "required",
                          "encryption": 'no key manager here; send "none"'}
    assert str(exc).splitlines() == [
        "HTTP 422 (validation_failed) request failed validation "
        "[request-id: req-1]",
        '  encryption: no key manager here; send "none"',
        "  name: required",
    ]


def test_an_error_shows_its_title_and_its_detail():
    exc = exceptions.from_response(_response(409, {
        "title": "backup is not restorable", "code": "backup_not_restorable",
        "detail": "backup is in state pending"}))
    assert isinstance(exc, exceptions.Conflict)
    assert str(exc) == ("HTTP 409 (backup_not_restorable) backup is not "
                        "restorable: backup is in state pending")


def test_an_error_does_not_repeat_a_detail_that_is_its_title():
    exc = exceptions.from_response(_response(404, {
        "title": "no such backup", "detail": "no such backup",
        "code": "not_found"}))
    assert str(exc) == "HTTP 404 (not_found) no such backup"


def test_a_body_that_is_not_a_problem_document_is_kept_as_the_detail():
    exc = exceptions.from_response(
        _response(502, text="<html>Bad Gateway</html>"))
    assert exc.fields == {}
    assert str(exc) == "HTTP 502 <html>Bad Gateway</html>"


def test_an_unavailable_service_says_when_to_retry():
    exc = exceptions.from_response(_response(503, {
        "title": "temporarily unavailable", "code": "service_unavailable",
        "detail": "Keystone did not answer in time; retry shortly"},
        headers={"Retry-After": "5", "X-Request-Id": "req-2"}))
    assert isinstance(exc, exceptions.ServiceUnavailable)
    assert exc.retry_after == 5
    assert str(exc) == (
        "HTTP 503 (service_unavailable) temporarily unavailable: Keystone "
        "did not answer in time; retry shortly (retry after 5s) "
        "[request-id: req-2]")


def test_an_error_without_retry_after_has_none():
    exc = exceptions.from_response(_response(503, {
        "code": "service_unavailable"}, headers={"Retry-After": "soon"}))
    assert exc.retry_after is None
    assert "retry after" not in str(exc)


def test_vault_list_shows_what_a_tenant_may_choose():
    client, (columns, rows) = run(vault.ListVault, [])
    assert columns == ("ID", "Name", "Immutable", "Summary")
    assert list(rows)[0][1] == "Immutable"
    assert list(rows)[0][3].startswith("A backup taken here by hand")


def test_vault_show_finds_it_by_name():
    client, _ = run(vault.ShowVault, ["Immutable"])
    assert client.one("vault_show")[0][0] == "Immutable"


def test_vault_create_allows_manual_backups_unless_told_otherwise():
    client, _ = run(vault.CreateVault,
                    ["Immutable", "--repository", "cold",
                     "--description", "kept under lock",
                     "--max-keep", "2160h", "--max-per-day", "3"])
    assert client.one("repository_find")[0] == ("cold",)
    assert client.one("vault_create")[0][0] == {
        "name": "Immutable", "repository_id": "repo-cold",
        "description": "kept under lock",
        "manual": {"max_keep": "2160h", "max_per_day": 3}}

    client, _ = run(vault.CreateVault,
                    ["Policy only", "--repository", "cold", "--public",
                     "--no-manual"])
    assert client.one("vault_create")[0][0] == {
        "name": "Policy only", "repository_id": "repo-cold", "public": True,
        "manual": {"allowed": False}}
    with pytest.raises(SystemExit):
        run(vault.CreateVault, ["Immutable"])


def test_vault_set_unset_and_delete():
    client, _ = run(vault.SetVault,
                    ["Immutable", "--name", "Locked", "--private", "--manual",
                     "--no-until-deleted"])
    assert client.one("vault_update")[0] == ("Immutable", {
        "name": "Locked", "public": False,
        "manual": {"allowed": True, "until_deleted": False}})
    with pytest.raises(SystemExit):
        run(vault.SetVault, ["Immutable"])

    client, _ = run(vault.UnsetVault,
                    ["Immutable", "--description", "--max-per-day"])
    assert client.one("vault_update")[0] == ("Immutable", {
        "description": "", "manual": {"max_per_day": 0}})
    with pytest.raises(SystemExit):
        run(vault.UnsetVault, ["Immutable"])

    client, _ = run(vault.DeleteVault, ["Immutable", VAULT_ID])
    assert [a for a, _k in client.named("vault_delete")] == [
        ("Immutable",), (VAULT_ID,)]


def test_repository_create_registers_a_contract_not_a_flag():
    client, _ = run(repository.CreateRepository,
                    ["cold", "--kind", "chunk", "--site", "site-a",
                     "--driver", "s3", "--bucket", "ferry",
                     "--lock-mode", "compliance",
                     "--lock-min-retention", "720h",
                     "--lock-max-retention", "0",
                     "--lock-changeable-until", "2026-09-15T00:00:00Z",
                     "--soft-delete-grace", "336h"])
    body = client.one("repository_create")[0][0]
    assert body["object_lock"] == {
        "mode": "compliance", "min_retention": "720h",
        "max_retention": "0",
        "changeable_until": "2026-09-15T00:00:00Z"}
    assert body["soft_delete_grace"] == "336h"


def test_repository_create_no_longer_takes_a_lock_boolean():
    with pytest.raises(SystemExit):
        run(repository.CreateRepository,
            ["cold", "--kind", "chunk", "--site", "site-a", "--object-lock"])


def test_repository_create_refuses_a_contract_on_an_rbd_tier():
    with pytest.raises(SystemExit):
        run(repository.CreateRepository,
            ["fast", "--kind", "rbd", "--site", "site-a", "--pool", "ferry",
             "--lock-mode", "compliance", "--lock-min-retention", "720h"])


def test_repository_set_writes_the_contract_against_a_named_repository():
    client, _ = run(repository.SetRepository,
                    ["cold", "--lock-min-retention", "1440h"])
    args = client.one("repository_update")[0]
    assert args[0] == "cold"
    assert args[1] == {"object_lock": {"min_retention": "1440h"}}


def test_repository_create_names_where_it_is_readable():
    client, _ = run(repository.CreateRepository,
                    ["cold-replica", "--kind", "chunk", "--site", "site-b",
                     "--bucket", "ferry",
                     "--reachable-from-site", "cloud-b",
                     "--reachable-from-site", "cloud-a",
                     "--replica-of", "cold"])
    body = client.one("repository_create")[0][0]
    assert body["reachable_from_sites"] == ["site-cloud-b", "site-cloud-a"]
    assert body["replica_of"] == "repo-cold"

    client, _ = run(repository.CreateRepository,
                    ["plain", "--kind", "chunk", "--site", "site-b"])
    body = client.one("repository_create")[0][0]
    assert "reachable_from_sites" not in body and "replica_of" not in body


def test_repository_set_replaces_and_unset_clears_where_it_is_readable():
    client, _ = run(repository.SetRepository,
                    ["cold-replica", "--reachable-from-site", "cloud-b",
                     "--replica-of", "cold"])
    assert client.one("repository_update")[0][1] == {
        "reachable_from_sites": ["site-cloud-b"], "replica_of": "repo-cold"}

    client, _ = run(repository.UnsetRepository,
                    ["cold-replica", "--reachable-from-site", "--replica-of"])
    assert client.one("repository_update")[0][1] == {
        "reachable_from_sites": [], "replica_of": ""}

    for old in ("--clear-reachable-from-sites", "--clear-replica-of",
                "--clear-object-lock"):
        with pytest.raises(SystemExit):
            run(repository.SetRepository, ["cold-replica", old])
    with pytest.raises(SystemExit):
        run(repository.UnsetRepository, ["cold-replica"])


def test_repository_create_and_set_use_ambient_credentials():
    client, _ = run(repository.CreateRepository,
                    ["theirs", "--kind", "chunk", "--site", "site-b",
                     "--driver", "s3", "--bucket", "ferry-repo",
                     "--ambient-credentials"])
    body = client.one("repository_create")[0][0]
    assert body["environment_credentials"] is True
    assert "access_key" not in body

    client, _ = run(repository.CreateRepository,
                    ["theirs", "--kind", "chunk", "--site", "site-b",
                     "--driver", "s3", "--bucket", "ferry-repo"])
    assert "environment_credentials" not in client.one(
        "repository_create")[0][0]

    client, _ = run(repository.SetRepository,
                    ["theirs", "--endpoint", "http://10.10.10.11:6780",
                     "--ambient-credentials"])
    assert client.one("repository_update")[0][1] == {
        "endpoint": "http://10.10.10.11:6780",
        "environment_credentials": True}

    with pytest.raises(SystemExit):
        run(repository.SetRepository, ["theirs", "--ambient-credentials"])
    with pytest.raises(SystemExit):
        run(repository.CreateRepository,
            ["theirs", "--kind", "chunk", "--site", "site-b",
             "--environment-credentials"])


def test_repository_unset_removes_the_contract():
    client, _ = run(repository.UnsetRepository, ["cold", "--object-lock"])
    assert client.one("repository_update")[0][1] == {"clear_object_lock": True}


def test_legal_hold_create_names_its_scope():
    client, _ = run(hold.CreateLegalHold,
                    ["--plan", "nightly", "--reason", "litigation"])
    assert client.one("legal_hold_create")[0][0] == {
        "scope": "plan", "target_id": PLAN_ID, "reason": "litigation"}

    client, _ = run(hold.CreateLegalHold,
                    ["--project", "b2f4", "--reason", "audit"])
    assert client.one("legal_hold_create")[0][0]["scope"] == "project"


def test_legal_hold_create_needs_one_scope_and_a_reason():
    with pytest.raises(SystemExit):
        run(hold.CreateLegalHold, ["--reason", "litigation"])
    with pytest.raises(SystemExit):
        run(hold.CreateLegalHold, ["--plan", "nightly"])
    with pytest.raises(SystemExit):
        run(hold.CreateLegalHold,
            ["--plan", "nightly", "--backup", "p", "--reason", "x"])


def test_legal_hold_list_is_what_is_still_held_unless_asked_otherwise():
    client, (columns, rows) = run(hold.ListLegalHold, [])
    assert columns == ("ID", "Scope", "Target ID", "Reason", "Placed By",
                       "Placed At", "Active")
    assert rows[0][columns.index("Active")] is True
    assert client.one("legal_hold_list")[1]["active"] is None

    client, _ = run(hold.ListLegalHold, ["--include-lifted"])
    assert client.one("legal_hold_list")[1]["active"] == "false"

    client, _ = run(hold.ListLegalHold, ["--scope", "plan"])
    assert client.one("legal_hold_list")[1]["hold_scope"] == "plan"
    assert "scope" not in client.one("legal_hold_list")[1]


def test_legal_hold_delete_lifts_each_named_hold():
    client, _ = run(hold.DeleteLegalHold, ["h1", "h2"])
    assert [a for a, _k in client.named("legal_hold_delete")] == \
        [("h1",), ("h2",)]


def test_retention_simulate_is_a_policy_edit():
    client, _ = run(misc.SimulateRetention,
                    ["--policy", "gold", "--plan", "nightly",
                     "--keep-all", "72h", "--keep-monthly", "12",
                     "--calendar", "month=last"])
    body = client.one("retention_simulate")[0][0]
    assert body == {"policy_id": POLICY_ID, "plan_id": PLAN_ID,
                    "spec": {"keep": {"all": "72h", "monthly": 12,
                                      "calendar": {"month": "last"}}}}
    assert "retention" not in body


def test_retention_simulate_without_a_candidate_asks_about_tonight():
    client, _ = run(misc.SimulateRetention, ["--policy", "gold"])
    assert client.one("retention_simulate")[0][0] == {"policy_id": POLICY_ID}


def test_retention_simulate_no_longer_takes_a_plan_as_its_subject():
    with pytest.raises(SystemExit):
        run(misc.SimulateRetention, ["--plan", "nightly"])
    with pytest.raises(SystemExit):
        run(misc.SimulateRetention, ["--policy", "gold", "--keep-last", "7"])


def test_coverage_show_is_one_report_for_the_cloud_or_one_project():
    client, _ = run(misc.ShowCoverage, [])
    assert client.one("coverage")[1] == {"project_id": None}
    client, _ = run(misc.ShowCoverage, ["--project", "b2f4"])
    assert client.one("coverage")[1] == {"project_id": "b2f4"}


class RecordingClient(v1_client.Client):
    def __init__(self):
        self.sent = []
        self._timeout = None
        self._base = ""

    def request(self, method, path, body=None, params=None):
        self.sent.append((method, path, body, params))
        if method == "GET" and path == "/v1/policies":
            return {"items": [{"id": POLICY_ID, "name": "gold"},
                              {"id": OTHER_POLICY_ID, "name": "platinum"}]}
        if method == "GET" and path == "/v1/repositories":
            return {"items": [{"id": REPO_ID, "name": "cold"}]}
        if method == "GET" and path == "/v1/plans":
            return {"items": [{"id": PLAN_ID, "name": "nightly"}]}
        if method == "GET" and path == "/v1/sites":
            return {"items": [
                {"id": LOCAL_SITE_ID, "name": "cloud-a", "local": True},
                {"id": SITE_ID, "name": "cloud-b", "local": False},
                {"id": "aaaaaaaa-0000-4000-8000-000000000003", "name": "dup"},
                {"id": "aaaaaaaa-0000-4000-8000-000000000004", "name": "dup"},
            ]}
        return {}

    def last(self):
        return self.sent[-1]


def test_a_site_is_named_and_the_api_is_sent_its_id():
    client = RecordingClient()
    assert client.site_find("cloud-b") == SITE_ID
    assert client.last()[:2] == ("GET", "/v1/sites")

    client.sent.clear()
    assert client.site_find(LOCAL_SITE_ID) == LOCAL_SITE_ID
    assert client.sent == []

    with pytest.raises(exceptions.NotFound) as unknown:
        client.site_find("nowhere")
    assert unknown.value.status_code == 404
    assert '"nowhere"' in unknown.value.detail

    with pytest.raises(exceptions.NotFound) as ambiguous:
        client.site_find("dup")
    assert ambiguous.value.status_code == 409
    assert "use an id" in ambiguous.value.detail


def test_site_list_shows_every_site_and_which_is_local():
    client = RecordingClient()
    app = types.SimpleNamespace(
        client_manager=types.SimpleNamespace(backup=client))
    cmd = misc.ListSite(app=app, app_args=None)
    columns, rows = cmd.take_action(
        cmd.get_parser("openstack backup site list").parse_args([]))
    assert columns == ("ID", "Name", "Local")
    assert (SITE_ID, "cloud-b", False) in rows
    assert (LOCAL_SITE_ID, "cloud-a", True) in rows
    assert client.last() == ("GET", "/v1/sites", None, None)

    cmd.take_action(cmd.get_parser("openstack backup site list")
                    .parse_args(["--limit", "1"]))
    assert client.last() == ("GET", "/v1/sites", None, {"limit": 1})


def test_a_policy_and_a_repository_resolve_their_sites_through_the_api():
    client = RecordingClient()
    app = types.SimpleNamespace(
        client_manager=types.SimpleNamespace(backup=client))
    cmd = policy.CreatePolicy(app=app, app_args=None)
    cmd.take_action(cmd.get_parser("openstack backup policy create")
                    .parse_args(["gold", "--every", "1h",
                                 "--backup-repository", "cold",
                                 "--recovery-site", "cloud-b",
                                 "--recovery-tier", "warm"]))
    method, path, body, _ = client.last()
    assert (method, path) == ("POST", "/v1/policies")
    assert body["spec"]["recovery"]["site_id"] == SITE_ID
    assert body["spec"]["tiers"]["backup"]["repository_id"] == REPO_ID

    cmd = repository.SetRepository(app=app, app_args=None)
    cmd.take_action(cmd.get_parser("openstack backup repository set")
                    .parse_args(["cold", "--reachable-from-site", "cloud-b",
                                 "--reachable-from-site", LOCAL_SITE_ID,
                                 "--replica-of", "cold"]))
    method, path, body, _ = client.last()
    assert (method, path) == ("PATCH", f"/v1/repositories/{REPO_ID}")
    assert body == {"reachable_from_sites": [SITE_ID, LOCAL_SITE_ID],
                    "replica_of": REPO_ID}

    with pytest.raises(exceptions.NotFound):
        cmd.take_action(cmd.get_parser("openstack backup repository set")
                        .parse_args(["cold", "--reachable-from-site", "dup"]))
    assert client.last()[0] == "GET"


def test_apply_to_existing_is_a_query_parameter():
    client = RecordingClient()
    client.policy_update("gold", {"spec": {}}, apply_to_existing=True)
    assert client.last() == ("PATCH", f"/v1/policies/{POLICY_ID}",
                             {"spec": {}}, {"apply_to_existing": "true"})
    client.policy_update("gold", {"spec": {}})
    assert client.last()[3] is None


def test_assign_and_unassign_are_two_routes():
    client = RecordingClient()
    client.policy_assign("gold", {"projects": ["p"]})
    assert client.last() == ("POST", f"/v1/policies/{POLICY_ID}/assign",
                             {"projects": ["p"]}, None)
    client.policy_unassign("gold", {"domains": ["d"]})
    assert client.last() == ("POST", f"/v1/policies/{POLICY_ID}/unassign",
                             {"domains": ["d"]}, None)
    source = pathlib.Path(v1_client.__file__).read_text()
    assert 'remove="true"' not in source


def test_retire_resolves_the_successor_to_an_id():
    client = RecordingClient()
    client.policy_retire("gold", successor="platinum")
    assert client.last() == ("POST", f"/v1/policies/{POLICY_ID}/retire",
                             None, {"successor": OTHER_POLICY_ID})


def test_a_policy_is_named_and_the_route_takes_an_id():
    client = RecordingClient()
    client.policy_show("gold")
    assert client.last()[:2] == ("GET", f"/v1/policies/{POLICY_ID}")
    client.policy_deprecate("gold")
    assert client.last()[:2] == ("POST", f"/v1/policies/{POLICY_ID}/deprecate")


def test_delete_resolves_a_name_and_takes_several():
    client = RecordingClient()
    client.policy_delete("gold")
    assert client.last()[:2] == ("DELETE", f"/v1/policies/{POLICY_ID}")
    client.policy_delete("platinum")
    assert client.last()[:2] == ("DELETE", f"/v1/policies/{OTHER_POLICY_ID}")


def test_a_repository_is_patched_and_deleted_by_name_too():
    client = RecordingClient()
    client.repository_update("cold", {"object_lock": {"min_retention": "1h"}})
    assert client.last()[:2] == ("PATCH", f"/v1/repositories/{REPO_ID}")
    client.repository_delete("cold")
    assert client.last()[:2] == ("DELETE", f"/v1/repositories/{REPO_ID}")
    client.repository_create({"name": "warm"})
    assert client.last() == ("POST", "/v1/repositories", {"name": "warm"},
                             None)


def test_a_vault_is_created_patched_and_deleted():
    client = RecordingClient()
    client.vault_create({"name": "Immutable"})
    assert client.last() == ("POST", "/v1/vaults", {"name": "Immutable"},
                             None)
    client.vault_update(VAULT_ID, {"description": ""})
    assert client.last() == ("PATCH", f"/v1/vaults/{VAULT_ID}",
                             {"description": ""}, None)
    client.vault_delete(VAULT_ID)
    assert client.last()[:2] == ("DELETE", f"/v1/vaults/{VAULT_ID}")


def test_coverage_and_holds_send_no_empty_filters():
    client = RecordingClient()
    client.coverage(project_id=None)
    assert client.last() == ("GET", "/v1/coverage", None, None)
    client.legal_hold_list(hold_scope=None, active=None, limit=None)
    assert client.last() == ("GET", "/v1/legal-holds", None, None)
    client.legal_hold_delete("hold-1")
    assert client.last()[:2] == ("DELETE", "/v1/legal-holds/hold-1")


def test_backup_verify_posts_to_the_backup():
    client = RecordingClient()
    client.backup_verify(BACKUP_ID)
    assert client.last() == ("POST", f"/v1/backups/{BACKUP_ID}/verify",
                             None, None)


def test_a_plan_is_undeleted_and_its_missed_backups_listed_by_name():
    client = RecordingClient()
    client.plan_undelete("nightly")
    assert client.last()[:2] == ("POST", f"/v1/plans/{PLAN_ID}/undelete")
    client.backup_undelete(BACKUP_ID)
    assert client.last() == ("POST", f"/v1/backups/{BACKUP_ID}/undelete",
                             None, None)
    client.plan_missed_backups("nightly", limit=5)
    assert client.last() == ("GET", f"/v1/plans/{PLAN_ID}/missed-backups",
                             None, {"limit": 5})


def test_a_plans_exceptions_are_listed_by_name():
    client = RecordingClient()
    assert client.plan_exceptions("nightly") == []
    assert client.last() == ("GET", f"/v1/plans/{PLAN_ID}/exceptions",
                             None, None)
    source = pathlib.Path(v1_client.__file__).read_text()
    assert "/refusals" not in source and "/missed-ticks" not in source


def test_repository_health_is_its_own_collection():
    client = RecordingClient()
    client.repository_health()
    assert client.last() == ("GET", "/v1/repository-health", None, None)


def test_a_tenant_view_is_asked_for_with_view():
    client = RecordingClient()
    client.backup_list(view="tenant", limit=1)
    assert client.last() == ("GET", "/v1/backups", None,
                             {"view": "tenant", "limit": 1})
    client.usage(view="tenant")
    assert client.last() == ("GET", "/v1/usage", None, {"view": "tenant"})


class PagedClient(v1_client.Client):
    def __init__(self):
        self.sent = []
        self._timeout = None
        self._base = ""

    def request(self, method, path, body=None, params=None):
        self.sent.append(params)
        if (params or {}).get("marker") == "m1":
            return {"items": [{"id": "c"}], "limit": 2}
        return {"items": [{"id": "a"}, {"id": "b"}], "limit": 2,
                "next_marker": "m1"}


def test_a_list_reads_every_page():
    client = PagedClient()
    assert [p["id"] for p in client.plan_list(resource_kind="volume")] == \
        ["a", "b", "c"]
    assert client.sent == [{"resource_kind": "volume"},
                           {"resource_kind": "volume", "marker": "m1"}]


def test_a_list_with_a_limit_reads_one_page():
    client = PagedClient()
    assert len(client.plan_list(limit=2)) == 2
    assert client.sent == [{"limit": 2}]
