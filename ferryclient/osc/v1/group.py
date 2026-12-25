# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""``openstack backup group ...``: protection groups and failover."""

from ferryclient.osc.v1 import base

COLUMNS = ("id", "name", "role", "state", "workload", "epoch",
           "active_run_id", "member_count", "created_at")
RUN_COLUMNS = ("id", "operation", "mode", "state", "phase", "started_at",
               "finished_at")
MIRROR_COLUMNS = ("member_instance_id", "pool", "image", "global_id", "role",
                  "state", "mirror_state", "peer_site", "peer_state",
                  "last_complete_at", "lag_seconds", "split_brain", "error")
RECOVER_MODES = ("planned", "unplanned")
RECOVERY_POINTS = ("aligned", "newest")
ROLES = ("primary", "recovery")


class ListGroup(base.FerryLister):
    """List protection groups."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--limit", type=int,
                            help="maximum groups returned")
        parser.add_argument("--project", metavar="<project>",
                            dest="project_id",
                            help="filter by project (operator)")
        parser.add_argument("--role", metavar="<role>", choices=ROLES,
                            help="primary (created here) or recovery (another "
                                 "region's group)")
        return parser

    def take_action(self, parsed_args):
        groups = self.app_client.group_list(
            limit=parsed_args.limit, project_id=parsed_args.project_id,
            role=parsed_args.role)
        groups = [dict(g, member_count=len(g.get("members") or []))
                  for g in groups]
        return base.listing(groups, COLUMNS, parsed_args)


class ShowGroup(base.FerryShowOne):
    """Show a protection group."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.group_show(parsed_args.group), parsed_args)


class CreateGroup(base.FerryShowOne):
    """Create a protection group.

    A group is the unit of failover: its instances recover together, to one
    consistent moment, in the boot order given. The policy's recovery section
    sets the site, the recovery tier and the objectives, and every member must
    already be under a plan with that policy. --network-map maps a network in
    the recovery region's backup to one here for a failback that rebuilds a
    member whose original is gone, and a failover uses the registration's map.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("name", metavar="<name>", help="group name")
        parser.add_argument("--policy", metavar="<policy>", dest="policy_id",
                            required=True,
                            help="protection policy, by name or id, that every "
                                 "member's plan uses")
        parser.add_argument("--instance", metavar="<instance>",
                            action="append", dest="instances", required=True,
                            help="instance to include, in boot order "
                                 "(repeatable)")
        parser.add_argument("--network-map", metavar="<from=to>",
                            action="append", dest="network_map",
                            help="network map used only by a failback rebuild "
                                 "(repeatable)")
        return parser

    def take_action(self, parsed_args):
        members = [
            {"instance_id": instance, "boot_order": order}
            for order, instance in enumerate(parsed_args.instances)
        ]
        body = {
            "name": parsed_args.name,
            "policy_id": self.app_client.policy_find(parsed_args.policy_id),
            "members": members,
        }
        if parsed_args.network_map:
            body["network_map"] = base.parse_properties(
                parsed_args.network_map, flag="--network-map")
        return base.show(self.app_client.group_create(body), parsed_args)


class SetGroup(base.FerryShowOne):
    """Change a protection group or a recovery registration.

    --instance replaces the members, in boot order. A recovery registration
    takes the mapping profile, test profile, test cadence and accepted gaps.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("--name", metavar="<name>", help="new group name")
        parser.add_argument("--policy", metavar="<policy>", dest="policy_id",
                            help="protection policy, by name or id")
        parser.add_argument("--instance", metavar="<instance>",
                            action="append", dest="instances",
                            help="member instance, in boot order, replacing "
                                 "the members (repeatable)")
        parser.add_argument("--network-map", metavar="<from=to>",
                            action="append", dest="network_map",
                            help="network map, replacing the map (repeatable)")
        parser.add_argument("--mapping-profile", metavar="<profile>",
                            help="mapping profile, by name or id")
        parser.add_argument("--test-profile", metavar="<test-profile>",
                            dest="test_profile_id",
                            help="test profile, by name or id")
        parser.add_argument("--test-every", metavar="<duration>",
                            help="test cadence, e.g. 720h")
        parser.add_argument("--accept-gap", metavar="<element>",
                            action="append", dest="accept_gaps",
                            help="unmapped element to accept, replacing the "
                                 "list (repeatable)")
        return parser

    def take_action(self, parsed_args):
        client = self.app_client
        body = {}
        if parsed_args.name:
            body["name"] = parsed_args.name
        if parsed_args.policy_id:
            body["policy_id"] = client.policy_find(parsed_args.policy_id)
        if parsed_args.instances:
            body["members"] = [
                {"instance_id": instance, "boot_order": order}
                for order, instance in enumerate(parsed_args.instances)]
        if parsed_args.network_map:
            body["network_map"] = base.parse_properties(
                parsed_args.network_map, flag="--network-map")
        if parsed_args.mapping_profile:
            body["mapping_profile_id"] = client.mapping_profile_find(
                parsed_args.mapping_profile)
        if parsed_args.test_profile_id:
            body["test_profile_id"] = client.test_profile_find(
                parsed_args.test_profile_id)
        if parsed_args.test_every:
            body["test_every"] = parsed_args.test_every
        if parsed_args.accept_gaps:
            body["accept_gaps"] = parsed_args.accept_gaps
        if not body:
            raise SystemExit("no change requested")
        return base.show(client.group_update(parsed_args.group, body),
                         parsed_args)


