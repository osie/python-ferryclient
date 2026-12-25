# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""Resources, movers, usage, retention, domain keys, projects and the version."""

import json
import os

import ferryclient
from ferryclient.osc.v1 import base

RESOURCE_COLUMNS = ("id", "kind", "name", "protectable", "reason",
                    "size_bytes")
MOVER_COLUMNS = ("id", "site_id", "version", "alive", "running_jobs",
                 "max_parallel", "capabilities", "last_seen_at")
SITE_COLUMNS = ("id", "name", "local")
KEY_COLUMNS = ("domain", "fingerprint", "unreadable")


class ListResource(base.FerryLister):
    """List what can be protected, and what cannot.

    A resource with ``protectable`` false carries an exception with the
    reason it cannot be protected.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--kind", metavar="<kind>",
                            help="volume, instance or bucket")
        parser.add_argument("--protectable", action="store_true", default=None,
                            help="only resources that can be protected")
        parser.add_argument("--limit", type=int,
                            help="maximum resources returned")
        parser.add_argument("--project", metavar="<project>",
                            dest="project_id",
                            help="filter by project (operator)")
        return parser

    def take_action(self, parsed_args):
        resources = self.app_client.resource_list(
            kind=parsed_args.kind,
            protectable=parsed_args.protectable,
            limit=parsed_args.limit,
            project_id=parsed_args.project_id,
        )
        rows = [dict(r, reason=(r.get("exception") or {}).get("reason"))
                for r in resources]
        return base.listing(rows, RESOURCE_COLUMNS, parsed_args)


class ListMover(base.FerryLister):
    """List data movers (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--limit", type=int,
                            help="maximum movers returned")
        return parser

    def take_action(self, parsed_args):
        movers = self.app_client.mover_list(limit=parsed_args.limit)
        return base.listing(movers, MOVER_COLUMNS, parsed_args)


class ListSite(base.FerryLister):
    """List the sites a policy recovers at and a repository is reachable from.

    Every option that takes a site takes its name or its id. ``local`` marks
    this cloud's own site.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--limit", type=int,
                            help="maximum sites returned")
        return parser

    def take_action(self, parsed_args):
        sites = self.app_client.site_list(limit=parsed_args.limit)
        return base.listing(sites, SITE_COLUMNS, parsed_args)


class ShowUsage(base.FerryShowOne):
    """Show what this project is storing.

    Anything the service cannot measure yet is reported as unavailable, with
    a reason, not as zero.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--project", metavar="<project>",
                            dest="project_id",
                            help="project to report on (operator)")
        base.add_view_argument(parser)
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.usage(
            project_id=parsed_args.project_id,
            view=parsed_args.view), parsed_args)


class SimulateRetention(base.FerryShowOne):
    """Show what a policy edit would keep, expire, and fail to shorten.

    With a candidate ladder it answers what that change would do, and without
    one what the next expiry pass does under the policy as it stands. The
    answer names what a lock still holds, which no ladder can shorten. An
    operator token also gets the bytes the deletion would free, and a project
    token gets the verdicts only.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--policy", metavar="<policy>", required=True,
                            help="policy to simulate, by name or id")
        parser.add_argument("--plan", metavar="<plan>",
                            help="narrow the answer to one plan under the "
                                 "policy, by name or id")
        parser.add_argument("--keep-all", metavar="<duration>",
                            help="candidate floor every backup lives for, "
                                 "e.g. 48h")
        parser.add_argument("--keep-daily", metavar="<count>", type=int,
                            help="candidate number of daily backups to keep")
        parser.add_argument("--keep-weekly", metavar="<count>", type=int,
                            help="candidate number of weekly backups to keep")
        parser.add_argument("--keep-monthly", metavar="<count>", type=int,
                            help="candidate number of monthly backups to keep")
        parser.add_argument("--keep-yearly", metavar="<count>", type=int,
                            help="candidate number of yearly backups to keep")
        parser.add_argument("--calendar", metavar="<key=value>",
                            action="append",
                            help="period grid, repeatable: week=sunday, "
                                 "month=first|last, year=january")
        return parser

    def take_action(self, parsed_args):
        body = {"policy_id": self.app_client.policy_find(parsed_args.policy)}
        if parsed_args.plan:
            body["plan_id"] = self.app_client.plan_find(parsed_args.plan)
        keep = {}
        if parsed_args.keep_all:
            keep["all"] = parsed_args.keep_all
        for tier in ("daily", "weekly", "monthly", "yearly"):
            value = getattr(parsed_args, "keep_" + tier)
            if value is not None:
                keep[tier] = value
        calendar = base.parse_properties(parsed_args.calendar, "--calendar")
        if calendar:
            keep["calendar"] = calendar
        if keep:
            body["spec"] = {"keep": keep}
        return base.show(
            self.app_client.retention_simulate(body), parsed_args)


class ShowCoverage(base.FerryShowOne):
    """Show what this cloud is not protecting (operator).

    Reports resources under no plan, paused plans and for how long, plans on
    a deprecated policy, plans whose policy names storage it cannot use,
    backups missed inside the reporting window, backups the copy tier has not
    reached, backups no lock holds, and policies below the operator's own
    floor. Each finding names the plans it is about.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--project", metavar="<project>",
                            dest="project_id",
                            help="one project instead of every project in the "
                                 "cloud")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.coverage(
            project_id=parsed_args.project_id), parsed_args)


