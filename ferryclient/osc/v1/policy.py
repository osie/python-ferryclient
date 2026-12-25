# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
from ferryclient.osc.v1 import base

COLUMNS = ("id", "name", "state", "mandatory", "summary")

CALENDAR_TIERS = ("daily", "weekly", "monthly", "yearly")
STATES = ("active", "deprecated", "retired")


def _count_or_duration(value):
    text = str(value).strip()
    return int(text) if text.isdigit() else text


def _ladder_pairs(flag, values):
    return {key: _count_or_duration(value)
            for key, value in base.parse_properties(values, flag).items()}


def _schedule(args):
    out = {}
    for key, value in (
        ("every", args.every),
        ("cron", args.cron),
        ("at", args.at),
        ("window_start", args.window_start),
        ("window_end", args.window_end),
        ("jitter", args.jitter),
        ("start_within", args.start_within),
    ):
        if value:
            out[key] = value
    return out


def _keep(args):
    out = {}
    if args.keep_all:
        out["all"] = args.keep_all
    for tier in CALENDAR_TIERS:
        value = getattr(args, "keep_" + tier)
        if value is not None:
            out[tier] = value
    calendar = base.parse_properties(args.calendar, "--calendar")
    if calendar:
        out["calendar"] = calendar
    return out


def _tiers(args, find_repository):
    out = {}
    if args.backup_repository:
        out["backup"] = {
            "repository_id": find_repository(args.backup_repository)}
    instant = {}
    if args.instant_repository:
        instant["repository_id"] = find_repository(args.instant_repository)
    if args.instant_within:
        instant["within"] = args.instant_within
    if instant:
        out["instant"] = instant
    copy = {}
    if args.copy_repository:
        copy["repository_id"] = find_repository(args.copy_repository)
    copy_keep = _ladder_pairs("--copy-keep", args.copy_keep)
    if copy_keep:
        copy["keep"] = copy_keep
    if copy:
        out["copy"] = copy
    return out


def _recovery(args, find_site):
    out = {}
    if args.recovery_site:
        out["site_id"] = find_site(args.recovery_site)
    for key, value in (
        ("tier", args.recovery_tier),
        ("transport", args.transport),
        ("rpo_target", args.rpo_target),
        ("rto_target", args.rto_target),
    ):
        if value:
            out[key] = value
    if args.test_every:
        out["test"] = {"every": args.test_every}
    return out


def _spec(args, client):
    spec = {}
    for key, block in (
        ("schedule", _schedule(args)),
        ("keep", _keep(args)),
        ("tiers", _tiers(args, client.repository_find)),
        ("recovery", _recovery(args, client.site_find)),
    ):
        if block:
            spec[key] = block
    if args.verify_every:
        spec["verify"] = {"every": args.verify_every}
    return spec


def _add_spec_options(parser, required):
    note = "" if required else " (set replaces the whole block)"

    schedule = parser.add_argument_group("schedule" + note)
    cadence = schedule.add_mutually_exclusive_group(required=required)
    cadence.add_argument("--every", metavar="<duration>",
                         help="cadence, 15m to 168h, a divisor of 24h when "
                              "under a day")
    cadence.add_argument("--cron", metavar="<expr>",
                         help="cron expression instead of --every, e.g. "
                              "'0 2 * * 1-5'")
    schedule.add_argument("--at", metavar="<HH:MM>",
                          help="phase for a cadence of a day or longer, "
                               "site-local")
    schedule.add_argument("--window-start", metavar="<HH:MM>",
                          help="earliest time a tick may run")
    schedule.add_argument("--window-end", metavar="<HH:MM>",
                          help="latest time a tick may run")
    schedule.add_argument("--jitter", metavar="<duration>",
                          help="random spread of start times across plans, "
                               "e.g. 30m")
    schedule.add_argument("--start-within", metavar="<duration>",
                          help="a tick not started within this is missed, not "
                               "queued, e.g. 2h")

    keep = parser.add_argument_group("retention ladder" + note)
    keep.add_argument("--keep-all", metavar="<duration>",
                      help="keep every backup for this long")
    for tier in CALENDAR_TIERS:
        keep.add_argument("--keep-" + tier, metavar="<count>", type=int,
                          help=f"{tier} backups to keep, the first in each "
                               f"calendar period")
    keep.add_argument("--calendar", metavar="<key=value>", action="append",
                      help="period grid, repeatable: week=sunday, "
                           "month=first|last, year=january")

    tiers = parser.add_argument_group("tiers (where the bytes land)" + note)
    tiers.add_argument("--backup-repository", metavar="<repository>",
                       required=required,
                       help="chunk repository every backup is written to, by "
                            "name or id")
    tiers.add_argument("--instant-repository", metavar="<repository>",
                       help="rbd tier that keeps recent backups restorable by "
                            "clone")
    tiers.add_argument("--instant-within", metavar="<duration>",
                       help="how long a backup stays on the instant tier, "
                            "e.g. 168h")
    tiers.add_argument("--copy-repository", metavar="<repository>",
                       help="second chunk repository every committed backup is "
                            "copied to")
    tiers.add_argument("--copy-keep", metavar="<tier=value>", action="append",
                       help="ladder for the copy, repeatable: all=<duration>, "
                            "daily=7, monthly=12")

    recovery = parser.add_argument_group("recovery" + note)
    recovery.add_argument("--recovery-site", metavar="<site>",
                          help="recovery site, by name or id (openstack "
                               "backup site list)")
    recovery.add_argument("--recovery-tier", metavar="<tier>",
                          choices=["cold", "warm", "hot"],
                          help="cold (copy readable), warm (standby) or hot "
                               "(mirror)")
    recovery.add_argument("--transport", metavar="<transport>",
                          choices=["rbd-mirror", "repository"],
                          help="rbd-mirror (hot) or repository (cold, warm), "
                               "default by tier")
    recovery.add_argument("--rpo-target", metavar="<duration>",
                          help="recovery point objective, at least the "
                               "cadence for cold or warm")
    recovery.add_argument("--rto-target", metavar="<duration>",
                          help="recovery time objective, e.g. 30m")
    recovery.add_argument("--test-every", metavar="<duration>",
                          help="cadence of test failovers, e.g. 720h")

    parser.add_argument("--verify-every", metavar="<duration>",
                        help="how often to verify each plan's newest backup, "
                             "e.g. 720h")
    return parser