class RegisterGroup(base.FerryShowOne):
    """Register this region's recovery of another region's group (operator).

    Members, boot order and promise come from the group document its home
    wrote to a repository this region reads (``openstack backup repository
    group list``). Every member is bound to the target project, with a standby
    in ``--standby-pool`` for a warm group, and members added at home follow.
    A member already bound to another project is refused with
    ``binding_conflict``.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group_uid", metavar="<group-uid>",
                            help="the group's uid, as its home minted it")
        parser.add_argument("--repository", metavar="<repository>",
                            required=True,
                            help="repository the group's document was read "
                                 "from, by name or id")
        parser.add_argument("--origin-cloud", metavar="<cloud>",
                            help="cloud that wrote the document, refused if "
                                 "the document differs")
        parser.add_argument("--target-project", metavar="<project>",
                            required=True,
                            help="project here the group recovers into")
        parser.add_argument("--target-domain", metavar="<domain>",
                            help="domain of the target project, if the service "
                                 "cannot look it up")
        parser.add_argument("--policy", metavar="<policy>", dest="policy_id",
                            required=True,
                            help="local policy, by name or id, whose recovery "
                                 "site is the group's home")
        parser.add_argument("--name", metavar="<name>",
                            help="name here, default the group's name")
        parser.add_argument("--mapping-profile", metavar="<profile>",
                            help="mapping profile for the home's flavors and "
                                 "networks, by name or id")
        parser.add_argument("--test-profile", metavar="<test-profile>",
                            dest="test_profile_id",
                            help="test profile, by name or id, the group's "
                                 "tests run under")
        parser.add_argument("--test-every", metavar="<duration>",
                            help="test cadence, e.g. 720h, default the "
                                 "cadence the policy promised")
        parser.add_argument("--standby-pool", metavar="<pool>",
                            help="pool the members' standbys live in, "
                                 "required for a warm group")
        parser.add_argument("--standby-site", metavar="<site>",
                            help="site the standbys live at, by name or id, "
                                 "default this cloud's")
        parser.add_argument("--standby-prefix", metavar="<prefix>",
                            help="prefix for the standbys' image names")
        parser.add_argument("--accept-gap", metavar="<element>",
                            action="append", dest="accept_gaps",
                            help="unmapped element to accept, e.g. "
                                 "network:net-1 (repeatable)")
        parser.add_argument("--network-map", metavar="<from=to>",
                            action="append", dest="network_map",
                            help="home network to network here (repeatable)")
        return parser

    def take_action(self, parsed_args):
        if (parsed_args.standby_site or parsed_args.standby_prefix) and \
                not parsed_args.standby_pool:
            raise SystemExit("--standby-site and --standby-prefix need "
                             "--standby-pool")
        client = self.app_client
        profile = None
        if parsed_args.mapping_profile:
            profile = client.mapping_profile_find(parsed_args.mapping_profile)
        site = None
        if parsed_args.standby_site:
            site = client.site_find(parsed_args.standby_site)
        test_profile = None
        if parsed_args.test_profile_id:
            test_profile = client.test_profile_find(
                parsed_args.test_profile_id)
        return base.show(client.group_register(
            client.repository_find(parsed_args.repository),
            parsed_args.group_uid,
            parsed_args.target_project,
            client.policy_find(parsed_args.policy_id),
            origin_cloud=parsed_args.origin_cloud,
            name=parsed_args.name,
            target_domain_id=parsed_args.target_domain,
            mapping_profile_id=profile,
            test_profile_id=test_profile,
            test_every=parsed_args.test_every,
            standby_pool=parsed_args.standby_pool,
            standby_site_id=site,
            standby_prefix=parsed_args.standby_prefix,
            accept_gaps=parsed_args.accept_gaps,
            network_map=base.parse_properties(parsed_args.network_map,
                                              flag="--network-map")),
            parsed_args)


class ShowGroupReadiness(base.FerryShowOne):
    """Show whether a group could be recovered right now, member by member.

    Where the group recovers, what each member would recover to and what a
    recover would refuse. Where the group runs, what the recovery region last
    reported, and how old that report is.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.group_readiness(parsed_args.group),
                         parsed_args)


