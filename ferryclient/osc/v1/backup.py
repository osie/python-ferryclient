# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""``openstack backup ...``: the backups themselves."""

from ferryclient.osc.v1 import base

COLUMNS = ("id", "plan_id", "resource_kind", "resource_id", "state",
           "copies", "roles", "created_at")


class ListBackup(base.FerryLister):
    """List backups."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--plan", metavar="<plan>", dest="plan_id",
                            help="only backups from this plan")
        parser.add_argument("--resource", metavar="<id>", dest="resource_id",
                            help="only backups for this resource")
        parser.add_argument("--status", metavar="<status>",
                            help="only backups in this status")
        parser.add_argument("--limit", type=int,
                            help="maximum backups returned")
        parser.add_argument("--project", metavar="<project>",
                            dest="project_id",
                            help="filter by project (operator)")
        base.add_view_argument(parser)
        return parser

    def take_action(self, parsed_args):
        plan_id = parsed_args.plan_id
        if plan_id:
            plan_id = self.app_client.plan_find(plan_id)
        backups = self.app_client.backup_list(
            plan_id=plan_id,
            resource_id=parsed_args.resource_id,
            state=parsed_args.status,
            limit=parsed_args.limit,
            project_id=parsed_args.project_id,
            view=parsed_args.view,
        )
        return base.listing(backups, COLUMNS, parsed_args)


class ShowBackup(base.FerryShowOne):
    """Show a backup."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("backup", metavar="<backup>", help="backup id")
        base.add_view_argument(parser)
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.backup_show(
            parsed_args.backup, view=parsed_args.view), parsed_args)


class CreateBackup(base.FerryShowOne):
    """Take a manual backup now, of a plan or of one resource into a vault.

    Returns once the job is queued, and ``openstack backup job show`` or
    --wait follows it. With --plan it runs under the plan's policy into the
    plan's vault, and without it one --resource of --resource-kind goes into
    --vault, or into its plan when that plan uses the same vault. A backup into
    a vault needs --keep-until within the vault's terms, or --until-deleted
    where the vault offers it, and a locked repository erases nothing before
    that date.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--plan", metavar="<plan>", dest="plan_id",
                            help="plan to run")
        parser.add_argument("--resource", metavar="<id>", action="append",
                            dest="resource_ids",
                            help="the resource to back up, or with --plan a "
                                 "subset (repeatable)")
        parser.add_argument("--resource-kind", metavar="<kind>",
                            choices=["instance", "volume"],
                            help="without --plan: instance or volume")
        target = parser.add_mutually_exclusive_group()
        target.add_argument("--vault", metavar="<vault>",
                            help="without --plan: the vault to keep it in")
        target.add_argument("--policy", metavar="<policy>",
                            help="policy whose vault keeps it, instead of "
                                 "--vault (without --plan)")
        parser.add_argument("--consistency", metavar="<level>",
                            choices=["filesystem", "crash"],
                            help="without --plan: filesystem (freeze the "
                                 "guest) or crash")
        until = parser.add_mutually_exclusive_group()
        until.add_argument("--keep-until", metavar="<timestamp>",
                           help="keep until this RFC 3339 timestamp, e.g. "
                                "2027-01-31T23:59:59Z")
        until.add_argument("--until-deleted", action="store_true",
                           help="keep it until somebody deletes it, where the "
                                "vault offers that")
        parser.add_argument("--force-full", action="store_true",
                            help="read the whole image instead of a diff")
        parser.add_argument("--wait", action="store_true",
                            help="wait for the backup job(s) to finish")
        return parser

    def take_action(self, parsed_args):
        if parsed_args.plan_id:
            if (parsed_args.resource_kind or parsed_args.vault or
                    parsed_args.policy or parsed_args.consistency):
                raise SystemExit(
                    "--resource-kind, --vault, --policy and --consistency "
                    "are for one resource into a vault")
            body = {"plan_id": self.app_client.plan_find(parsed_args.plan_id)}
            if parsed_args.resource_ids:
                body["resource_ids"] = parsed_args.resource_ids
        else:
            ids = parsed_args.resource_ids or []
            if (len(ids) != 1 or not parsed_args.resource_kind or
                    not (parsed_args.vault or parsed_args.policy)):
                raise SystemExit(
                    "--plan, or one --resource with --resource-kind and "
                    "--vault or --policy, is required")
            body = {"resource_id": ids[0],
                    "resource_kind": parsed_args.resource_kind}
            if parsed_args.vault:
                body["vault_id"] = self.app_client.vault_find(parsed_args.vault)
            else:
                body["policy_id"] = self.app_client.policy_find(parsed_args.policy)
            if parsed_args.consistency:
                body["consistency"] = parsed_args.consistency
        if parsed_args.keep_until:
            body["keep_until"] = parsed_args.keep_until
        if parsed_args.until_deleted:
            body["until_deleted"] = True
        if parsed_args.force_full:
            body["force_full"] = True
        result = self.app_client.backup_create(body)
        if parsed_args.wait:
            runs = result.get("runs") or []
            job_ids = [r.get("job_id") for r in runs if r.get("job_id")]
            if not job_ids and result.get("job_id"):
                job_ids = [result["job_id"]]
            for job_id in job_ids:
                base.wait_for_job(self.app_client, job_id)
        return base.show(result, parsed_args)


class VerifyBackup(base.FerryShowOne):
    """Re-read a backup now and record what was found.

    Every chunk the backup references is fetched again and re-hashed, which
    also clears a broken mark the background pass does not revisit. Nothing
    changes until the job has read the data. Returns once the job is queued,
    and ``openstack backup job show`` follows it.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("backup", metavar="<backup>", help="backup id")
        return parser

    def take_action(self, parsed_args):
        return base.show(
            self.app_client.backup_verify(parsed_args.backup), parsed_args)