class ListPolicy(base.FerryLister):
    """List protection policies.

    A tenant sees the policies offered to the project, each with its summary.
    An operator sees all of them. ``openstack backup policy show`` prints the
    spec.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--status", metavar="<status>",
                            choices=list(STATES),
                            help="active, deprecated or retired")
        parser.add_argument("--blocked", action="store_true", default=None,
                            help="only policies with blockers, naming "
                                 "something they cannot use")
        parser.add_argument("--limit", type=int,
                            help="maximum policies returned")
        base.add_view_argument(parser)
        return parser

    def take_action(self, parsed_args):
        policies = self.app_client.policy_list(
            state=parsed_args.status,
            blocked="true" if parsed_args.blocked else None,
            limit=parsed_args.limit,
            view=parsed_args.view,
        )
        return base.listing(policies, COLUMNS, parsed_args)


class ShowPolicy(base.FerryShowOne):
    """Show a protection policy, its summary and its blockers."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("policy", metavar="<policy>",
                            help="policy name or id")
        base.add_view_argument(parser)
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.policy_show(
            parsed_args.policy, view=parsed_args.view), parsed_args)


class CreatePolicy(base.FerryShowOne):
    """Write a protection policy (operator).

    A policy states the schedule, the retention ladder, the storage tiers and
    the recovery objectives that plans name. A ladder shorter than the backup
    repository's lock floor is refused, not clamped.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("name", metavar="<name>", help="policy name")
        parser.add_argument("--description", metavar="<text>",
                            help="what this service level is for")
        parser.add_argument("--visibility", metavar="<visibility>",
                            choices=["public", "assigned"],
                            help="public (any project may name it) or "
                                 "assigned")
        parser.add_argument("--mandatory", action="store_true",
                            help="a tenant may not pause, delete or downgrade "
                                 "a plan under this policy")
        _add_spec_options(parser, required=True)
        return parser

    def take_action(self, parsed_args):
        body = {"name": parsed_args.name,
                "spec": _spec(parsed_args, self.app_client)}
        if parsed_args.description:
            body["description"] = parsed_args.description
        if parsed_args.visibility:
            body["visibility"] = parsed_args.visibility
        if parsed_args.mandatory:
            body["mandatory"] = True
        return base.show(self.app_client.policy_create(body), parsed_args)


class SetPolicy(base.FerryCommand):
    """Edit a protection policy (operator).

    An edit applies forward: every backup already written keeps its expiry and
    its lock. ``--apply`` re-derives the expiry of every unlocked backup under
    the policy, and shortening one is a separately granted action. Run
    ``openstack backup retention simulate`` first to see what it frees.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("policy", metavar="<policy>",
                            help="policy name or id")
        parser.add_argument("--name", metavar="<name>",
                            help="new policy name")
        parser.add_argument("--description", metavar="<text>",
                            help="new description")
        parser.add_argument("--visibility", metavar="<visibility>",
                            choices=["public", "assigned"],
                            help="public (any project may name it) or "
                                 "assigned")
        mandatory = parser.add_mutually_exclusive_group()
        mandatory.add_argument("--mandatory", dest="mandatory",
                               action="store_true", default=None,
                               help="make the policy mandatory")
        mandatory.add_argument("--no-mandatory", dest="mandatory",
                               action="store_false", default=None,
                               help="make the policy not mandatory")
        parser.add_argument("--apply", action="store_true",
                            help="re-derive the expiry of every unlocked backup "
                                 "under this policy")
        _add_spec_options(parser, required=False)
        return parser

    def take_action(self, parsed_args):
        body = {}
        for key, value in (
            ("name", parsed_args.name),
            ("description", parsed_args.description),
            ("visibility", parsed_args.visibility),
            ("mandatory", parsed_args.mandatory),
        ):
            if value is not None:
                body[key] = value
        spec = _spec(parsed_args, self.app_client)
        if spec:
            body["spec"] = spec
        if not body:
            raise SystemExit("no change requested")
        self.app_client.policy_update(
            parsed_args.policy, body, apply_to_existing=parsed_args.apply)