class ListGroupMirror(base.FerryLister):
    """List a hot group's mirrored disks as this region's cluster reads them.

    One row per disk: its role and status here, the peer cluster's status,
    the newest complete mirror snapshot, how far behind the RPO target it is,
    and whether either cluster reports split brain.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        return parser

    def take_action(self, parsed_args):
        mirror = self.app_client.group_mirror(parsed_args.group) or {}
        return base.listing(mirror.get("images") or [], MIRROR_COLUMNS,
                            parsed_args)


class CreateGroupDelegation(base.FerryShowOne):
    """Create the delegation this region uses to act in the group's project.

    A recover, and a failback at home, build or start servers in the group's
    project through this delegation, and creating it again replaces it. A
    release, a resync, a cleanup and a test do not use it. Create it with a
    token scoped to the group's project and issued to a member of it (a
    system-scoped token gets 403), or have an operator grant this region's
    service user a role in the project instead.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("--expires-in", metavar="<duration>",
                            help="how long the delegation lasts, 1h to 8784h, "
                                 "default 90 days")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.group_delegation_create(
            parsed_args.group, expires_in=parsed_args.expires_in), parsed_args)


class DeleteGroupDelegation(base.FerryCommand):
    """Remove the group's delegation."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        return parser

    def take_action(self, parsed_args):
        self.app_client.group_delegation_delete(parsed_args.group)


class DeleteGroup(base.FerryCommand):
    """Delete one or more protection groups.

    A recovery registration whose runs built servers, volumes, ports or
    floating addresses here and kept them is refused while they are still
    held: clean it up first, or fail it back and then clean it up where the
    workload runs here. --keep-resources deletes it anyway and leaves them
    to the project as they are.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>", nargs="+",
                            help="group, by name or id")
        parser.add_argument("--keep-resources", action="store_true",
                            help="delete a registration whose runs still hold "
                                 "resources (operator)")
        return parser

    def take_action(self, parsed_args):
        for group in parsed_args.group:
            self.app_client.group_delete(
                group, keep_resources=parsed_args.keep_resources)


def _require_dr(client):
    caps = client.capabilities() or {}
    if caps.get("disaster_recovery") is not True:
        raise SystemExit(caps.get("disaster_recovery_reason")
                         or "failover is not available on this cloud")


def _run_view(resp):
    if not isinstance(resp, dict) or "run" not in resp:
        return resp
    view = dict(resp.get("run") or {})
    if resp.get("job_id"):
        view["job_id"] = resp["job_id"]
    return view