class ListDomainKey(base.FerryLister):
    """Show which dedup domains this cloud can decrypt (operator).

    A fingerprint is a MAC of the key and reveals nothing about it. Compare
    the fingerprints on both clouds before a cross-cloud restore.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--repository", metavar="<repository>",
                            required=True, help="repository name or id")
        parser.add_argument("--domain", metavar="<domain>",
                            help="show only this dedup domain")
        return parser

    def take_action(self, parsed_args):
        keys = [
            k for k in self.app_client.key_fingerprints(parsed_args.repository)
            if not parsed_args.domain or k.get("domain") == parsed_args.domain
        ]
        return base.listing(keys, KEY_COLUMNS, parsed_args)


class ExportDomainKey(base.FerryShowOne):
    """Export a dedup domain's key for another cloud (operator).

    The envelope holds no plaintext key. Send the passphrase by a separate
    channel from the envelope. Every export is audited.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--repository", metavar="<repository>",
                            required=True, help="repository name or id")
        parser.add_argument("--domain", metavar="<domain>", required=True,
                            help="dedup domain to export")
        parser.add_argument("--passphrase-file", metavar="<path>",
                            help="file holding the passphrase, or - for stdin")
        parser.add_argument("--passphrase", metavar="<passphrase>",
                            help="passphrase inline, instead of "
                                 "--passphrase-file")
        parser.add_argument("--file", metavar="<path>",
                            help="write the envelope here instead of showing it")
        return parser

    def take_action(self, parsed_args):
        passphrase = base.read_secret(parsed_args.passphrase,
                                      parsed_args.passphrase_file)
        if not passphrase:
            raise SystemExit(
                "a passphrase is required: --passphrase-file or --passphrase")
        result = self.app_client.key_export(
            parsed_args.repository,
            {"domain": parsed_args.domain, "passphrase": passphrase})
        if parsed_args.file and isinstance(result, dict):
            fd = os.open(parsed_args.file,
                         os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(result.get("envelope"), handle, indent=2)
                handle.write("\n")
            result = dict(result, envelope=parsed_args.file)
        return base.show(result, parsed_args)


class ImportDomainKey(base.FerryShowOne):
    """Import a dedup domain's key exported from another cloud (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--repository", metavar="<repository>",
                            required=True, help="repository name or id")
        parser.add_argument("--domain", metavar="<domain>", required=True,
                            help="dedup domain the key belongs to")
        parser.add_argument("--file", metavar="<path>", required=True,
                            help="the exported envelope, as JSON")
        parser.add_argument("--passphrase-file", metavar="<path>",
                            help="file holding the passphrase, or - for stdin")
        parser.add_argument("--passphrase", metavar="<passphrase>",
                            help="passphrase inline, instead of "
                                 "--passphrase-file")
        return parser

    def take_action(self, parsed_args):
        passphrase = base.read_secret(parsed_args.passphrase,
                                      parsed_args.passphrase_file)
        if not passphrase:
            raise SystemExit(
                "a passphrase is required: --passphrase-file or --passphrase")
        with open(parsed_args.file, "r", encoding="utf-8") as handle:
            envelope = json.load(handle)
        return base.show(self.app_client.key_import(
            parsed_args.repository,
            {"domain": parsed_args.domain, "passphrase": passphrase,
             "envelope": envelope}), parsed_args)


class PurgeProject(base.FerryShowOne):
    """Delete every plan of a project with its backups (operator).

    ``purged_by`` is when the last of its objects leaves storage.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("project", metavar="<project>", help="project id")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.project_purge(parsed_args.project),
                         parsed_args)


class ShowVersion(base.FerryShowOne):
    """Show this client's version, and the cloud's if reachable."""

    def take_action(self, parsed_args):
        data = {"client": ferryclient.__version__}
        try:
            health = self.app_client.healthz()
        except Exception as exc:
            data["server_error"] = str(exc)
        else:
            if isinstance(health, dict):
                if health.get("version"):
                    data["server"] = health["version"]
                if health.get("mode"):
                    data["server_mode"] = health["mode"]
        try:
            data["capabilities"] = self.app_client.capabilities()
        except Exception as exc:
            data["capabilities_error"] = str(exc)
        return base.show(data, parsed_args)
