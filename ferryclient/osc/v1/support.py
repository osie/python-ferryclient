# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""``openstack backup support bundle ...``: an archive to send for help."""

import json
import os
import re
import time

from ferryclient.osc.v1 import base

DURATION = re.compile(r"^(\d+)([smhd])$")
SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
PENDING = frozenset({"collecting", "building"})
POLL_SECONDS = 3


def _seconds(flag, raw):
    match = DURATION.match(raw.strip().lower())
    if not match:
        raise SystemExit(f"{flag}: {raw!r} is not a duration such as 72h")
    return int(match.group(1)) * SECONDS[match.group(2)]


def _add_output(parser):
    parser.add_argument("--file", metavar="<path>",
                        help="save the archive here once it is ready")
    parser.add_argument("--names-file", metavar="<path>",
                        help="write the hashed-name map here instead of "
                             "showing it")


def _deliver(client, bundle, parsed_args):
    if parsed_args.file:
        if bundle.get("state") != "ready":
            raise SystemExit(
                f"support bundle {bundle.get('id')} is {bundle.get('state')}, "
                "not ready")
        with open(parsed_args.file, "wb") as handle:
            digest = client.support_bundle_archive(bundle["id"], handle)
        if bundle.get("sha256") and digest != bundle["sha256"]:
            os.remove(parsed_args.file)
            raise SystemExit(
                f"the archive of support bundle {bundle['id']} does not match "
                "its sha256")
        bundle = dict(bundle, file=parsed_args.file)
    if parsed_args.names_file and bundle.get("names"):
        fd = os.open(parsed_args.names_file,
                     os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(bundle["names"], handle, indent=2, sort_keys=True)
            handle.write("\n")
        bundle = dict(bundle, names=parsed_args.names_file)
    return bundle


class CreateSupportBundle(base.FerryShowOne):
    """Build a support bundle to send when asking for help (operator).

    One archive holds the service's records for the window, every component's
    version, checks and errors, and a page of findings. Credentials, keys and
    backup content are not collected. --hash-names replaces names with hashes,
    and the map from hash to name is kept with --names-file, not sent.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--since", metavar="<duration>", default="72h",
                            help="how far back it reaches, e.g. 6d, at most "
                                 "45d (default: 72h)")
        parser.add_argument("--job", metavar="<job>",
                            help="only this job's records")
        parser.add_argument("--plan", metavar="<plan>",
                            help="only this plan's records, by name or id")
        parser.add_argument("--project", metavar="<project>",
                            help="only this project's records")
        parser.add_argument("--hash-names", action="store_true",
                            help="replace project, plan, group and bucket "
                                 "names with hashes")
        parser.add_argument("--dry-run", action="store_true",
                            help="list what would be collected and collect "
                                 "nothing")
        parser.add_argument("--wait", action="store_true",
                            help="wait for the bundle to be ready")
        parser.add_argument("--timeout", metavar="<duration>", default="10m",
                            help="how long --wait waits (default: 10m)")
        _add_output(parser)
        return parser

    def take_action(self, parsed_args):
        client = self.app_client
        body = {"since_seconds": _seconds("--since", parsed_args.since),
                "hash_names": parsed_args.hash_names,
                "dry_run": parsed_args.dry_run}
        if parsed_args.job:
            body["job_id"] = parsed_args.job
        if parsed_args.plan:
            body["plan_id"] = client.plan_find(parsed_args.plan)
        if parsed_args.project:
            body["project_id"] = parsed_args.project
        timeout = _seconds("--timeout", parsed_args.timeout)
        bundle = client.support_bundle_create(body) or {}
        if parsed_args.dry_run:
            return base.show(bundle, parsed_args)
        if parsed_args.wait or parsed_args.file:
            deadline = time.monotonic() + timeout
            while bundle.get("state") in PENDING:
                if time.monotonic() >= deadline:
                    raise SystemExit(
                        f"support bundle {bundle.get('id')} is still "
                        f"{bundle.get('state')}, show it later")
                time.sleep(POLL_SECONDS)
                bundle = client.support_bundle_show(bundle["id"]) or {}
            if bundle.get("state") != "ready":
                raise SystemExit(
                    f"support bundle {bundle.get('id')} failed: "
                    f"{bundle.get('error') or bundle.get('state')}")
        return base.show(_deliver(client, bundle, parsed_args), parsed_args)


class ShowSupportBundle(base.FerryShowOne):
    """Show a support bundle, and save its archive with --file (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("bundle", metavar="<bundle>",
                            help="support bundle id")
        _add_output(parser)
        return parser

    def take_action(self, parsed_args):
        client = self.app_client
        bundle = client.support_bundle_show(parsed_args.bundle) or {}
        return base.show(_deliver(client, bundle, parsed_args), parsed_args)
