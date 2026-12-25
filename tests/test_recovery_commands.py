import pathlib
import types

import pytest

from ferryclient.osc.v1 import group
from ferryclient.osc.v1 import recovery
from ferryclient.osc.v1 import standby
from ferryclient.v1 import client as v1_client

GROUP_ID = "11111111-1111-4111-8111-111111111111"
TEST_PROFILE_ID = "44444444-4444-4444-8444-444444444444"
REPO_ID = "66666666-6666-4666-8666-666666666666"
BINDING_ID = "9a2b1c4d-0000-4000-8000-000000000001"
PROFILE_ID = "9c2b1c4d-0000-4000-8000-000000000001"
STANDBY_ID = "9b2b1c4d-0000-4000-8000-000000000001"
BACKUP_ID = "88888888-8888-4888-8888-888888888888"
POLICY_ID = "55555555-5555-4555-8555-555555555555"
SITE_ID = "a7c1e2d3-4b5f-4a6e-8d7c-9b0a1f2e3d4c"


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


DR_ENABLED = {"disaster_recovery": True}
DR_REASON = ("Failover is not enabled on this cloud: no release, recover, "
             "test, resync or cleanup can start here.")
RUN_ID = "77777777-7777-4777-8777-777777777777"
JOB_ID = "33333333-3333-4333-8333-333333333333"
ACCEPTED = {"run": {"id": RUN_ID, "operation": "recover", "state": "pending"},
            "job_id": JOB_ID}


def test_release_sends_its_reason_and_override():
    client, _ = run(group.ReleaseGroup, [GROUP_ID], capabilities=DR_ENABLED)
    args, kwargs = client.one("group_release")
    assert args == (GROUP_ID,)
    assert kwargs == {"reason": None, "override_recovery_readiness": False,
                      "dry_run": False}

    client, (columns, values) = run(
        group.ReleaseGroup,
        ["--reason", "moving to cloud-b", "--force", GROUP_ID],
        capabilities=DR_ENABLED, group_release=ACCEPTED)
    assert client.one("group_release")[1] == {
        "reason": "moving to cloud-b", "override_recovery_readiness": True,
        "dry_run": False}
    shown = dict(zip(columns, values))
    assert shown["id"] == RUN_ID and shown["job_id"] == JOB_ID


def test_recover_needs_a_known_mode():
    for argv in ([GROUP_ID], ["--mode", "test", GROUP_ID],
                 ["--mode", "PLANNED", GROUP_ID], ["--mode", "force", GROUP_ID]):
        with pytest.raises(SystemExit):
            run(group.RecoverGroup, argv, capabilities=DR_ENABLED)


def test_planned_recover_sends_its_mode_and_wait():
    client, _ = run(group.RecoverGroup,
                    ["--mode", "planned", "--wait-for-release", "15m",
                     "--reason", "maintenance", GROUP_ID],
                    capabilities=DR_ENABLED)
    args, kwargs = client.one("group_recover")
    assert args == (GROUP_ID, "planned")
    assert kwargs == {"confirm": False, "reason": "maintenance",
                      "wait_for_release": "15m", "recovery_point": None,
                      "max_recovery_point_age": None, "overwrite_diverged": False,
                      "dry_run": False}


def test_a_failback_over_diverged_originals_says_so_and_only_when_planned():
    client, _ = run(group.RecoverGroup,
                    ["--mode", "planned", "--overwrite", GROUP_ID],
                    capabilities=DR_ENABLED)
    args, kwargs = client.one("group_recover")
    assert args == (GROUP_ID, "planned")
    assert kwargs["overwrite_diverged"] is True
    with pytest.raises(SystemExit):
        run(group.RecoverGroup,
            ["--mode", "unplanned", "--confirm", "--overwrite", GROUP_ID],
            capabilities=DR_ENABLED)


def test_unplanned_recover_sends_its_recovery_point_and_age():
    client, (columns, values) = run(
        group.RecoverGroup,
        ["--mode", "unplanned", "--confirm",
         "--recovery-point", "newest", "--max-recovery-point-age", "2h",
         "--reason", "region down", GROUP_ID],
        capabilities=DR_ENABLED, group_recover=ACCEPTED)
    args, kwargs = client.one("group_recover")
    assert args == (GROUP_ID, "unplanned")
    assert kwargs == {"confirm": True, "reason": "region down",
                      "wait_for_release": None, "recovery_point": "newest",
                      "max_recovery_point_age": "2h", "overwrite_diverged": False,
                      "dry_run": False}
    shown = dict(zip(columns, values))
    assert shown["id"] == RUN_ID and shown["job_id"] == JOB_ID


def test_recover_refuses_an_unknown_recovery_point():
    with pytest.raises(SystemExit):
        run(group.RecoverGroup,
            ["--mode", "unplanned", "--confirm", "--recovery-point",
             "oldest", GROUP_ID], capabilities=DR_ENABLED)


PLAN = {"dry_run": True, "plan": {
    "operation": "recover", "tier": "cold", "recovery_point": "aligned",
    "members": [
        {"instance_id": "8f14e45f-ceea-467a-9a3f-1b2c3d4e5f60",
         "name": "db-01", "boot_order": 1,
         "health": {"type": "tcp", "port": 5432},
         "backup_id": BACKUP_ID, "recovery_point_at": "2026-10-02T07:40:00Z"},
        {"instance_id": "9e25f56a-dffb-478b-8b4a-2c3d4e5f6a71",
         "boot_order": 2, "backup_id": "6a2b1c4d-0000-4000-8000-000000000002",
         "recovery_point_at": "2026-10-02T07:44:00Z", "partial": True}],
    "oldest_at": "2026-10-02T07:40:00Z", "newest_at": "2026-10-02T07:44:00Z",
    "spread_seconds": 240}}


