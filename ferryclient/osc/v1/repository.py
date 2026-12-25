# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""``openstack backup repository ...``: where backups are stored (operator)."""

from ferryclient.osc.v1 import base

COLUMNS = ("id", "name", "kind", "site_id", "local", "driver",
           "credentials_sealed", "warnings")
GROUP_COLUMNS = ("group_uid", "name", "origin_cloud", "source_project", "tier",
                 "member_count", "version", "published_at", "registered_as")


def _add_lock_options(parser):
    lock = parser.add_argument_group(
        "retention contract (the lock is the repository's)")
    lock.add_argument("--lock-mode", metavar="<mode>",
                      choices=["compliance", "governance"],
                      help="compliance or governance, setting one makes the "
                           "repository locked")
    lock.add_argument("--lock-min-retention", metavar="<duration>",
                      help="lock floor every object written here is held for, "
                           "e.g. 720h")
    lock.add_argument("--lock-max-retention", metavar="<duration>",
                      help="lock ceiling, 0 or unset for none")
    lock.add_argument("--lock-changeable-until", metavar="<RFC3339>",
                      help="end of the correction window, three days after "
                           "creation if unset")
    lock.add_argument("--soft-delete-grace", metavar="<duration>",
                      help="how long an operator can undelete a backup or "
                           "plan, 0 for none")
    return lock


def _add_reach_options(parser):
    reach = parser.add_argument_group(
        "where it is readable (what a cross-site recovery reads)")
    reach.add_argument("--reachable-from-site", metavar="<site>",
                       action="append", dest="reachable_from_sites",
                       help="site that can read this repository, by name or "
                            "id (repeatable)")
    reach.add_argument("--replica-of", metavar="<repository>",
                       help="the repository this one is a near-replica of, "
                            "by name or id")
    return reach


def _reach_body(parsed_args, client):
    body = {}
    if parsed_args.reachable_from_sites:
        body["reachable_from_sites"] = [
            client.site_find(site) for site in parsed_args.reachable_from_sites]
    if parsed_args.replica_of:
        body["replica_of"] = client.repository_find(parsed_args.replica_of)
    return body


def _lock_body(parsed_args):
    lock = {}
    for key, value in (
        ("mode", parsed_args.lock_mode),
        ("min_retention", parsed_args.lock_min_retention),
        ("max_retention", parsed_args.lock_max_retention),
        ("changeable_until", parsed_args.lock_changeable_until),
    ):
        if value:
            lock[key] = value
    return lock


class ListRepository(base.FerryLister):
    """List repositories."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--kind", metavar="<kind>",
                            choices=["chunk", "rbd"],
                            help="chunk or rbd")
        parser.add_argument("--limit", type=int,
                            help="maximum repositories returned")
        return parser

    def take_action(self, parsed_args):
        repositories = [
            r for r in self.app_client.repository_list(limit=parsed_args.limit)
            if not parsed_args.kind or r.get("kind") == parsed_args.kind
        ]
        return base.listing(repositories, COLUMNS, parsed_args)


class ShowRepository(base.FerryShowOne):
    """Show a repository and any warnings."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("repository", metavar="<repository>",
                            help="repository name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(
            self.app_client.repository_show(parsed_args.repository), parsed_args)