class UnsetPolicy(base.FerryCommand):
    """Remove optional blocks from a protection policy (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("policy", metavar="<policy>",
                            help="policy name or id")
        parser.add_argument("--instant-repository", action="store_true",
                            help="stop keeping backups on an rbd tier")
        parser.add_argument("--copy-repository", action="store_true",
                            help="stop copying backups to a second repository")
        parser.add_argument("--recovery", action="store_true",
                            help="drop the recovery site and objectives")
        parser.add_argument("--verify", action="store_true",
                            help="leave verification to the service's cadence")
        return parser

    def take_action(self, parsed_args):
        spec = {}
        for flag, key in (("instant_repository", "clear_instant_tier"),
                          ("copy_repository", "clear_copy_tier"),
                          ("recovery", "clear_recovery"),
                          ("verify", "clear_verify")):
            if getattr(parsed_args, flag):
                spec[key] = True
        if not spec:
            raise SystemExit("no change requested")
        self.app_client.policy_update(parsed_args.policy, {"spec": spec})


def _assignment(parsed_args):
    body = {}
    if parsed_args.projects:
        body["projects"] = parsed_args.projects
    if parsed_args.domains:
        body["domains"] = parsed_args.domains
    if not body:
        raise SystemExit("name at least one --project or --domain")
    return body


def _assignment_parser(parser):
    parser.add_argument("policy", metavar="<policy>",
                        help="policy name or id")
    parser.add_argument("--project", metavar="<project>",
                        action="append", dest="projects",
                        help="project id (repeatable)")
    parser.add_argument("--domain", metavar="<domain>",
                        action="append", dest="domains",
                        help="domain id, covering all its projects "
                             "(repeatable)")
    return parser


class AssignPolicy(base.FerryShowOne):
    """Offer a policy to domains and projects (operator)."""

    def get_parser(self, prog_name):
        return _assignment_parser(super().get_parser(prog_name))

    def take_action(self, parsed_args):
        return base.show(self.app_client.policy_assign(
            parsed_args.policy, _assignment(parsed_args)), parsed_args)


class UnassignPolicy(base.FerryShowOne):
    """Withdraw a policy from domains and projects (operator).

    Plans already under the policy keep running.
    """

    def get_parser(self, prog_name):
        return _assignment_parser(super().get_parser(prog_name))

    def take_action(self, parsed_args):
        return base.show(self.app_client.policy_unassign(
            parsed_args.policy, _assignment(parsed_args)), parsed_args)


class DeprecatePolicy(base.FerryShowOne):
    """Deprecate a policy: no new plan may name it, existing plans run on."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("policy", metavar="<policy>",
                            help="policy name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(
            self.app_client.policy_deprecate(parsed_args.policy), parsed_args)


class RetirePolicy(base.FerryShowOne):
    """Retire a policy, moving every plan under it to a successor.

    Retiring needs either no plans at all or a successor that is not weaker:
    a shorter ``keep all``, an unlocked repository where the old one was
    locked, or a lower recovery tier is refused by name. Backups keep their
    dates through the move.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("policy", metavar="<policy>",
                            help="policy name or id")
        parser.add_argument("--successor", metavar="<policy>",
                            help="policy every plan is moved to, by name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.policy_retire(
            parsed_args.policy, successor=parsed_args.successor), parsed_args)


class DeletePolicy(base.FerryCommand):
    """Delete a policy no plan has ever named (operator).

    Deleting is for a draft, not for a policy in service: one with a live plan
    under it, or with a plan still inside its delete grace, is refused and
    named. Retire it onto a successor instead.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("policy", metavar="<policy>", nargs="+",
                            help="policy name or id")
        return parser

    def take_action(self, parsed_args):
        for policy in parsed_args.policy:
            self.app_client.policy_delete(policy)
