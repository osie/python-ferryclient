# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""``openstack backup plan ...``: which resources run under which policy."""

from ferryclient.osc.v1 import base

COLUMNS = ("id", "name", "enabled", "resource_kind", "policy",
           "next_run_at", "blockers")

MISSED_BACKUP_COLUMNS = ("scheduled_for", "deadline", "reason", "recorded_at")

EXCEPTION_COLUMNS = ("resource_id", "resource_kind", "disposition", "reason",
                     "detail")

EXCLUDE_DISK_HELP = "disk to leave out, as resource-id[:locator] (repeatable)"

POLICY_HELP = "protection policy this plan runs under, by name or id"

CONSISTENCY_HELP = "filesystem (freeze the guest) or crash, not for buckets"


def _disk_selectors(values):
    """Parse repeated ``id[:locator]`` values into the wire form."""
    out = []
    for item in values or []:
        item = item.strip()
        resource_id, _, locator = item.partition(":")
        resource_id = resource_id.strip()
        if not resource_id:
            raise SystemExit(f"--exclude-disk: {item!r} names no resource")
        selector = {"resource_id": resource_id}
        if locator.strip():
            selector["locator"] = locator.strip()
        out.append(selector)
    return out


def _named_policy(plans):
    out = []
    for plan in plans:
        row = dict(plan)
        policy = row.get("policy")
        if isinstance(policy, dict):
            row["policy"] = policy.get("name") or policy.get("id")
        out.append(row)
    return out


class ListPlan(base.FerryLister):
    """List protection plans."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--enabled", action="store_true", default=None,
                            help="only enabled plans")
        parser.add_argument("--resource-kind", metavar="<kind>",
                            help="volume, instance or bucket")
        parser.add_argument("--limit", type=int, help="maximum plans returned")
        parser.add_argument("--project", metavar="<project>",
                            dest="project_id",
                            help="filter by project (operator)")
        return parser

    def take_action(self, parsed_args):
        plans = self.app_client.plan_list(
            enabled=parsed_args.enabled,
            resource_kind=parsed_args.resource_kind,
            limit=parsed_args.limit,
            project_id=parsed_args.project_id,
        )
        return base.listing(_named_policy(plans), COLUMNS, parsed_args)


class ShowPlan(base.FerryShowOne):
    """Show a protection plan, its policy, and any exceptions it carries."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("plan", metavar="<plan>",
                            help="plan, by name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.plan_show(parsed_args.plan), parsed_args)


class CreatePlan(base.FerryShowOne):
    """Create a protection plan.

    The schedule and retention come from the policy the plan names (see
    ``openstack backup policy list``). A disk left out with --exclude-disk
    makes every backup of the plan partial. A workload the service can protect
    only in part is refused unless --accept-partial-coverage names its digest.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("name", metavar="<name>", help="plan name")
        parser.add_argument("--resource-kind", metavar="<kind>", required=True,
                            help="volume, instance or bucket")
        parser.add_argument("--resource", metavar="<id>", action="append",
                            dest="resource_ids", default=[], required=True,
                            help="resource to protect (repeatable)")
        parser.add_argument("--policy", metavar="<policy>", required=True,
                            help=POLICY_HELP)
        # There is deliberately no flag here for naming the storage namespace
        # this plan writes into. That namespace is derived, and a tenant
        # choosing it is a tenant configuring the operator's storage. The
        # encryption choice is the whole of what a tenant decides.
        parser.add_argument("--encryption", metavar="<mode>",
                            choices=["barbican", "none"],
                            help="barbican (own key and isolated storage) or "
                                 "none (unencrypted)")
        parser.add_argument("--consistency", metavar="<level>",
                            choices=["crash", "filesystem"],
                            help=CONSISTENCY_HELP)
        parser.add_argument("--exclude-disk", metavar="<id[:locator]>",
                            action="append", dest="exclude_disks",
                            help=EXCLUDE_DISK_HELP)
        parser.add_argument("--property", metavar="<key=value>",
                            action="append", dest="properties",
                            help="label copied onto every backup this plan "
                                 "writes (repeatable)")
        parser.add_argument("--accept-partial-coverage", metavar="<digest>",
                            help="accept partial coverage by the digest from "
                                 "the 409 or resource list")
        return parser

    def take_action(self, parsed_args):
        body = {
            "name": parsed_args.name,
            "resource_kind": parsed_args.resource_kind,
            "resource_ids": parsed_args.resource_ids,
            "policy_id": self.app_client.policy_find(parsed_args.policy),
        }
        if parsed_args.encryption:
            body["encryption"] = parsed_args.encryption
        if parsed_args.consistency:
            body["consistency"] = parsed_args.consistency
        if parsed_args.exclude_disks:
            body["excluded_disks"] = _disk_selectors(parsed_args.exclude_disks)
        labels = base.parse_properties(parsed_args.properties)
        if labels:
            body["labels"] = labels
        if parsed_args.accept_partial_coverage:
            body["partial_coverage"] = {
                "accept": True,
                "digest": parsed_args.accept_partial_coverage,
            }
        return base.show(self.app_client.plan_create(body), parsed_args)


class SetPlan(base.FerryCommand):
    """Update a protection plan.

    A tenant may change the name, the resources, the disks left out, whether
    the plan runs, and the policy among those offered to the project. A move
    to a weaker policy, or off a mandatory one, needs an operator.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("plan", metavar="<plan>",
                            help="plan, by name or id")
        parser.add_argument("--name", metavar="<name>", help="new plan name")
        enabled = parser.add_mutually_exclusive_group()
        enabled.add_argument("--enable", dest="enabled", action="store_true",
                             default=None, help="resume taking backups")
        enabled.add_argument("--disable", dest="enabled", action="store_false",
                             default=None,
                             help="stop taking backups, refused for a tenant "
                                  "under a mandatory policy")
        parser.add_argument("--policy", metavar="<policy>", help=POLICY_HELP)
        parser.add_argument("--consistency", metavar="<level>",
                            choices=["crash", "filesystem"],
                            help=CONSISTENCY_HELP)
        parser.add_argument("--resource", metavar="<id>", action="append",
                            dest="resource_ids",
                            help="replace the protected resource list "
                                 "(repeatable)")
        parser.add_argument("--exclude-disk", metavar="<id[:locator]>",
                            action="append", dest="exclude_disks",
                            help="disk to leave out, replacing the selection "
                                 "(repeatable)")
        parser.add_argument("--property", metavar="<key=value>",
                            action="append", dest="properties",
                            help="set a label on the backups the plan writes "
                                 "next (repeatable)")
        parser.add_argument("--accept-partial-coverage", metavar="<digest>",
                            help="accept partial coverage of the new "
                                 "--resource set, by digest")
        return parser

    def take_action(self, parsed_args):
        body = {}
        for key, value in (
            ("name", parsed_args.name),
            ("enabled", parsed_args.enabled),
            ("consistency", parsed_args.consistency),
            ("resource_ids", parsed_args.resource_ids),
        ):
            if value is not None:
                body[key] = value
        if parsed_args.policy:
            body["policy_id"] = self.app_client.policy_find(parsed_args.policy)
        if parsed_args.exclude_disks:
            body["excluded_disks"] = _disk_selectors(parsed_args.exclude_disks)
        if parsed_args.properties:
            labels = _current_labels(self.app_client, parsed_args.plan)
            labels.update(base.parse_properties(parsed_args.properties))
            body["labels"] = labels
        if parsed_args.accept_partial_coverage:
            body["partial_coverage"] = {
                "accept": True,
                "digest": parsed_args.accept_partial_coverage,
            }
        if not body:
            raise SystemExit("no change requested")
        self.app_client.plan_update(parsed_args.plan, body)


