import yaml

from ferryclient.osc.v1 import base

BINDING_COLUMNS = ("id", "origin_cloud", "source_resource_id",
                   "target_project_id", "tier", "backups_imported",
                   "last_imported_at", "last_error")
PROFILE_COLUMNS = ("id", "name", "origin_cloud", "flavor_map", "network_map",
                   "volume_type_map")
DRY_RUN_ONLY = ("--backup", "--mapping-profile", "--mapping-profile-file",
                "--confirm-unresolved")
PROFILE_MAPS = (
    ("flavor_map", "--flavor-map"),
    ("network_map", "--network-map"),
    ("subnet_map", "--subnet-map"),
    ("volume_type_map", "--volume-type-map"),
    ("az_map", "--az-map"),
    ("security_group_map", "--security-group-map"),
    ("keypair_map", "--keypair-map"),
)


def with_tier(binding):
    return dict(binding,
                tier="warm" if binding.get("standby_pool") else "cold")


def _add_binding_options(parser):
    parser.add_argument("--repository", metavar="<repository>",
                        required=True,
                        help="repository the backups are read from, by "
                             "name or id")
    parser.add_argument("--origin-cloud", metavar="<cloud>",
                        required=True,
                        help="cloud that wrote the backups, as its backup "
                             "records name it")
    parser.add_argument("--source-project", metavar="<project>",
                        help="project the resource belonged to there, "
                             "for the record")
    parser.add_argument("--resource", metavar="<resource>", required=True,
                        help="id of the backed-up resource in the origin "
                             "cloud")
    parser.add_argument("--target-project", metavar="<project>",
                        required=True,
                        help="project here the backups are imported into")
    parser.add_argument("--target-domain", metavar="<domain>",
                        help="domain of the target project, if the service "
                             "cannot look it up")
    parser.add_argument("--standby-site", metavar="<site>",
                        help="site the standby lives at, by name or id, "
                             "default this cloud's")
    parser.add_argument("--standby-pool", metavar="<pool>",
                        help="pool a standby is kept current in, which "
                             "makes the binding warm")
    parser.add_argument("--standby-prefix", metavar="<prefix>",
                        help="prefix for the standby's image names")
    return parser


def _binding_body(parsed_args, client):
    if parsed_args.standby_prefix and not parsed_args.standby_pool:
        raise SystemExit("--standby-prefix needs --standby-pool")
    body = {
        "repository_id": client.repository_find(parsed_args.repository),
        "origin_cloud": parsed_args.origin_cloud,
        "source_resource_id": parsed_args.resource,
        "target_project_id": parsed_args.target_project,
    }
    site = None
    if parsed_args.standby_site:
        site = client.site_find(parsed_args.standby_site)
    for key, value in (
        ("source_project", parsed_args.source_project),
        ("target_domain_id", parsed_args.target_domain),
        ("standby_site_id", site),
        ("standby_pool", parsed_args.standby_pool),
        ("standby_prefix", parsed_args.standby_prefix),
    ):
        if value:
            body[key] = value
    return body