@pytest.mark.parametrize("cls, argv, call", [
    (group.RecoverGroup,
     ["--mode", "unplanned", "--confirm", "--dry-run", GROUP_ID],
     "group_recover"),
    (group.TestGroup,
     ["--dry-run", "--test-profile", TEST_PROFILE_ID, GROUP_ID],
     "group_test"),
    (group.ReleaseGroup, ["--dry-run", GROUP_ID], "group_release"),
    (group.ResyncGroup, ["--confirm", "--dry-run", GROUP_ID], "group_resync"),
    (group.CleanupGroup, ["--dry-run", GROUP_ID], "group_cleanup"),
], ids=["recover", "test", "release", "resync", "cleanup"])
def test_a_dry_run_shows_the_plan_member_by_member(cls, argv, call):
    client, (columns, values) = run(cls, argv, capabilities=DR_ENABLED,
                                    test_profile_find=TEST_PROFILE_ID,
                                    **{call: PLAN})
    assert client.one(call)[1]["dry_run"] is True
    shown = dict(zip(columns, values))
    assert shown["dry_run"] is True
    assert shown["tier"] == "cold" and shown["spread_seconds"] == 240
    assert "id" not in shown and "job_id" not in shown
    lines = shown["members"].splitlines()
    assert lines == [
        f"1 db-01 (8f14e45f-ceea-467a-9a3f-1b2c3d4e5f60): backup {BACKUP_ID} "
        "at 2026-10-02T07:40:00Z",
        "2 9e25f56a-dffb-478b-8b4a-2c3d4e5f6a71: backup "
        "6a2b1c4d-0000-4000-8000-000000000002 at 2026-10-02T07:44:00Z "
        "(partial)"]


FAILBACK_PLAN = {"dry_run": True, "plan": {
    "operation": "recover", "mode": "planned", "direction": "failback",
    "tier": "cold", "recovery_point": "aligned",
    "members": [
        {"instance_id": "db", "boot_order": 1, "backup_id": BACKUP_ID,
         "return_to_original": True, "delta": True,
         "divergence": [{"resource_id": "vol-a", "role": "root",
                         "checked": True, "diverged": False}]},
        {"instance_id": "app", "boot_order": 2, "backup_id": BACKUP_ID,
         "return_to_original": True,
         "delta_reason": "the held backup is in another repository",
         "divergence_unverifiable": "the original is not on Ceph"},
        {"instance_id": "web", "boot_order": 3, "backup_id": BACKUP_ID,
         "rebuild": True}]}}


def test_a_failback_plan_says_where_each_member_goes():
    _, (columns, values) = run(group.RecoverGroup,
                               ["--mode", "planned", "--dry-run", GROUP_ID],
                               capabilities=DR_ENABLED,
                               group_recover=FAILBACK_PLAN)
    shown = dict(zip(columns, values))
    assert shown["direction"] == "failback"
    assert shown["members"].splitlines() == [
        f"1 db: backup {BACKUP_ID}, returns to its original (changes only)",
        f"2 app: backup {BACKUP_ID}, returns to its original (full copy: the "
        "held backup is in another repository), not checked: the original is "
        "not on Ceph",
        f"3 web: backup {BACKUP_ID}, rebuilt"]


def test_acknowledge_needs_its_confirmation_and_shows_the_new_epoch():
    client = FakeClient({"capabilities": DR_ENABLED})
    app = types.SimpleNamespace(
        client_manager=types.SimpleNamespace(backup=client))
    cmd = group.AcknowledgeGroupSplitBrain(app=app, app_args=None)
    with pytest.raises(SystemExit):
        cmd.take_action(cmd.get_parser("openstack test").parse_args([GROUP_ID]))
    assert client.calls == []
    with pytest.raises(SystemExit):
        cmd.get_parser("openstack test").parse_args(
            ["--confirm-other-region-discarded", GROUP_ID])
    client, (columns, values) = run(
        group.AcknowledgeGroupSplitBrain,
        ["--confirm", "--reason", "home survives", GROUP_ID],
        capabilities=DR_ENABLED,
        group_acknowledge={"group": {"id": GROUP_ID, "state": "protected",
                                     "workload": "running"},
                           "epoch": 7, "record_run_id": RUN_ID})
    assert client.one("group_acknowledge") == (
        (GROUP_ID,), {"confirm": True, "reason": "home survives"})
    shown = dict(zip(columns, values))
    assert shown["state"] == "protected" and shown["epoch"] == 7
    assert shown["workload"] == "running"
    assert shown["record_run_id"] == RUN_ID
    assert "custody" not in shown and "custody_epoch" not in shown


def test_failback_bindings_say_which_exist_and_which_would_be_created():
    resp = {"dry_run": True, "from_cloud": "cloud-b", "epoch": 5,
            "bindings": [
                {"instance_id": "db", "existing": False,
                 "binding": {"source_resource_id": "dr-db"}},
                {"instance_id": "app", "existing": True,
                 "binding": {"id": BINDING_ID,
                             "source_resource_id": "dr-app"}}]}
    client, (columns, rows) = run(group.CreateGroupFailbackBinding,
                                  ["--dry-run", GROUP_ID],
                                  capabilities=DR_ENABLED,
                                  group_failback_bindings=resp)
    assert client.one("group_failback_bindings") == (
        (GROUP_ID,), {"reason": None, "dry_run": True})
    assert columns == ("Member", "Recovered Instance", "Binding", "Status")
    assert [dict(zip(columns, r)) for r in rows] == [
        {"Member": "db", "Recovered Instance": "dr-db", "Binding": "",
         "Status": "would be created"},
        {"Member": "app", "Recovered Instance": "dr-app",
         "Binding": BINDING_ID, "Status": "already bound"}]

    _, (columns, _rows) = run(group.CreateGroupFailbackBinding,
                              ["-f", "json", "--dry-run", GROUP_ID],
                              capabilities=DR_ENABLED,
                              group_failback_bindings=resp)
    assert columns == group.FAILBACK_BINDING_COLUMNS