class CreateRepository(base.FerryShowOne):
    """Create a repository.

    ``chunk`` is deduplicated, encrypted object storage that holds backups,
    and ``rbd`` is a tier of Ceph images that makes recent restores fast and
    takes none of the object-storage options. Under --lock-mode compliance
    nothing deletes an object before its retain-until date, and under
    governance an operator with bypass can.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("name", metavar="<name>", help="repository name")
        parser.add_argument("--kind", metavar="<kind>", required=True,
                            choices=["chunk", "rbd"],
                            help="chunk or rbd")
        parser.add_argument("--site", metavar="<site>", dest="site_name",
                            required=True,
                            help="the locality domain movers share with it")

        chunk = parser.add_argument_group("chunk repositories")
        chunk.add_argument("--driver", metavar="<driver>",
                           help="s3, rados or posix")
        chunk.add_argument("--endpoint", metavar="<url>",
                           help="S3 endpoint URL")
        chunk.add_argument("--bucket", metavar="<bucket>", help="S3 bucket")
        chunk.add_argument("--region", metavar="<region>", help="S3 region")
        # NOT --prefix. cliff's shell formatter registers a global --prefix on
        # every command, so adding one here makes argparse refuse to build the
        # parser at all: the command aborts with "Cannot resolve conflicting
        # option string" before it has looked at a single argument.
        chunk.add_argument("--object-prefix", metavar="<prefix>", dest="prefix",
                           help="key prefix in the bucket, or the filesystem "
                                "root for posix")
        chunk.add_argument("--chunk-size", metavar="<bytes>", type=int,
                           help="chunk size in bytes, fixed at creation")
        chunk.add_argument("--access-key", metavar="<key>",
                           help="S3 access key")
        chunk.add_argument("--secret-key", metavar="<key>",
                           help="S3 secret key, sealed by the key manager and "
                                "not returned")
        chunk.add_argument("--ambient-credentials", action="store_true",
                           help="use the movers' ambient credentials, skip "
                                "listing the repository")

        rbd = parser.add_argument_group("rbd tiers")
        rbd.add_argument("--ceph-conf", metavar="<path>",
                         help="ceph.conf path for an rbd tier")
        rbd.add_argument("--ceph-user", metavar="<user>",
                         help="cephx user for an rbd tier")
        rbd.add_argument("--pool", metavar="<pool>",
                         help="Ceph pool for an rbd tier")
        rbd.add_argument("--namespace", metavar="<namespace>",
                         help="RADOS namespace within the pool")

        _add_reach_options(parser)
        _add_lock_options(parser)
        return parser

    def take_action(self, parsed_args):
        if parsed_args.kind == "rbd":
            rejected = [
                name for name, value in (
                    ("--driver", parsed_args.driver),
                    ("--bucket", parsed_args.bucket),
                    ("--endpoint", parsed_args.endpoint),
                    ("--chunk-size", parsed_args.chunk_size),
                    ("--access-key", parsed_args.access_key),
                    ("--lock-mode", parsed_args.lock_mode),
                    ("--lock-min-retention", parsed_args.lock_min_retention),
                    ("--lock-max-retention", parsed_args.lock_max_retention),
                    ("--lock-changeable-until",
                     parsed_args.lock_changeable_until),
                ) if value
            ]
            if rejected:
                # Refused here rather than dropped silently: an rbd tier that
                # appears to have taken a bucket is a repository the operator
                # believes is object-backed and is not.
                raise SystemExit(
                    f"only --kind chunk takes {', '.join(rejected)}")

        body = {
            "name": parsed_args.name,
            "kind": parsed_args.kind,
            "site_name": parsed_args.site_name,
        }
        for key, value in (
            ("driver", parsed_args.driver),
            ("endpoint", parsed_args.endpoint),
            ("bucket", parsed_args.bucket),
            ("region", parsed_args.region),
            ("prefix", parsed_args.prefix),
            ("chunk_size", parsed_args.chunk_size),
            ("ceph_conf", parsed_args.ceph_conf),
            ("ceph_user", parsed_args.ceph_user),
            ("pool", parsed_args.pool),
            ("namespace", parsed_args.namespace),
            ("access_key", parsed_args.access_key),
            ("secret_key", parsed_args.secret_key),
        ):
            if value:
                body[key] = value
        body.update(_reach_body(parsed_args, self.app_client))
        lock = _lock_body(parsed_args)
        if lock:
            body["object_lock"] = lock
        if parsed_args.soft_delete_grace:
            body["soft_delete_grace"] = parsed_args.soft_delete_grace
        if parsed_args.ambient_credentials:
            body["environment_credentials"] = True
        return base.show(self.app_client.repository_create(body), parsed_args)


class SetRepository(base.FerryCommand):
    """Update a repository, including its retention contract.

    The driver, bucket and chunk size are fixed at creation.
    --reachable-from-site replaces the whole list. Inside the contract's grace
    anything about the contract may change, and after it the floor only
    increases, the mode is fixed and the block cannot be removed.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("repository", metavar="<repository>",
                            help="repository name or id")
        parser.add_argument("--endpoint", metavar="<url>",
                            help="new S3 endpoint URL")
        parser.add_argument("--region", metavar="<region>",
                            help="new S3 region")
        parser.add_argument("--access-key", metavar="<key>",
                            help="new S3 access key")
        parser.add_argument("--secret-key", metavar="<key>",
                            help="new S3 secret key")
        parser.add_argument("--ambient-credentials", action="store_true",
                            help="skip listing a remote repository before "
                                 "saving the change")
        _add_reach_options(parser)
        _add_lock_options(parser)
        return parser

    def take_action(self, parsed_args):
        body = {}
        for key, value in (
            ("endpoint", parsed_args.endpoint),
            ("region", parsed_args.region),
            ("access_key", parsed_args.access_key),
            ("secret_key", parsed_args.secret_key),
            ("soft_delete_grace", parsed_args.soft_delete_grace),
        ):
            if value:
                body[key] = value
        body.update(_reach_body(parsed_args, self.app_client))
        lock = _lock_body(parsed_args)
        if lock:
            body["object_lock"] = lock
        if not body:
            raise SystemExit("no change requested")
        if parsed_args.ambient_credentials:
            body["environment_credentials"] = True
        self.app_client.repository_update(parsed_args.repository, body)