class DeleteBackup(base.FerryCommand):
    """Delete one or more backups.

    The backup enters the repository's soft-delete grace, where an operator
    can still undelete it. A locked backup leaves the project's backups and
    usage at once, and the storage erases it no earlier than its lock date. A
    backup under a legal hold is refused, as is one under a mandatory policy
    when the caller is a tenant.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("backup", metavar="<backup>", nargs="+",
                            help="backup id")
        return parser

    def take_action(self, parsed_args):
        for backup in parsed_args.backup:
            self.app_client.backup_delete(backup)


class UndeleteBackup(base.FerryShowOne):
    """Lift a backup's soft delete inside its grace (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("backup", metavar="<backup>", help="backup id")
        return parser

    def take_action(self, parsed_args):
        return base.show(
            self.app_client.backup_undelete(parsed_args.backup), parsed_args)


class ShowBackupMetrics(base.FerryShowOne):
    """Show what a backup cost: bytes read, bytes stored and time spent.

    An operator token also gets the repository-wide figures, each labelled
    with the scope it was computed in. A project token gets the project's
    figures only.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("backup", metavar="<backup>", help="backup id")
        base.add_view_argument(parser)
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.backup_metrics(
            parsed_args.backup, view=parsed_args.view), parsed_args)


class ShowBackupRecord(base.FerryShowOne):
    """Show a backup's recorded resource metadata.

    A restore rebuilds from this record: flavor, networks and volume
    layout. It is read from the repository named by ``--repository``, which
    works for a backup unknown to this cloud.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("backup", metavar="<backup>", help="backup id")
        parser.add_argument("--repository", metavar="<repository>",
                            required=True,
                            help="repository holding the backup, by name or id")
        parser.add_argument("--domain", metavar="<domain>",
                            help="dedup domain, when it is not the default")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.backup_record(
            parsed_args.backup, parsed_args.repository, parsed_args.domain), parsed_args)