RUN_WITH_MEMBERS = {
    "id": RUN_ID, "operation": "recover", "state": "running",
    "measured": {"recovery_point_spread_seconds": 180},
    "members": [
        {"source_instance_id": "8f14e45f-ceea-467a-9a3f-1b2c3d4e5f60",
         "instance_id": "0d1e2f3a-4b5c-4d6e-8f7a-8b9c0d1e2f3a",
         "name": "db-01", "boot_order": 1, "state": "healthy",
         "booted_at": "2026-10-02T08:01:00Z",
         "healthy_at": "2026-10-02T08:03:00Z"},
        {"source_instance_id": "9e25f56a-dffb-478b-8b4a-2c3d4e5f6a71",
         "boot_order": 2, "state": "failed", "error": "port 80 closed"}]}


def test_a_run_shows_each_member_on_its_own_line():
    _, (columns, values) = run(group.ShowGroupRun, [GROUP_ID, RUN_ID],
                               group_run=RUN_WITH_MEMBERS)
    shown = dict(zip(columns, values))
    assert shown["members"].splitlines() == [
        "1 db-01 (8f14e45f-ceea-467a-9a3f-1b2c3d4e5f60): healthy, instance "
        "0d1e2f3a-4b5c-4d6e-8f7a-8b9c0d1e2f3a, booted 2026-10-02T08:01:00Z, "
        "healthy 2026-10-02T08:03:00Z",
        "2 9e25f56a-dffb-478b-8b4a-2c3d4e5f6a71: failed, error port 80 closed"]
    assert '"recovery_point_spread_seconds": 180' in shown["measured"]

    _, (columns, values) = run(group.ShowGroupRun,
                               ["-f", "json", GROUP_ID, RUN_ID],
                               group_run=RUN_WITH_MEMBERS)
    assert dict(zip(columns, values))["members"] == \
        RUN_WITH_MEMBERS["members"]


def test_a_dry_run_in_json_keeps_the_members_structured():
    client, (columns, values) = run(
        group.RecoverGroup,
        ["-f", "json", "--mode", "unplanned", "--confirm", "--dry-run",
         GROUP_ID],
        capabilities=DR_ENABLED, group_recover=PLAN)
    shown = dict(zip(columns, values))
    assert shown["members"] == PLAN["plan"]["members"]


def test_unplanned_recover_needs_the_acknowledgement_by_name():
    client = FakeClient({"capabilities": DR_ENABLED})
    app = types.SimpleNamespace(
        client_manager=types.SimpleNamespace(backup=client))
    cmd = group.RecoverGroup(app=app, app_args=None)
    parsed = cmd.get_parser("openstack test").parse_args(
        ["--mode", "unplanned", GROUP_ID])
    with pytest.raises(SystemExit):
        cmd.take_action(parsed)
    assert client.calls == []
    with pytest.raises(SystemExit):
        cmd.get_parser("openstack test").parse_args(
            ["--mode", "unplanned", "--confirm-primary-may-be-serving-writes",
             GROUP_ID])
    client, _ = run(group.RecoverGroup,
                    ["--mode", "unplanned", "--confirm", GROUP_ID],
                    capabilities=DR_ENABLED)
    args, kwargs = client.one("group_recover")
    assert args == (GROUP_ID, "unplanned")
    assert kwargs["confirm"] is True


def test_test_names_its_test_profile_and_reason():
    client, _ = run(group.TestGroup,
                    ["--test-profile", "dr-lab", "--reason",
                     "quarterly drill", GROUP_ID],
                    capabilities=DR_ENABLED, test_profile_find=TEST_PROFILE_ID)
    assert client.one("test_profile_find")[0] == ("dr-lab",)
    args, kwargs = client.one("group_test")
    assert args == (GROUP_ID,)
    assert kwargs == {"test_profile_id": TEST_PROFILE_ID,
                      "reason": "quarterly drill", "dry_run": False}


def test_resync_needs_its_confirmation():
    client = FakeClient({"capabilities": DR_ENABLED})
    app = types.SimpleNamespace(
        client_manager=types.SimpleNamespace(backup=client))
    cmd = group.ResyncGroup(app=app, app_args=None)
    with pytest.raises(SystemExit):
        cmd.take_action(cmd.get_parser("openstack test").parse_args([GROUP_ID]))
    assert client.calls == []
    with pytest.raises(SystemExit):
        cmd.get_parser("openstack test").parse_args(
            ["--confirm-discard-local-writes", GROUP_ID])
    client, _ = run(group.ResyncGroup, ["--confirm", GROUP_ID],
                    capabilities=DR_ENABLED)
    assert client.one("group_resync") == (
        (GROUP_ID,), {"confirm": True, "reason": None,
                      "skip_divergence_backup": False, "dry_run": False})
    client, _ = run(group.ResyncGroup,
                    ["--confirm", "--no-divergence-backup", GROUP_ID],
                    capabilities=DR_ENABLED)
    assert client.one("group_resync")[1]["skip_divergence_backup"] is True


def test_cleanup_sends_its_reason():
    client, _ = run(group.CleanupGroup, ["--reason", "superseded", GROUP_ID],
                    capabilities=DR_ENABLED)
    assert client.one("group_cleanup") == ((GROUP_ID,),
                                           {"reason": "superseded",
                                            "dry_run": False})


OPERATIONS = (
    (group.ReleaseGroup, [GROUP_ID], "group_release"),
    (group.RecoverGroup, ["--mode", "planned", GROUP_ID], "group_recover"),
    (group.RecoverGroup, ["--mode", "unplanned", "--confirm", GROUP_ID],
     "group_recover"),
    (group.TestGroup, [GROUP_ID], "group_test"),
    (group.ResyncGroup, ["--confirm", GROUP_ID], "group_resync"),
    (group.CleanupGroup, [GROUP_ID], "group_cleanup"),
    (group.AcknowledgeGroupSplitBrain, ["--confirm", GROUP_ID],
     "group_acknowledge"),
    (group.CreateGroupFailbackBinding, [GROUP_ID],
     "group_failback_bindings"),
)