class UnsetRepository(base.FerryCommand):
    """Clear fields of a repository.

    The retention contract can be removed only inside its grace.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("repository", metavar="<repository>",
                            help="repository name or id")
        parser.add_argument("--reachable-from-site", action="store_true",
                            dest="reachable_from_sites",
                            help="empty the list of sites that can read it")
        parser.add_argument("--replica-of", action="store_true",
                            help="it is no longer a replica of another")
        parser.add_argument("--object-lock", action="store_true",
                            help="remove the retention contract")
        return parser

    def take_action(self, parsed_args):
        body = {}
        if parsed_args.reachable_from_sites:
            body["reachable_from_sites"] = []
        if parsed_args.replica_of:
            body["replica_of"] = ""
        if parsed_args.object_lock:
            body["clear_object_lock"] = True
        if not body:
            raise SystemExit("no change requested")
        self.app_client.repository_update(parsed_args.repository, body)


class DeleteRepository(base.FerryCommand):
    """Delete one or more repositories.

    A repository still holding an object under lock is refused.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("repository", metavar="<repository>", nargs="+",
                            help="repository name or id")
        return parser

    def take_action(self, parsed_args):
        for repository in parsed_args.repository:
            self.app_client.repository_delete(repository)


class ShowRepositoryUsage(base.FerryShowOne):
    """Show what a repository is actually storing (operator).

    Repository-wide figures: physical bytes, the cross-tenant dedup margin,
    sweep state and a row per tenant. It needs a system-scoped token.
    ``openstack backup usage show`` shows one project's usage.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("repository", metavar="<repository>",
                            help="repository name or id")
        return parser

    def take_action(self, parsed_args):
        return base.show(
            self.app_client.repository_usage(parsed_args.repository), parsed_args)


class ListRepositoryGroup(base.FerryLister):
    """List the protection groups a repository describes (operator).

    Each is the newest version of a group document another region wrote, as
    this region's catalogue read it. ``registered_as`` names this region's
    recovery of it, once one is registered with ``openstack backup group
    register``.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("repository", metavar="<repository>",
                            help="repository to read, by name or id")
        parser.add_argument("--origin-cloud", metavar="<cloud>",
                            help="only groups this cloud wrote")
        return parser

    def take_action(self, parsed_args):
        groups = self.app_client.repository_groups(
            parsed_args.repository, origin_cloud=parsed_args.origin_cloud)
        return base.listing(groups, GROUP_COLUMNS, parsed_args)