def _current_labels(client, plan):
    return dict(client.plan_show(plan).get("labels") or {})


class UnsetPlan(base.FerryCommand):
    """Clear fields of a protection plan."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("plan", metavar="<plan>",
                            help="plan, by name or id")
        parser.add_argument("--resource", action="store_true",
                            dest="resource_ids",
                            help="retire every resource and disable the plan "
                                 "until it is given one")
        parser.add_argument("--exclude-disk", action="store_true",
                            dest="exclude_disks",
                            help="protect every disk again")
        parser.add_argument("--consistency", action="store_true",
                            help="use this cloud's default consistency")
        parser.add_argument("--property", metavar="<key>", action="append",
                            dest="properties",
                            help="drop a label from the backups the plan "
                                 "writes next (repeatable)")
        return parser

    def take_action(self, parsed_args):
        body = {}
        if parsed_args.resource_ids:
            body["resource_ids"] = []
        if parsed_args.exclude_disks:
            body["excluded_disks"] = []
        if parsed_args.consistency:
            body["consistency"] = ""
        if parsed_args.properties:
            labels = _current_labels(self.app_client, parsed_args.plan)
            for key in parsed_args.properties:
                labels.pop(key, None)
            body["labels"] = labels
        if not body:
            raise SystemExit("no change requested")
        self.app_client.plan_update(parsed_args.plan, body)


class DeletePlan(base.FerryCommand):
    """Delete one or more protection plans.

    The plan enters the repository's soft-delete grace. It is hidden from
    listings and an operator can undelete it until the grace elapses. A plan
    under a mandatory policy is refused.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("plan", metavar="<plan>", nargs="+",
                            help="plan, by name or id")
        return parser

    def take_action(self, parsed_args):
        for plan in parsed_args.plan:
            self.app_client.plan_delete(plan)


class UndeletePlan(base.FerryShowOne):
    """Lift a plan's soft delete (operator).

    Brings back the plan and everything still inside its grace. A plan whose
    grace has elapsed is reported as gone.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("plan", metavar="<plan>",
                            help="plan, by name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(
            self.app_client.plan_undelete(parsed_args.plan), parsed_args)


class ListPlanException(base.FerryLister):
    """List a plan's exceptions: what it does not fully protect, and why.

    Each exception's disposition is refused, at_cost or degraded. Exceptions
    stay on the plan, including degradations found after creation such as
    fast-diff becoming unavailable.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("plan", metavar="<plan>",
                            help="plan, by name or id")
        return parser

    def take_action(self, parsed_args):
        items = self.app_client.plan_exceptions(parsed_args.plan)
        return base.listing(items, EXCEPTION_COLUMNS, parsed_args)


class ListPlanMissedBackup(base.FerryLister):
    """List a plan's missed backups: scheduled times that produced none.

    A backup that cannot start inside the policy's ``start_within`` is
    recorded as missed, not queued. The reason names the cause: the window, a
    deleted or retired policy, or a policy naming storage it cannot use.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("plan", metavar="<plan>",
                            help="plan, by name or id")
        parser.add_argument("--limit", type=int,
                            help="maximum missed backups returned")
        return parser

    def take_action(self, parsed_args):
        missed = self.app_client.plan_missed_backups(parsed_args.plan,
                                                     limit=parsed_args.limit)
        return base.listing(missed, MISSED_BACKUP_COLUMNS, parsed_args)


class ShowPlanSLA(base.FerryShowOne):
    """Show a plan's protection SLA: what the policy promised against what it did."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("plan", metavar="<plan>",
                            help="plan, by name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.plan_sla(parsed_args.plan), parsed_args)