@pytest.mark.parametrize("cls, argv, call", OPERATIONS,
                         ids=[f"{c.__name__}-{n}" for n, (c, _a, _m)
                              in enumerate(OPERATIONS)])
@pytest.mark.parametrize("caps, said", [
    ({"disaster_recovery": False, "disaster_recovery_reason": DR_REASON},
     DR_REASON),
    ({"disaster_recovery": False}, "failover is not available on this cloud"),
    ({}, "failover is not available on this cloud"),
    ({"dr": True}, "failover is not available on this cloud"),
])
def test_operations_stop_where_the_cloud_offers_none(cls, argv, call, caps,
                                                     said):
    client = FakeClient({"capabilities": caps})
    app = types.SimpleNamespace(
        client_manager=types.SimpleNamespace(backup=client))
    cmd = cls(app=app, app_args=None)
    parsed = cmd.get_parser("openstack test").parse_args(argv)
    with pytest.raises(SystemExit) as stopped:
        cmd.take_action(parsed)
    assert str(stopped.value) == said
    assert client.named(call) == []


def test_the_failover_command_is_gone():
    assert not hasattr(group, "FailoverGroup")
    pyproject = (pathlib.Path(__file__).resolve().parents[1]
                 / "pyproject.toml").read_text()
    assert "failover" not in pyproject.lower().split("[project.entry-points")[1]


def test_runs_are_listed_shown_and_steered():
    client, (columns, rows) = run(
        group.ListGroupRun, ["--limit", "5", GROUP_ID],
        group_runs=[{"id": RUN_ID, "operation": "test", "state": "running",
                     "phase": "boot"}])
    assert client.one("group_runs") == ((GROUP_ID,), {"limit": 5})
    assert rows[0][columns.index("Operation")] == "test"
    assert rows[0][columns.index("Phase")] == "boot"
    assert rows[0][columns.index("Status")] == "running"

    client, _ = run(group.ShowGroupRun, [GROUP_ID, RUN_ID],
                    group_run={"id": RUN_ID})
    assert client.one("group_run") == ((GROUP_ID, RUN_ID), {"include": None})
    client, _ = run(group.ShowGroupRun, ["--long", GROUP_ID, RUN_ID],
                    group_run={"id": RUN_ID})
    assert client.one("group_run")[1] == {"include": ["actions", "resources"]}
    for old in ("--actions", "--resources"):
        with pytest.raises(SystemExit):
            run(group.ShowGroupRun, [old, GROUP_ID, RUN_ID])

    for cls, call in ((group.CancelGroupRun, "run_cancel"),
                      (group.AbortGroupRun, "run_abort"),
                      (group.ResumeGroupRun, "run_resume")):
        client, (columns, values) = run(cls, [GROUP_ID, RUN_ID],
                                        **{call: ACCEPTED})
        assert client.one(call) == ((GROUP_ID, RUN_ID), {})
        assert dict(zip(columns, values))["job_id"] == JOB_ID


def test_group_sla_reads_the_groups_own_route():
    client, _ = run(group.ShowGroupSLA, [GROUP_ID], group_sla={"group_id": GROUP_ID})
    assert client.one("group_sla") == ((GROUP_ID,), {})


REMOVED_GROUP_FIELDS = ("rpo_target", "rto_target", "dr_site_id",
                        "primary_site_id", "transport", "floating_pool")


def test_group_create_names_its_policy_and_its_members_in_boot_order():
    client, _ = run(group.CreateGroup,
                    ["payments", "--policy", "gold", "--instance", "db",
                     "--instance", "app",
                     "--network-map", "prod-net=dr-net"],
                    policy_find=POLICY_ID, group_create={"id": GROUP_ID})
    assert client.one("policy_find")[0] == ("gold",)
    body = client.one("group_create")[0][0]
    assert body == {
        "name": "payments", "policy_id": POLICY_ID,
        "members": [{"instance_id": "db", "boot_order": 0},
                    {"instance_id": "app", "boot_order": 1}],
        "network_map": {"prod-net": "dr-net"}}
    for field in REMOVED_GROUP_FIELDS:
        assert field not in body
    with pytest.raises(SystemExit):
        run(group.CreateGroup,
            ["payments", "--policy", "gold", "--instance", "db",
             "--test-network-map", "prod-net=test-net"],
            policy_find=POLICY_ID)


def test_group_create_needs_a_policy():
    with pytest.raises(SystemExit):
        run(group.CreateGroup, ["payments", "--instance", "db"])


def test_group_create_no_longer_takes_the_policys_options():
    for argv in (["--rpo-target", "1h"], ["--rto-target", "30m"],
                 ["--floating-pool", "public"]):
        with pytest.raises(SystemExit):
            run(group.CreateGroup,
                ["payments", "--policy", "gold", "--instance", "db"] + argv,
                policy_find=POLICY_ID)


def test_group_runs_show_their_operation_and_groups_their_workload():
    assert "operation" in group.RUN_COLUMNS and "kind" not in group.RUN_COLUMNS
    _client, (columns, rows) = run(
        group.ListGroup, [],
        group_list=[{"id": GROUP_ID, "name": "payments", "state": "protected",
                     "workload": "running", "epoch": 3,
                     "active_run_id": RUN_ID,
                     "members": [{"instance_id": "a"}, {"instance_id": "b"}]}])
    row = dict(zip(columns, rows[0]))
    assert row["Member Count"] == 2
    assert row["Workload"] == "running" and row["Epoch"] == 3
    assert row["Status"] == "protected"
    assert "Custody" not in columns and "Custody Epoch" not in columns
    assert row["Active Run"] == RUN_ID