def _plan_member_line(member):
    who = member.get("instance_id") or "-"
    if member.get("name"):
        who = f"{member['name']} ({who})"
    line = f"{member.get('boot_order', '-')} {who}: backup " \
           f"{member.get('backup_id') or '-'}"
    if member.get("recovery_point_at"):
        line += f" at {member['recovery_point_at']}"
    if member.get("partial"):
        line += " (partial)"
    if member.get("return_to_original"):
        line += ", returns to its original"
        if member.get("delta"):
            line += " (changes only)"
        elif member.get("delta_reason"):
            line += f" (full copy: {member['delta_reason']})"
    elif member.get("rebuild"):
        line += ", rebuilt"
    elif member.get("running_instance_id"):
        line += f", stops {member['running_instance_id']}"
    diverged = [d.get("resource_id") for d in member.get("divergence") or []
                if d.get("diverged")]
    if diverged:
        line += f", diverged: {', '.join(diverged)}"
    if member.get("divergence_unverifiable"):
        line += f", not checked: {member['divergence_unverifiable']}"
    return line


def _run_member_line(member):
    who = member.get("source_instance_id") or "-"
    if member.get("name"):
        who = f"{member['name']} ({who})"
    line = f"{member.get('boot_order', '-')} {who}: {member.get('state')}"
    for label, key in (("instance", "instance_id"), ("booted", "booted_at"),
                       ("healthy", "healthy_at"), ("error", "error")):
        if member.get(key):
            line += f", {label} {member[key]}"
    return line


def _run_show_view(run, parsed_args):
    if not isinstance(run, dict) or base.structured(parsed_args) \
            or not run.get("members"):
        return run
    return dict(run, members="\n".join(
        _run_member_line(m) for m in run["members"]))


def _plan_view(resp, parsed_args):
    plan = dict((resp or {}).get("plan") or {})
    plan["dry_run"] = True
    if not base.structured(parsed_args):
        plan["members"] = "\n".join(
            _plan_member_line(m) for m in plan.get("members") or [])
    return plan


def _run_or_plan(resp, parsed_args):
    if parsed_args.dry_run:
        return base.show(_plan_view(resp, parsed_args), parsed_args)
    return base.show(_run_view(resp), parsed_args)


class ReleaseGroup(base.FerryShowOne):
    """Release a protection group where it runs: stop it, take its last copy and hand it over.

    The members' plans pause, each instance is locked and stopped, a final
    backup of each is taken and copied, and the release record the recovery
    region verifies is written. Until that record is written, a failure
    starts the instances again and resumes the plans.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("--reason", metavar="<reason>",
                            help="why the group is released, recorded with "
                                 "the run")
        parser.add_argument("--force", action="store_true",
                            help="release without a fresh recovery-region "
                                 "readiness report (operator)")
        parser.add_argument("--dry-run", action="store_true",
                            help="show what would stop and the recovery "
                                 "region's last report")
        return parser

    def take_action(self, parsed_args):
        _require_dr(self.app_client)
        return _run_or_plan(self.app_client.group_release(
            parsed_args.group, reason=parsed_args.reason,
            override_recovery_readiness=parsed_args.force,
            dry_run=parsed_args.dry_run), parsed_args)


class RecoverGroup(base.FerryShowOne):
    """Recover a protection group here, planned after a release or unplanned without one.

    At the group's home a planned recover is the failback: each member
    returns to its original instance, copying only what changed where it
    can, and the recover refuses if an original was written after it was
    released. --overwrite (operator) comes home anyway: each diverged
    original is stopped, kept as a divergence backup, and written over in
    full. An unplanned recover at home takes the originals back as they are.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("--mode", metavar="<mode>", choices=RECOVER_MODES,
                            required=True,
                            help="planned (after a verifiable release) or "
                                 "unplanned (operator)")
        parser.add_argument("--confirm", action="store_true",
                            help="accept that the other region may serve "
                                 "writes, required for unplanned")
        parser.add_argument("--wait-for-release", metavar="<duration>",
                            help="planned only: wait up to this long, at most "
                                 "30m, for the release")
        parser.add_argument("--recovery-point", metavar="<choice>",
                            choices=RECOVERY_POINTS,
                            help="aligned (default, one common instant) or "
                                 "newest (per member)")
        parser.add_argument("--max-recovery-point-age", metavar="<duration>",
                            help="refuse if any member's recovery point is "
                                 "older than this, e.g. 2h")
        parser.add_argument("--overwrite", action="store_true",
                            help="overwrite diverged originals, keeping "
                                 "divergence backups (operator)")
        parser.add_argument("--dry-run", action="store_true",
                            help="show each member and the backup it would "
                                 "recover to")
        parser.add_argument("--reason", metavar="<reason>",
                            help="why the group is recovered, recorded with "
                                 "the run")
        return parser

    def take_action(self, parsed_args):
        if parsed_args.mode == "unplanned" and not parsed_args.confirm:
            raise SystemExit("an unplanned recover needs --confirm")
        if parsed_args.overwrite and parsed_args.mode != "planned":
            raise SystemExit(
                "--overwrite applies only to a planned failback at the "
                "group's home")
        _require_dr(self.app_client)
        resp = self.app_client.group_recover(
            parsed_args.group, parsed_args.mode, confirm=parsed_args.confirm,
            reason=parsed_args.reason,
            wait_for_release=parsed_args.wait_for_release,
            recovery_point=parsed_args.recovery_point,
            max_recovery_point_age=parsed_args.max_recovery_point_age,
            overwrite_diverged=parsed_args.overwrite,
            dry_run=parsed_args.dry_run)
        return _run_or_plan(resp, parsed_args)