class ListRecoveryBinding(base.FerryLister):
    """List recovery bindings (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--repository", metavar="<repository>",
                            help="only bindings reading this repository, by "
                                 "name or id")
        parser.add_argument("--origin-cloud", metavar="<cloud>",
                            help="only bindings for backups this cloud wrote")
        parser.add_argument("--target-project", metavar="<project>",
                            help="only bindings importing into this project")
        return parser

    def take_action(self, parsed_args):
        repository = None
        if parsed_args.repository:
            repository = self.app_client.repository_find(
                parsed_args.repository)
        bindings = self.app_client.binding_list(
            repository_id=repository,
            origin_cloud=parsed_args.origin_cloud,
            target_project_id=parsed_args.target_project)
        return base.listing([with_tier(b) for b in bindings], BINDING_COLUMNS,
                            parsed_args)


class ShowRecoveryBinding(base.FerryShowOne):
    """Show a recovery binding (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("binding", metavar="<binding>", help="binding id")
        return parser

    def take_action(self, parsed_args):
        binding = self.app_client.binding_show(parsed_args.binding)
        return base.show(with_tier(binding), parsed_args)


class CreateRecoveryBinding(base.FerryShowOne):
    """Claim a resource another cloud backed up for a project here (operator).

    Every catalogue pass imports the resource's backups into the target
    project, and they restore like any other backup. With ``--standby-pool``
    the binding is warm: a standby is kept current by replaying each new
    backup into it. ``--dry-run`` creates nothing and resolves an imported
    backup against this cloud, naming what cannot be mapped.
    """

    def get_parser(self, prog_name):
        parser = _add_binding_options(super().get_parser(prog_name))
        parser.add_argument("--dry-run", action="store_true",
                            help="resolve what a recovery would build and "
                                 "create nothing")
        parser.add_argument("--backup", metavar="<backup>",
                            help="with --dry-run: imported backup to resolve, "
                                 "default the newest")
        profile = parser.add_mutually_exclusive_group()
        profile.add_argument("--mapping-profile", metavar="<profile>",
                             help="with --dry-run: stored mapping profile, by "
                                  "name")
        profile.add_argument("--mapping-profile-file", metavar="<file>",
                             help="with --dry-run: inline mapping profile as "
                                  "YAML or JSON")
        parser.add_argument("--confirm-unresolved", metavar="<element>",
                            action="append", dest="confirm_unresolved",
                            help="with --dry-run: unresolved element to "
                                 "accept (repeatable)")
        return parser

    def take_action(self, parsed_args):
        given = [flag for flag, value in zip(DRY_RUN_ONLY, (
            parsed_args.backup, parsed_args.mapping_profile,
            parsed_args.mapping_profile_file, parsed_args.confirm_unresolved))
            if value]
        if given and not parsed_args.dry_run:
            raise SystemExit(f"{', '.join(given)} need --dry-run")
        body = _binding_body(parsed_args, self.app_client)
        if not parsed_args.dry_run:
            return base.show(with_tier(self.app_client.binding_create(body)),
                             parsed_args)
        if parsed_args.backup:
            body["backup_id"] = parsed_args.backup
        if parsed_args.mapping_profile:
            body["mapping_profile"] = parsed_args.mapping_profile
        if parsed_args.mapping_profile_file:
            with open(parsed_args.mapping_profile_file, "r",
                      encoding="utf-8") as fh:
                body["inline_mapping_profile"] = yaml.safe_load(fh) or {}
        if parsed_args.confirm_unresolved:
            body["confirm_unresolved"] = parsed_args.confirm_unresolved
        return base.show(
            self.app_client.binding_create(body, dry_run=True), parsed_args)


class DeleteRecoveryBinding(base.FerryCommand):
    """End one or more recovery bindings (operator).

    No further backups are imported and the standby's replays stop. Backups
    already imported and any standby the binding registered stay.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("binding", metavar="<binding>", nargs="+",
                            help="binding id")
        return parser

    def take_action(self, parsed_args):
        for binding in parsed_args.binding:
            self.app_client.binding_delete(binding)


class ListMappingProfile(base.FerryLister):
    """List mapping profiles (operator)."""

    def take_action(self, parsed_args):
        profiles = self.app_client.mapping_profile_list()
        return base.listing(profiles, PROFILE_COLUMNS, parsed_args)


class ShowMappingProfile(base.FerryShowOne):
    """Show a mapping profile (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("profile", metavar="<profile>",
                            help="profile name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(
            self.app_client.mapping_profile_show(parsed_args.profile),
            parsed_args)


class CreateMappingProfile(base.FerryShowOne):
    """Create a mapping profile (operator).

    A named, reusable translation from another cloud's flavors, networks,
    volume types, availability zones, security groups and key pairs to this
    cloud's. With no ``--origin-cloud`` it applies to backups from any cloud.
    A restore or a binding dry run asks for it by name.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("name", metavar="<name>", help="profile name")
        parser.add_argument("--origin-cloud", metavar="<cloud>",
                            help="cloud whose backups this translates, as its "
                                 "backup records name it")
        for _key, flag in PROFILE_MAPS:
            parser.add_argument(flag, metavar="<from=to>", action="append",
                                help="source to target (repeatable)")
        parser.add_argument("--floating-pool", metavar="<pool>",
                            help="pool floating IPs are allocated from here")
        parser.add_argument("--flavor-fallback-by-spec", action="store_true",
                            help="pick the nearest flavor by spec when no "
                                 "name matches")
        parser.add_argument("--recreate-security-groups", action="store_true",
                            help="recreate a source security group here when "
                                 "none maps to it")
        parser.add_argument("--import-keypair", action="store_true",
                            help="import the source's key pair here when none "
                                 "maps to it")
        return parser

    def take_action(self, parsed_args):
        body = {"name": parsed_args.name}
        if parsed_args.origin_cloud:
            body["origin_cloud"] = parsed_args.origin_cloud
        for key, flag in PROFILE_MAPS:
            pairs = getattr(parsed_args, key)
            if pairs:
                body[key] = base.parse_properties(pairs, flag=flag)
        if parsed_args.floating_pool:
            body["floating_pool"] = parsed_args.floating_pool
        for key in ("flavor_fallback_by_spec", "recreate_security_groups",
                    "import_keypair"):
            if getattr(parsed_args, key):
                body[key] = True
        return base.show(self.app_client.mapping_profile_create(body),
                         parsed_args)


class DeleteMappingProfile(base.FerryCommand):
    """Delete one or more mapping profiles, by name or id (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("profile", metavar="<profile>", nargs="+",
                            help="profile name or id")
        return parser

    def take_action(self, parsed_args):
        for profile in parsed_args.profile:
            self.app_client.mapping_profile_delete(profile)
