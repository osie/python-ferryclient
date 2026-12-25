# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""``openstack backup job ...``: the work behind a backup or a restore."""

from ferryclient.osc.v1 import base

COLUMNS = ("id", "kind", "state", "backup_id", "mover_id", "attempts",
           "created_at", "updated_at")


class ListJob(base.FerryLister):
    """List jobs."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--status", metavar="<status>",
                            help="only jobs in this status")
        parser.add_argument("--kind", metavar="<kind>",
                            help="backup, restore, verify, gc or tiering")
        parser.add_argument("--backup", metavar="<backup>", dest="backup_id",
                            help="only jobs for this backup")
        parser.add_argument("--limit", type=int,
                            help="maximum jobs returned")
        parser.add_argument("--project", metavar="<project>",
                            dest="project_id",
                            help="filter by project (operator)")
        return parser

    def take_action(self, parsed_args):
        jobs = self.app_client.job_list(
            state=parsed_args.status,
            kind=parsed_args.kind,
            backup_id=parsed_args.backup_id,
            limit=parsed_args.limit,
            project_id=parsed_args.project_id,
        )
        return base.listing(jobs, COLUMNS, parsed_args)


class ShowJob(base.FerryShowOne):
    """Show a job, with its phase timings when it has produced any.

    The timings break the job's duration down by phase.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("job", metavar="<job>", help="job id")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.job_show(parsed_args.job), parsed_args)


class CancelJob(base.FerryCommand):
    """Cancel one or more jobs."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("job", metavar="<job>", nargs="+", help="job id")
        return parser

    def take_action(self, parsed_args):
        for job in parsed_args.job:
            self.app_client.job_cancel(job)
