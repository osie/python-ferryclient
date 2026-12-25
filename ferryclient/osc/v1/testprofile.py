from ferryclient.osc.v1 import base

COLUMNS = ("id", "name", "project_id", "network_cidrs", "strict",
           "jump_host", "max_duration", "permitted_checks",
           "isolation_canaries")
CHECKS = ("tcp", "http")


def _duration(nanoseconds):
    if isinstance(nanoseconds, bool) or not isinstance(nanoseconds, int):
        return nanoseconds
    hours, rest = divmod(nanoseconds // 1_000_000_000, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}h{minutes}m{seconds}s"


def _view(profile, parsed_args):
    if not isinstance(profile, dict) or base.structured(parsed_args):
        return profile
    return dict(profile, max_duration=_duration(profile.get("max_duration")))


def _add_fields(parser, create):
    parser.add_argument("--target-project", metavar="<project>",
                        dest="project_id", required=create,
                        help="operator project every test under this "
                             "profile is built in")
    parser.add_argument("--network-cidr", metavar="<cidr>", action="append",
                        dest="network_cidrs", required=create,
                        help="CIDR to allocate test networks from "
                             "(repeatable, replaces on set)")
    strict = parser.add_mutually_exclusive_group()
    strict.add_argument("--strict", action="store_const", const=True,
                        dest="strict",
                        help="forbid routers, gateways and floating IPs "
                             "(default for a new profile)")
    strict.add_argument("--no-strict", action="store_const", const=False,
                        dest="strict",
                        help="allow routers and floating IPs on a test's "
                             "networks")
    jump = parser.add_mutually_exclusive_group()
    jump.add_argument("--jump-host", action="store_const", const=True,
                      dest="jump_host",
                      help="build a jump host for checks and canaries "
                           "(default for a new profile)")
    jump.add_argument("--no-jump-host", action="store_const", const=False,
                      dest="jump_host",
                      help="build no jump host")
    parser.add_argument("--jump-host-image", metavar="<image>",
                        help="image the jump host boots, default the "
                             "service's probe image")
    parser.add_argument("--jump-host-flavor", metavar="<flavor>",
                        help="flavor of the jump host, default the service's "
                             "probe flavor")
    parser.add_argument("--max-duration", metavar="<duration>",
                        help="how long a test network may stand, 10m to "
                             "168h, 1h for a new profile")
    parser.add_argument("--permitted-check", metavar="<check>",
                        action="append", dest="permitted_checks",
                        choices=CHECKS,
                        help="allowed health check, tcp or http (repeatable, "
                             "replaces on set)")
    parser.add_argument("--isolation-canary", metavar="<host:port>",
                        action="append", dest="isolation_canaries",
                        help="address a test network must not reach "
                             "(repeatable, replaces on set)")


def _body(parsed_args):
    body = {}
    for key in ("name", "project_id", "network_cidrs", "strict", "jump_host",
                "jump_host_image", "jump_host_flavor", "max_duration",
                "permitted_checks", "isolation_canaries"):
        value = getattr(parsed_args, key, None)
        if value is not None:
            body[key] = value
    return body


class ListTestProfile(base.FerryLister):
    """List the test profiles a test failover can run under."""

    def take_action(self, parsed_args):
        profiles = [_view(p, parsed_args)
                    for p in self.app_client.test_profile_list()]
        return base.listing(profiles, COLUMNS, parsed_args)


class CreateTestProfile(base.FerryShowOne):
    """Create a test profile: how a test's isolated network is built (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("name", metavar="<name>",
                            help="profile name, unique on this cloud")
        _add_fields(parser, create=True)
        return parser

    def take_action(self, parsed_args):
        return base.show(_view(self.app_client.test_profile_create(
            _body(parsed_args)), parsed_args), parsed_args)


class SetTestProfile(base.FerryShowOne):
    """Change the given fields of a test profile (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("test_profile", metavar="<test-profile>",
                            help="test profile name or id")
        parser.add_argument("--name", metavar="<name>", help="new name")
        _add_fields(parser, create=False)
        return parser

    def take_action(self, parsed_args):
        body = _body(parsed_args)
        if not body:
            raise SystemExit("no change requested")
        return base.show(_view(self.app_client.test_profile_update(
            parsed_args.test_profile, body), parsed_args), parsed_args)


class UnsetTestProfile(base.FerryShowOne):
    """Clear fields of a test profile (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("test_profile", metavar="<test-profile>",
                            help="test profile name or id")
        parser.add_argument("--isolation-canary", action="store_true",
                            dest="isolation_canaries",
                            help="remove every isolation canary")
        parser.add_argument("--jump-host-image", action="store_true",
                            help="boot the service's probe image")
        parser.add_argument("--jump-host-flavor", action="store_true",
                            help="use the service's probe flavor")
        return parser

    def take_action(self, parsed_args):
        body = {}
        if parsed_args.isolation_canaries:
            body["isolation_canaries"] = []
        for key in ("jump_host_image", "jump_host_flavor"):
            if getattr(parsed_args, key):
                body[key] = ""
        if not body:
            raise SystemExit("no change requested")
        return base.show(_view(self.app_client.test_profile_update(
            parsed_args.test_profile, body), parsed_args), parsed_args)


class DeleteTestProfile(base.FerryCommand):
    """Delete test profiles no registration names and no test ran under (operator)."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("test_profile", metavar="<test-profile>",
                            nargs="+", help="test profile name or id")
        return parser

    def take_action(self, parsed_args):
        for profile in parsed_args.test_profile:
            self.app_client.test_profile_delete(profile)