class TestGroup(base.FerryShowOne):
    """Test a protection group's recovery on an isolated test network, then delete it."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("--test-profile", metavar="<test-profile>",
                            dest="test_profile_id",
                            help="test profile, by name or id, required if "
                                 "the registration names none")
        parser.add_argument("--dry-run", action="store_true",
                            help="show each member and the test profile it "
                                 "would be built under")
        parser.add_argument("--reason", metavar="<reason>",
                            help="why the test is run, recorded with the run")
        return parser

    def take_action(self, parsed_args):
        _require_dr(self.app_client)
        test_profile = None
        if parsed_args.test_profile_id:
            test_profile = self.app_client.test_profile_find(
                parsed_args.test_profile_id)
        resp = self.app_client.group_test(
            parsed_args.group, test_profile_id=test_profile,
            reason=parsed_args.reason, dry_run=parsed_args.dry_run)
        return _run_or_plan(resp, parsed_args)


class ResyncGroup(base.FerryShowOne):
    """Discard this region's divergence after backing it up (operator).

    The members are locked and stopped, what they wrote since the other
    region recovered the group is kept as a backup labelled with the one it
    diverged from, and this region becomes standby while the workload runs in
    the other region.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("--confirm", action="store_true",
                            help="accept that writes here since the takeover "
                                 "are discarded (required)")
        parser.add_argument("--no-divergence-backup", action="store_true",
                            help="stop the members without first backing up "
                                 "what diverged here")
        parser.add_argument("--dry-run", action="store_true",
                            help="show which members diverged and the other "
                                 "region's record")
        parser.add_argument("--reason", metavar="<reason>",
                            help="why the group is resynced, recorded with "
                                 "the run")
        return parser

    def take_action(self, parsed_args):
        if not parsed_args.confirm:
            raise SystemExit("a resync needs --confirm")
        _require_dr(self.app_client)
        return _run_or_plan(self.app_client.group_resync(
            parsed_args.group, confirm=True, reason=parsed_args.reason,
            skip_divergence_backup=parsed_args.no_divergence_backup,
            dry_run=parsed_args.dry_run), parsed_args)


class CleanupGroup(base.FerryShowOne):
    """Clean up what a superseded recovery left in this region.

    The stopped servers are deleted and their volumes unmanaged, not
    deleted: the data stays in the storage pool and leaves the cloud's
    inventory. The ports and floating IPs the recovery created are deleted.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("--dry-run", action="store_true",
                            help="show what would be removed and start "
                                 "nothing")
        parser.add_argument("--reason", metavar="<reason>",
                            help="why the group is cleaned up, recorded "
                                 "with the run")
        return parser

    def take_action(self, parsed_args):
        _require_dr(self.app_client)
        return _run_or_plan(self.app_client.group_cleanup(
            parsed_args.group, reason=parsed_args.reason,
            dry_run=parsed_args.dry_run), parsed_args)


class AcknowledgeGroupSplitBrain(base.FerryShowOne):
    """Keep this region's copy after a split brain (system administrator).

    Both regions ran the group. Acknowledging says this region's copy
    survives: the group here is protected again at a newer epoch, and
    the other region refuses to run its copy until a resync there. The
    opposite choice is a resync here.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("--confirm", action="store_true",
                            help="accept that the other region's copy is "
                                 "discarded (required)")
        parser.add_argument("--reason", metavar="<reason>",
                            help="why this region's copy is kept, recorded "
                                 "with the acknowledgement")
        return parser

    def take_action(self, parsed_args):
        if not parsed_args.confirm:
            raise SystemExit("an acknowledgement needs --confirm")
        _require_dr(self.app_client)
        resp = self.app_client.group_acknowledge(
            parsed_args.group, confirm=True, reason=parsed_args.reason) or {}
        group = resp.get("group") or {}
        return base.show({"id": group.get("id"), "state": group.get("state"),
                          "workload": group.get("workload"),
                          "epoch": resp.get("epoch"),
                          "record_run_id": resp.get("record_run_id")},
                         parsed_args)