BINDING = {"id": BINDING_ID, "repository_id": REPO_ID, "origin_cloud": "cloud-a",
           "source_resource_id": "vol-1", "target_project_id": "proj-b",
           "standby_pool": "ferry-standby", "backups_imported": 4}


def test_binding_create_resolves_the_repository_and_sends_the_assertion():
    client, (columns, values) = run(
        recovery.CreateRecoveryBinding,
        ["--repository", "cold", "--origin-cloud", "cloud-a",
         "--source-project", "proj-a", "--resource", "vol-1",
         "--target-project", "proj-b", "--standby-pool", "ferry-standby",
         "--standby-prefix", "dr-"],
        repository_find=REPO_ID, binding_create=BINDING)
    assert client.one("repository_find")[0] == ("cold",)
    assert client.one("binding_create")[0][0] == {
        "repository_id": REPO_ID, "origin_cloud": "cloud-a",
        "source_project": "proj-a", "source_resource_id": "vol-1",
        "target_project_id": "proj-b", "standby_pool": "ferry-standby",
        "standby_prefix": "dr-"}
    assert dict(zip(columns, values))["tier"] == "warm"
    assert not [c for c in client.calls if c[0] == "site_find"]


def test_binding_create_resolves_the_standby_site_by_name():
    client, _ = run(
        recovery.CreateRecoveryBinding,
        ["--repository", REPO_ID, "--origin-cloud", "cloud-a",
         "--resource", "vol-1", "--target-project", "proj-b",
         "--standby-pool", "ferry-standby", "--standby-site", "cloud-b"],
        repository_find=REPO_ID, site_find=SITE_ID, binding_create=BINDING)
    assert client.one("site_find")[0] == ("cloud-b",)
    assert client.one("binding_create")[0][0]["standby_site_id"] == SITE_ID


def test_binding_create_refuses_what_the_api_would():
    with pytest.raises(SystemExit):
        run(recovery.CreateRecoveryBinding,
            ["--repository", "cold", "--origin-cloud", "cloud-a",
             "--resource", "vol-1"])
    with pytest.raises(SystemExit):
        run(recovery.CreateRecoveryBinding,
            ["--repository", "cold", "--origin-cloud", "cloud-a",
             "--resource", "vol-1", "--target-project", "proj-b",
             "--standby-prefix", "dr-"], repository_find=REPO_ID)


def test_binding_list_filters_and_shows_the_tier():
    client, (columns, rows) = run(
        recovery.ListRecoveryBinding,
        ["--repository", "cold", "--origin-cloud", "cloud-a",
         "--target-project", "proj-b"],
        repository_find=REPO_ID,
        binding_list=[BINDING, {"id": "b2", "origin_cloud": "cloud-a"}])
    assert client.one("binding_list")[1] == {
        "repository_id": REPO_ID, "origin_cloud": "cloud-a",
        "target_project_id": "proj-b"}
    assert [r[columns.index("Recovery Tier")] for r in rows] == ["warm", "cold"]
    assert "Rung" not in columns

    client, _ = run(recovery.ListRecoveryBinding, [], binding_list=[])
    assert client.one("binding_list")[1] == {
        "repository_id": None, "origin_cloud": None,
        "target_project_id": None}
    assert not client.named("repository_find")


def test_binding_show_and_delete():
    client, (columns, values) = run(recovery.ShowRecoveryBinding,
                                    [BINDING_ID], binding_show=BINDING)
    assert client.one("binding_show")[0] == (BINDING_ID,)
    assert dict(zip(columns, values))["backups_imported"] == 4

    client, _ = run(recovery.DeleteRecoveryBinding, [BINDING_ID, "b2"])
    assert [a for a, _k in client.named("binding_delete")] == \
        [(BINDING_ID,), ("b2",)]


DRY_RUN_TARGET = ["--repository", "cold", "--origin-cloud", "cloud-a",
                  "--resource", "vol-1", "--target-project", "proj-b"]
DRY_RUN_BODY = {"repository_id": REPO_ID, "origin_cloud": "cloud-a",
                "source_resource_id": "vol-1", "target_project_id": "proj-b"}


def test_binding_dry_run_is_a_create_that_creates_nothing(tmp_path):
    dry = DRY_RUN_TARGET + ["--dry-run"]
    client, (columns, values) = run(
        recovery.CreateRecoveryBinding,
        dry + ["--backup", BACKUP_ID,
               "--mapping-profile", "from-cloud-a",
               "--confirm-unresolved", "network:net-1",
               "--confirm-unresolved", "key_pair"],
        repository_find=REPO_ID, binding_create={"committable": True})
    args, kwargs = client.one("binding_create")
    assert args == (dict(DRY_RUN_BODY, backup_id=BACKUP_ID,
                         mapping_profile="from-cloud-a",
                         confirm_unresolved=["network:net-1", "key_pair"]),)
    assert kwargs == {"dry_run": True}
    shown = dict(zip(columns, values))
    assert shown == {"committable": True}

    client, _ = run(recovery.CreateRecoveryBinding, dry,
                    repository_find=REPO_ID)
    assert client.one("binding_create") == ((DRY_RUN_BODY,),
                                            {"dry_run": True})

    profile = tmp_path / "profile.yaml"
    profile.write_text("network_map:\n  prod-net: dr-net\n")
    client, _ = run(recovery.CreateRecoveryBinding,
                    dry + ["--mapping-profile-file", str(profile)],
                    repository_find=REPO_ID)
    assert client.one("binding_create")[0][0] == dict(
        DRY_RUN_BODY,
        inline_mapping_profile={"network_map": {"prod-net": "dr-net"}})

    with pytest.raises(SystemExit):
        run(recovery.CreateRecoveryBinding,
            dry + ["--mapping-profile", "x",
                   "--mapping-profile-file", str(profile)])
    for old in (["--profile", "x"], ["--profile-file", str(profile)]):
        with pytest.raises(SystemExit):
            run(recovery.CreateRecoveryBinding, dry + old)
    assert not hasattr(recovery, "DryRunRecoveryBinding")


