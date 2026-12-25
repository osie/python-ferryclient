# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""``openstack backup quota ...``: what a tenant may add (operator)."""

import re

from ferryclient.osc.v1 import base

UNITS = {"": 1, "k": 1 << 10, "m": 1 << 20, "g": 1 << 30, "t": 1 << 40,
         "p": 1 << 50}

SIZE = re.compile(r"^(\d+(?:\.\d+)?)\s*([kmgtp]?)i?b?$")


def _size(raw):
    match = SIZE.match(raw.strip().lower())
    if not match:
        raise ValueError(f"{raw!r} is not a size")
    return int(round(float(match.group(1)) * UNITS[match.group(2)]))


def _count(raw):
    if not raw.strip().isdigit():
        raise ValueError(f"{raw!r} is not a whole number")
    return int(raw)


def _limit(flag, raw, parse):
    if raw is None:
        return None
    if raw.strip().lower() in ("-1", "unlimited"):
        return -1
    try:
        return parse(raw)
    except ValueError as exc:
        raise SystemExit(f"{flag}: {exc}")


def _add_scope(parser, required):
    scope = parser.add_mutually_exclusive_group(required=required)
    scope.add_argument("--project", metavar="<project>",
                       help="a project's row, by id")
    scope.add_argument("--domain", metavar="<domain>",
                       help="a domain's row for its projects, by id")
    scope.add_argument("--defaults", action="store_true",
                       help="the cloud's defaults row")


def _scope(parsed_args):
    return {"project": parsed_args.project, "domain": parsed_args.domain,
            "defaults": parsed_args.defaults}


class ShowQuota(base.FerryShowOne):
    """Show a project's resolved quota and usage, or one scope's row.

    Without a scope it shows the caller's own project.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        _add_scope(parser, required=False)
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.quota_show(**_scope(parsed_args)),
                         parsed_args)


class SetQuota(base.FerryShowOne):
    """Replace a scope's limits (operator).

    A dimension not given inherits from the next scope out, and -1 or
    unlimited lifts it. Sizes take K, M, G, T or P, e.g. 5Ti or 200G.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        _add_scope(parser, required=True)
        parser.add_argument("--source-bytes", metavar="<size>",
                            help="limit on the provisioned size protected")
        parser.add_argument("--resources", metavar="<count>",
                            help="limit on protected resources")
        parser.add_argument("--stored-bytes", metavar="<size>",
                            help="limit on the deduplicated footprint stored")
        return parser

    def take_action(self, parsed_args):
        body = {}
        for key, flag, parse in (("source_bytes", "--source-bytes", _size),
                                 ("resources", "--resources", _count),
                                 ("stored_bytes", "--stored-bytes", _size)):
            value = _limit(flag, getattr(parsed_args, key), parse)
            if value is not None:
                body[key] = value
        if not body:
            raise SystemExit(
                "name at least one of --source-bytes, --resources or "
                "--stored-bytes")
        return base.show(
            self.app_client.quota_set(body, **_scope(parsed_args)),
            parsed_args)


class UnsetQuota(base.FerryCommand):
    """Remove a scope's row so it inherits from the next scope out (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        _add_scope(parser, required=True)
        return parser

    def take_action(self, parsed_args):
        self.app_client.quota_unset(**_scope(parsed_args))
