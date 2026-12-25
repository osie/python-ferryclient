# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""``openstack backup restore ...`` and ``openstack backup attachment ...``."""

from ferryclient.osc.v1 import base

COLUMNS = ("id", "backup_id", "mode", "state", "source_tier",
           "estimated_restore_seconds", "actual_restore_seconds")

ATTACH_COLUMNS = ("id", "backup_id", "state", "device", "created_at")

MODES = ["volume", "instance", "in_place", "bucket"]

TIERS = ["chunk", "rbd"]


class ListRestore(base.FerryLister):
    """List restores."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--backup", metavar="<backup>", dest="backup_id",
                            help="only restores of this backup")
        parser.add_argument("--status", metavar="<status>",
                            help="only restores in this status, e.g. running "
                                 "or error")
        parser.add_argument("--limit", type=int,
                            help="maximum restores returned")
        parser.add_argument("--project", metavar="<project>",
                            dest="project_id",
                            help="filter by project (operator)")
        return parser

    def take_action(self, parsed_args):
        restores = self.app_client.restore_list(
            backup_id=parsed_args.backup_id,
            state=parsed_args.status,
            limit=parsed_args.limit,
            project_id=parsed_args.project_id,
        )
        return base.listing(restores, COLUMNS, parsed_args)


class ShowRestore(base.FerryShowOne):
    """Show a restore, including anything it created."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("restore", metavar="<restore>", help="restore id")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.restore_show(parsed_args.restore), parsed_args)


class EstimateRestore(base.FerryShowOne):
    """Estimate how long a restore would take, without starting one."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--backup", metavar="<backup>", dest="backup_id",
                            required=True, help="backup to estimate")
        return parser

    def take_action(self, parsed_args):
        return base.show(self.app_client.restore_estimate(
            backup_id=parsed_args.backup_id), parsed_args)


class CreateRestore(base.FerryShowOne):
    """Start a restore of a backup.

    ``volume`` and ``instance`` create a new resource, reshaped by ``--disk``
    for either and by ``--flavor``, ``--network``, ``--key-name`` and
    ``--security-group`` for ``instance`` alone. ``bucket`` restores an
    object namespace into a new bucket. ``in_place`` overwrites the existing
    resource and destroys whatever is there, and is not the default.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--backup", metavar="<backup>", dest="backup_id",
                            required=True,
                            help="backup to restore (required)")
        parser.add_argument("--mode", metavar="<mode>", default="volume",
                            choices=MODES,
                            help="volume, instance, bucket or in_place "
                                 "(default: volume)")
        parser.add_argument("--name", metavar="<name>",
                            help="name of the new resource, or of a new bucket "
                                 "that must not exist")
        parser.add_argument("--volume-type", metavar="<type>",
                            help="volume type for restored volumes")
        parser.add_argument("--availability-zone", metavar="<az>",
                            help="target availability zone")
        parser.add_argument("--tier", metavar="<tier>", choices=TIERS,
                            help="source tier, chunk or rbd, default the "
                                 "fastest available")
        parser.add_argument("--flavor", metavar="<flavor>",
                            help="restore as new on a different flavor (mode "
                                 "instance)")
        parser.add_argument("--network", metavar="<network>",
                            action="append", dest="networks",
                            help="network name or id, for every port or one per "
                                 "port (repeatable)")
        parser.add_argument("--key-name", metavar="<key-pair>",
                            help="restore as new with a different key pair "
                                 "(mode instance)")
        parser.add_argument("--security-group", metavar="<group>",
                            action="append", dest="security_groups",
                            help="security group by name or id, mode instance "
                                 "(repeatable)")
        parser.add_argument("--disk", metavar="<resource-id>",
                            action="append", dest="disks",
                            help="restore only this disk, mode volume or "
                                 "instance (repeatable)")
        parser.add_argument("--target-project", metavar="<project>",
                            dest="target_project_id",
                            help="restore into another project (operator)")
        parser.add_argument("--mapping-profile", metavar="<profile>",
                            help="mapping profile, by name, for a backup "
                                 "another cloud wrote")
        parser.add_argument("--confirm-unresolved", metavar="<element>",
                            action="append",
                            help="accept an unmapped element, as "
                                 "element[:source] (repeatable)")
        parser.add_argument("--property", metavar="<key=value>",
                            action="append", dest="properties",
                            help="metadata on the created resource "
                                 "(repeatable)")
        parser.add_argument("--acknowledge-partial", action="store_true",
                            help="restore even though the backup is partial")
        parser.add_argument("--wait", action="store_true",
                            help="wait for the restore to finish")
        return parser

    def take_action(self, parsed_args):
        body = {"backup_id": parsed_args.backup_id, "mode": parsed_args.mode}
        for key, value in (
            ("name", parsed_args.name),
            ("volume_type", parsed_args.volume_type),
            ("availability_zone", parsed_args.availability_zone),
            ("tier", parsed_args.tier),
            ("target_project_id", parsed_args.target_project_id),
            ("mapping_profile", parsed_args.mapping_profile),
            ("confirm_unresolved", parsed_args.confirm_unresolved),
            ("flavor", parsed_args.flavor),
            ("key_name", parsed_args.key_name),
            ("networks", parsed_args.networks),
            ("security_groups", parsed_args.security_groups),
            ("resource_ids", parsed_args.disks),
        ):
            if value:
                body[key] = value
        if parsed_args.properties:
            body["metadata"] = base.parse_properties(parsed_args.properties)
        if parsed_args.acknowledge_partial:
            body["acknowledge_partial"] = True
        result = self.app_client.restore_create(body)
        if parsed_args.wait:
            base.wait_for_job(self.app_client, result.get("job_id"))
            result = base.wait_for_restore(self.app_client, result["id"])
        return base.show(result, parsed_args)