FAILBACK_BINDING_COLUMNS = ("member", "recovered_instance", "binding",
                            "state")


class CreateGroupFailbackBinding(base.FerryLister):
    """Bind the instances another region recovered back to this group's members (operator).

    Run at the group's home. Each instance in the other region's recovery
    record is bound to the member it came from, in the group's project, and
    this region then reads the backups taken of it there. Existing bindings are
    left alone.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("--dry-run", action="store_true",
                            help="show the bindings and create nothing")
        parser.add_argument("--reason", metavar="<reason>",
                            help="why the bindings are created, recorded "
                                 "with them")
        return parser

    def take_action(self, parsed_args):
        _require_dr(self.app_client)
        resp = self.app_client.group_failback_bindings(
            parsed_args.group, reason=parsed_args.reason,
            dry_run=parsed_args.dry_run) or {}
        rows = []
        for b in resp.get("bindings") or []:
            binding = b.get("binding") or {}
            state = "created"
            if b.get("existing"):
                state = "already bound"
            elif resp.get("dry_run"):
                state = "would be created"
            rows.append({"member": b.get("instance_id"),
                         "recovered_instance": binding.get(
                             "source_resource_id"),
                         "binding": binding.get("id"), "state": state})
        return base.listing(rows, FAILBACK_BINDING_COLUMNS, parsed_args)


class ShowGroupSLA(base.FerryShowOne):
    """Show a group's recovery objectives against what it actually achieves."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.group_sla(parsed_args.group),
                         parsed_args)


class ListGroupRun(base.FerryLister):
    """List a group's runs: releases, recovers, tests, resyncs and cleanups."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("--limit", type=int,
                            help="maximum runs returned")
        return parser

    def take_action(self, parsed_args):
        runs = self.app_client.group_runs(parsed_args.group,
                                          limit=parsed_args.limit)
        return base.listing(runs, RUN_COLUMNS, parsed_args)


class ShowGroupRun(base.FerryShowOne):
    """Show one run, with --long its journal and its resources."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("run", metavar="<run>", help="run id")
        parser.add_argument("--long", action="store_true",
                            help="include the run's journal and its resources")
        return parser

    def take_action(self, parsed_args):
        include = ["actions", "resources"] if parsed_args.long else None
        return base.show(_run_show_view(
            self.app_client.group_run(parsed_args.group, parsed_args.run,
                                      include=include),
            parsed_args), parsed_args)


class CancelGroupRun(base.FerryShowOne):
    """Cancel a run before its point of no return and tear down what it built."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("run", metavar="<run>", help="run id")
        return parser

    def take_action(self, parsed_args):
        return base.show(_run_view(self.app_client.run_cancel(
            parsed_args.group, parsed_args.run)), parsed_args)


class AbortGroupRun(base.FerryShowOne):
    """Stop a run past its point of no return, leaving everything as it is (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("run", metavar="<run>", help="run id")
        return parser

    def take_action(self, parsed_args):
        return base.show(_run_view(self.app_client.run_abort(
            parsed_args.group, parsed_args.run)), parsed_args)


class ResumeGroupRun(base.FerryShowOne):
    """Resume a halted run where its journal left off."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("group", metavar="<group>",
                            help="group, by name or id")
        parser.add_argument("run", metavar="<run>", help="run id")
        return parser

    def take_action(self, parsed_args):
        return base.show(_run_view(self.app_client.run_resume(
            parsed_args.group, parsed_args.run)), parsed_args)