@pytest.mark.parametrize("extra", [
    ["--backup", BACKUP_ID], ["--mapping-profile", "x"],
    ["--mapping-profile-file", "profile.yaml"],
    ["--confirm-unresolved", "network:net-1"]])
def test_binding_create_takes_the_resolution_options_only_on_a_dry_run(extra):
    client = FakeClient({"repository_find": REPO_ID})
    app = types.SimpleNamespace(
        client_manager=types.SimpleNamespace(backup=client))
    cmd = recovery.CreateRecoveryBinding(app=app, app_args=None)
    parsed = cmd.get_parser("openstack test").parse_args(DRY_RUN_TARGET + extra)
    with pytest.raises(SystemExit) as stopped:
        cmd.take_action(parsed)
    assert str(stopped.value) == f"{extra[0]} need --dry-run"
    assert client.calls == []


def test_mapping_profile_create_sends_the_maps_and_the_switches():
    client, _ = run(recovery.CreateMappingProfile,
                    ["from-cloud-a", "--origin-cloud", "cloud-a",
                     "--flavor-map", "m1.large=dr.large",
                     "--network-map", "prod-net=dr-net",
                     "--network-map", "mgmt=dr-mgmt",
                     "--volume-type-map", "ssd=dr-ssd",
                     "--floating-pool", "public",
                     "--flavor-fallback-by-spec", "--import-keypair"],
                    mapping_profile_create={"id": PROFILE_ID})
    assert client.one("mapping_profile_create")[0][0] == {
        "name": "from-cloud-a", "origin_cloud": "cloud-a",
        "flavor_map": {"m1.large": "dr.large"},
        "network_map": {"prod-net": "dr-net", "mgmt": "dr-mgmt"},
        "volume_type_map": {"ssd": "dr-ssd"},
        "floating_pool": "public",
        "flavor_fallback_by_spec": True, "import_keypair": True}


def test_mapping_profile_create_needs_only_a_name():
    client, _ = run(recovery.CreateMappingProfile, ["house"])
    assert client.one("mapping_profile_create")[0][0] == {"name": "house"}
    with pytest.raises(SystemExit):
        run(recovery.CreateMappingProfile, ["house", "--network-map", "x"])


def test_mapping_profile_list_show_and_delete():
    client, (columns, rows) = run(
        recovery.ListMappingProfile, [],
        mapping_profile_list=[{"id": PROFILE_ID, "name": "from-cloud-a",
                               "origin_cloud": "cloud-a"}])
    assert columns == ("ID", "Name", "Origin Cloud", "Flavor Map",
                       "Network Map", "Volume Type Map")
    assert rows[0][columns.index("Name")] == "from-cloud-a"

    client, (columns, values) = run(
        recovery.ShowMappingProfile, ["from-cloud-a"],
        mapping_profile_show={"id": PROFILE_ID, "name": "from-cloud-a"})
    assert client.one("mapping_profile_show")[0] == ("from-cloud-a",)
    assert dict(zip(columns, values))["id"] == PROFILE_ID

    client, _ = run(recovery.DeleteMappingProfile, ["from-cloud-a", PROFILE_ID])
    assert [a for a, _k in client.named("mapping_profile_delete")] == \
        [("from-cloud-a",), (PROFILE_ID,)]


def test_the_mapping_profile_commands_say_mapping_profile():
    for cls in (recovery.ListMappingProfile, recovery.ShowMappingProfile,
                recovery.CreateMappingProfile, recovery.DeleteMappingProfile):
        assert "mapping profile" in cls.__doc__
        assert "recovery profile" not in cls.__doc__


def test_standby_create_sends_the_registration():
    client, _ = run(standby.CreateStandby,
                    ["--target-project", "proj-b", "--target-domain", "acme",
                     "--resource", "vol-1", "--pool", "ferry-standby",
                     "--image-prefix", "dr-", "--site", "cloud-b",
                     "--group", GROUP_ID],
                    site_find=SITE_ID, group_find=GROUP_ID,
                    standby_create={"id": STANDBY_ID})
    assert client.one("site_find")[0] == ("cloud-b",)
    assert client.one("group_find")[0] == (GROUP_ID,)
    assert client.one("standby_create")[0][0] == {
        "project_id": "proj-b", "domain_id": "acme",
        "resource_id": "vol-1", "target_pool": "ferry-standby",
        "target_prefix": "dr-", "site_id": SITE_ID, "group_id": GROUP_ID}
    with pytest.raises(SystemExit):
        run(standby.CreateStandby, ["--resource", "vol-1"])
    with pytest.raises(SystemExit):
        run(standby.CreateStandby,
            ["--resource", "vol-1", "--pool", "ferry-standby"])
    with pytest.raises(SystemExit):
        run(standby.CreateStandby,
            ["--project", "proj-b", "--resource", "vol-1",
             "--pool", "ferry-standby"])


def test_standby_list_names_a_project():
    client, _ = run(standby.ListStandby, ["--project", "proj-b"],
                    standby_list=[])
    assert client.one("standby_list")[1] == {"project_id": "proj-b"}