class ListAttachment(base.FerryLister):
    """List attached backups."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--backup", metavar="<backup>", dest="backup_id",
                            help="only attachments of this backup")
        parser.add_argument("--limit", type=int,
                            help="maximum attachments returned")
        parser.add_argument("--project", metavar="<project>",
                            dest="project_id",
                            help="filter by project (operator)")
        return parser

    def take_action(self, parsed_args):
        attachments = self.app_client.attachment_list(
            backup_id=parsed_args.backup_id, limit=parsed_args.limit,
            project_id=parsed_args.project_id)
        return base.listing(attachments, ATTACH_COLUMNS, parsed_args)


class CreateAttachment(base.FerryShowOne):
    """Attach one disk of a backup read-only to a running instance.

    The attachment detaches and cleans itself up when its --ttl runs out.
    """

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("--backup", metavar="<backup>", dest="backup_id",
                            required=True, help="backup to attach (required)")
        parser.add_argument("--instance", metavar="<instance>",
                            dest="target_instance_id", required=True,
                            help="running instance to attach it to "
                                 "(required)")
        parser.add_argument("--disk", metavar="<resource-id>",
                            dest="resource_id",
                            help="disk to attach by resource id, default the "
                                 "root disk")
        parser.add_argument("--device", metavar="<device>",
                            help="guest device name, e.g. /dev/vdb")
        parser.add_argument("--ttl", metavar="<duration>", default="4h",
                            help="detach and clean up after this long, e.g. "
                                 "30m or 24h (default: 4h)")
        parser.add_argument("--wait", action="store_true",
                            help="wait for the attachment to be ready")
        return parser

    def take_action(self, parsed_args):
        body = {"backup_id": parsed_args.backup_id,
                "target_instance_id": parsed_args.target_instance_id,
                "expires_in": parsed_args.ttl}
        if parsed_args.resource_id:
            body["resource_id"] = parsed_args.resource_id
        if parsed_args.device:
            body["device"] = parsed_args.device
        result = self.app_client.attachment_create(body)
        if parsed_args.wait:
            base.wait_for_job(self.app_client, result.get("job_id"))
        return base.show(result, parsed_args)


class DeleteAttachment(base.FerryCommand):
    """Detach one or more attached backups."""

    def get_parser(self, prog_name):
        parser = super().get_parser(prog_name)
        parser.add_argument("attachment", metavar="<attachment>", nargs="+",
                            help="attachment id")
        return parser

    def take_action(self, parsed_args):
        for attachment in parsed_args.attachment:
            self.app_client.attachment_delete(attachment)
