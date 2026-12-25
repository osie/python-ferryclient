# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
from ferryclient.osc.v1 import base

COLUMNS = ("id", "name", "immutable", "summary")


def _add_terms(parser, create):
    parser.add_argument("--description", metavar="<text>",
                        help="sentence a tenant reads beside the name")
    public = parser.add_mutually_exclusive_group()
    public.add_argument("--public", action="store_const", const=True,
                        dest="public", help="offer it to every project")
    if not create:
        public.add_argument("--private", action="store_const", const=False,
                            dest="public",
                            help="offer it only where a policy writes there")
    manual = parser.add_mutually_exclusive_group()
    if not create:
        manual.add_argument("--manual", action="store_const", const=True,
                            dest="manual", help="allow manual backups into it")
    manual.add_argument("--no-manual", action="store_const", const=False,
                        dest="manual", help="allow no manual backups into it")
    parser.add_argument("--max-keep", metavar="<duration>",
                        help="longest a manual backup may be kept, e.g. 2160h")
    until = parser.add_mutually_exclusive_group()
    until.add_argument("--until-deleted", action="store_const", const=True,
                       dest="until_deleted",
                       help="allow manual backups kept until deleted")
    if not create:
        until.add_argument("--no-until-deleted", action="store_const",
                           const=False, dest="until_deleted",
                           help="allow no manual backup kept until deleted")
    parser.add_argument("--max-per-day", metavar="<count>", type=int,
                        help="manual backups a project may take per day")


def _terms_body(parsed_args, create):
    body = {}
    if parsed_args.description is not None:
        body["description"] = parsed_args.description
    if parsed_args.public is not None:
        body["public"] = parsed_args.public
    manual = {}
    for key, value in (("allowed", parsed_args.manual),
                       ("max_keep", parsed_args.max_keep),
                       ("until_deleted", parsed_args.until_deleted),
                       ("max_per_day", parsed_args.max_per_day)):
        if value is not None:
            manual[key] = value
    if manual or create:
        body["manual"] = manual
    return body


class ListVault(base.FerryLister):
    """List the vaults a manual backup may be kept in.

    A tenant sees the vaults offered to the project. An operator sees every
    vault, with the repository behind it.
    """

    def take_action(self, parsed_args):
        return base.listing(self.app_client.vault_list(), COLUMNS,
                            parsed_args)


class ShowVault(base.FerryShowOne):
    """Show a vault and the terms of a manual backup kept there."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("vault", metavar="<vault>",
                            help="vault name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.vault_show(parsed_args.vault),
                         parsed_args)


class CreateVault(base.FerryShowOne):
    """Create a vault: a repository shown to tenants for manual backups (operator).

    Manual backups are allowed unless --no-manual is given.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("name", metavar="<name>",
                            help="name a tenant sees, e.g. Immutable")
        parser.add_argument("--repository", metavar="<repository>",
                            required=True,
                            help="chunk repository behind it, by name or id")
        _add_terms(parser, create=True)
        return parser

    def take_action(self, parsed_args):
        body = {"name": parsed_args.name,
                "repository_id": self.app_client.repository_find(
                    parsed_args.repository)}
        body.update(_terms_body(parsed_args, create=True))
        return base.show(self.app_client.vault_create(body), parsed_args)


class SetVault(base.FerryShowOne):
    """Change a vault's name, description or manual backup terms (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("vault", metavar="<vault>",
                            help="vault name or id")
        parser.add_argument("--name", metavar="<name>", help="new name")
        _add_terms(parser, create=False)
        return parser

    def take_action(self, parsed_args):
        body = _terms_body(parsed_args, create=False)
        if parsed_args.name:
            body["name"] = parsed_args.name
        if not body:
            raise SystemExit("no change requested")
        return base.show(
            self.app_client.vault_update(parsed_args.vault, body), parsed_args)


class UnsetVault(base.FerryShowOne):
    """Clear fields of a vault (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("vault", metavar="<vault>",
                            help="vault name or id")
        parser.add_argument("--description", action="store_true",
                            help="remove the description")
        parser.add_argument("--max-per-day", action="store_true",
                            help="remove the daily cap on manual backups")
        return parser

    def take_action(self, parsed_args):
        body = {}
        if parsed_args.description:
            body["description"] = ""
        if parsed_args.max_per_day:
            body["manual"] = {"max_per_day": 0}
        if not body:
            raise SystemExit("no change requested")
        return base.show(
            self.app_client.vault_update(parsed_args.vault, body), parsed_args)


class DeleteVault(base.FerryCommand):
    """Delete one or more vaults (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("vault", metavar="<vault>", nargs="+",
                            help="vault name or id")
        return parser

    def take_action(self, parsed_args):
        for vault in parsed_args.vault:
            self.app_client.vault_delete(vault)