def test_standby_list_show_delete_and_promote():
    _client, (columns, rows) = run(
        standby.ListStandby, [],
        standby_list=[{"id": STANDBY_ID, "resource_id": "vol-1",
                       "state": "degraded",
                       "applied_snap": "ferry-applied-p1"}])
    assert rows[0][columns.index("Status")] == "degraded"
    assert rows[0][columns.index("Applied Snapshot")] == "ferry-applied-p1"

    client, _ = run(standby.ShowStandby, [STANDBY_ID],
                    standby_show={"id": STANDBY_ID})
    assert client.one("standby_show")[0] == (STANDBY_ID,)

    client, _ = run(standby.DeleteStandby, [STANDBY_ID, "s2"])
    assert [a for a, _k in client.named("standby_delete")] == \
        [(STANDBY_ID,), ("s2",)]

    client, _ = run(standby.PromoteStandby,
                    ["--volume-type", "ssd", "--name-prefix", "recovered-",
                     STANDBY_ID],
                    standby_promote={"standby_id": STANDBY_ID, "volumes": []})
    assert client.one("standby_promote")[0] == (
        STANDBY_ID, {"volume_type": "ssd", "name_prefix": "recovered-"})

    client, _ = run(standby.PromoteStandby, [STANDBY_ID])
    assert client.one("standby_promote")[0] == (STANDBY_ID, None)


class RecordingClient(v1_client.Client):
    def __init__(self):
        self.sent = []
        self._timeout = None
        self._base = ""

    def request(self, method, path, body=None, params=None):
        self.sent.append((method, path, body, params))
        if method == "GET" and path == "/v1/recovery-bindings":
            return {"items": [{"id": BINDING_ID}], "limit": 50, "total": 1}
        if method == "GET" and path == "/v1/mapping-profiles":
            return {"items": [{"id": PROFILE_ID, "name": "from-cloud-a"}],
                    "limit": 50, "total": 1}
        if method == "GET" and path == "/v1/standbys":
            return {"items": [{"id": STANDBY_ID}], "limit": 50, "total": 1}
        return None

    def last(self):
        return self.sent[-1]


def test_a_registration_is_deleted_keeping_its_resources_only_when_asked():
    client = RecordingClient()
    base = f"/v1/protection-groups/{GROUP_ID}"
    client.group_delete(GROUP_ID)
    assert client.last() == ("DELETE", base, None, None)
    client.group_delete(GROUP_ID, keep_resources=True)
    assert client.last() == ("DELETE", base, None, {"keep_resources": "true"})


def test_the_dr_routes_live_under_the_group():
    client = RecordingClient()
    base = f"/v1/protection-groups/{GROUP_ID}"
    run_base = f"{base}/runs/{RUN_ID}"

    client.group_release(GROUP_ID)
    assert client.last() == ("POST", f"{base}/release", None, None)
    client.group_release(GROUP_ID, reason="moving",
                         override_recovery_readiness=True)
    assert client.last() == ("POST", f"{base}/release",
                             {"reason": "moving",
                              "override_recovery_readiness": True}, None)

    client.group_recover(GROUP_ID, "planned", wait_for_release="15m")
    assert client.last() == ("POST", f"{base}/recover",
                             {"mode": "planned", "wait_for_release": "15m"},
                             None)
    client.group_recover(GROUP_ID, "planned", overwrite_diverged=True)
    assert client.last() == ("POST", f"{base}/recover",
                             {"mode": "planned", "overwrite_diverged": True},
                             None)
    client.group_recover(GROUP_ID, "unplanned", confirm=True, reason="down")
    assert client.last() == ("POST", f"{base}/recover",
                             {"mode": "unplanned",
                              "confirm_primary_may_be_serving_writes": True,
                              "reason": "down"}, None)

    client.group_recover(GROUP_ID, "unplanned", confirm=True,
                         recovery_point="newest", max_recovery_point_age="2h",
                         dry_run=True)
    assert client.last() == ("POST", f"{base}/recover",
                             {"mode": "unplanned",
                              "confirm_primary_may_be_serving_writes": True,
                              "recovery_point": "newest",
                              "max_recovery_point_age": "2h"},
                             {"dry_run": "true"})

    client.group_test(GROUP_ID, test_profile_id=TEST_PROFILE_ID)
    assert client.last() == ("POST", f"{base}/test",
                             {"test_profile_id": TEST_PROFILE_ID}, None)
    client.group_test(GROUP_ID, reason="drill", dry_run=True)
    assert client.last() == ("POST", f"{base}/test", {"reason": "drill"},
                             {"dry_run": "true"})
    client.group_resync(GROUP_ID, confirm=True)
    assert client.last() == ("POST", f"{base}/resync",
                             {"confirm_discard_local_writes": True}, None)
    client.group_resync(GROUP_ID, confirm=True, skip_divergence_backup=True,
                        dry_run=True)
    assert client.last() == ("POST", f"{base}/resync",
                             {"confirm_discard_local_writes": True,
                              "skip_divergence_backup": True},
                             {"dry_run": "true"})
    client.group_cleanup(GROUP_ID, reason="superseded")
    assert client.last() == ("POST", f"{base}/cleanup",
                             {"reason": "superseded"}, None)
    client.group_cleanup(GROUP_ID, dry_run=True)
    assert client.last() == ("POST", f"{base}/cleanup", None,
                             {"dry_run": "true"})
    client.group_release(GROUP_ID, dry_run=True)
    assert client.last() == ("POST", f"{base}/release", None,
                             {"dry_run": "true"})
    client.group_acknowledge(GROUP_ID, confirm=True, reason="home survives")
    assert client.last() == ("POST", f"{base}/split-brain/acknowledge",
                             {"confirm_other_region_discarded": True,
                              "reason": "home survives"}, None)
    client.group_failback_bindings(GROUP_ID, dry_run=True)
    assert client.last() == ("POST", f"{base}/failback-bindings", None,
                             {"dry_run": "true"})

    client.group_sla(GROUP_ID)
    assert client.last() == ("GET", f"{base}/sla", None, None)
    client.group_runs(GROUP_ID, limit=5)
    assert client.last() == ("GET", f"{base}/runs", None, {"limit": 5})
    client.group_run(GROUP_ID, RUN_ID)
    assert client.last() == ("GET", run_base, None, None)
    client.group_run(GROUP_ID, RUN_ID, include=["actions", "resources"])
    assert client.last() == ("GET", run_base, None,
                             {"include": "actions,resources"})

    client.run_cancel(GROUP_ID, RUN_ID)
    assert client.last() == ("POST", f"{run_base}/cancel", None, None)
    client.run_abort(GROUP_ID, RUN_ID)
    assert client.last() == ("POST", f"{run_base}/abort", None, None)
    client.run_resume(GROUP_ID, RUN_ID)
    assert client.last() == ("POST", f"{run_base}/resume", None, None)

    source = pathlib.Path(v1_client.__file__).read_text()
    assert "dr-plans" not in source and "dr_failover" not in source
    assert 'group_find(group_id)}/retire"' not in source
    assert '}/arm"' not in source


def test_the_recovery_lists_unwrap_the_page_envelope():
    client = RecordingClient()
    assert client.binding_list(origin_cloud="cloud-a", repository_id=None) == \
        [{"id": BINDING_ID}]
    assert client.last() == ("GET", "/v1/recovery-bindings", None,
                             {"origin_cloud": "cloud-a"})
    assert client.mapping_profile_list()[0]["name"] == "from-cloud-a"
    assert client.last() == ("GET", "/v1/mapping-profiles", None, None)
    assert client.standby_list(project_id="proj-b") == [{"id": STANDBY_ID}]
    assert client.last() == ("GET", "/v1/standbys", None,
                             {"project_id": "proj-b"})


def test_a_mapping_profile_is_deleted_by_name():
    client = RecordingClient()
    client.mapping_profile_delete("from-cloud-a")
    assert client.last()[:2] == ("DELETE",
                                 f"/v1/mapping-profiles/{PROFILE_ID}")


def test_a_mapping_profile_is_shown_from_the_list():
    client = RecordingClient()
    assert client.mapping_profile_show("from-cloud-a") == {
        "id": PROFILE_ID, "name": "from-cloud-a"}
    assert client.mapping_profile_show(PROFILE_ID)["name"] == "from-cloud-a"
    assert all(method == "GET" and path == "/v1/mapping-profiles"
               for method, path, _b, _p in client.sent)


def test_group_set_sends_only_what_it_was_given():
    client, _ = run(group.SetGroup,
                    ["--name", "payments-2", "--instance", "db",
                     "--instance", "app", "--network-map", "prod=dr",
                     "--test-every", "720h", GROUP_ID],
                    group_update={"id": GROUP_ID})
    assert client.one("group_update") == ((GROUP_ID, {
        "name": "payments-2",
        "members": [{"instance_id": "db", "boot_order": 0},
                    {"instance_id": "app", "boot_order": 1}],
        "network_map": {"prod": "dr"}, "test_every": "720h"}), {})

    client, _ = run(group.SetGroup,
                    ["--policy", "gold", "--mapping-profile", "from-cloud-a",
                     "--test-profile", "dr-lab", "--accept-gap", "network:x",
                     GROUP_ID],
                    policy_find=POLICY_ID, mapping_profile_find=PROFILE_ID,
                    test_profile_find=TEST_PROFILE_ID,
                    group_update={"id": GROUP_ID})
    assert client.one("group_update")[0][1] == {
        "policy_id": POLICY_ID, "mapping_profile_id": PROFILE_ID,
        "test_profile_id": TEST_PROFILE_ID, "accept_gaps": ["network:x"]}

    with pytest.raises(SystemExit):
        run(group.SetGroup, [GROUP_ID])


def test_the_delegation_is_created_and_deleted():
    client, _ = run(group.CreateGroupDelegation,
                    ["--expires-in", "720h", GROUP_ID],
                    group_delegation_create={"active": True})
    assert client.one("group_delegation_create") == (
        (GROUP_ID,), {"expires_in": "720h"})
    client, _ = run(group.DeleteGroupDelegation, [GROUP_ID])
    assert client.one("group_delegation_delete") == ((GROUP_ID,), {})

    client = RecordingClient()
    client.group_update(GROUP_ID, {"name": "payments-2"})
    assert client.last() == ("PATCH", f"/v1/protection-groups/{GROUP_ID}",
                             {"name": "payments-2"}, None)


def test_the_recovery_routes():
    client = RecordingClient()
    client.binding_create({"origin_cloud": "cloud-a"})
    assert client.last() == ("POST", "/v1/recovery-bindings",
                             {"origin_cloud": "cloud-a"}, None)
    client.binding_show(BINDING_ID)
    assert client.last()[:2] == ("GET", f"/v1/recovery-bindings/{BINDING_ID}")
    client.binding_delete(BINDING_ID)
    assert client.last()[:2] == ("DELETE",
                                 f"/v1/recovery-bindings/{BINDING_ID}")
    client.binding_create({"origin_cloud": "cloud-a"}, dry_run=True)
    assert client.last() == ("POST", "/v1/recovery-bindings",
                             {"origin_cloud": "cloud-a"}, {"dry_run": "true"})
    assert "/dry-run" not in pathlib.Path(v1_client.__file__).read_text()
    client.mapping_profile_create({"name": "house"})
    assert client.last()[:2] == ("POST", "/v1/mapping-profiles")
    client.standby_create({"resource_id": "vol-1"})
    assert client.last()[:2] == ("POST", "/v1/standbys")
    client.standby_show(STANDBY_ID)
    assert client.last()[:2] == ("GET", f"/v1/standbys/{STANDBY_ID}")
    client.standby_delete(STANDBY_ID)
    assert client.last()[:2] == ("DELETE", f"/v1/standbys/{STANDBY_ID}")
    client.standby_promote(STANDBY_ID, {"volume_type": "ssd"})
    assert client.last() == ("POST", f"/v1/standbys/{STANDBY_ID}/promote",
                             {"volume_type": "ssd"}, None)
