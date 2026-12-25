# Copyright the Ferry authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may not
# use this file except in compliance with the License. You may obtain a copy of
# the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""The command tree as ``openstack`` resolves it, and the help on every option."""

import pathlib
import re

import pytest
from cliff.commandmanager import CommandManager

try:  # pragma: no cover - the metadata layout differs across Pythons
    from importlib.metadata import entry_points
except ImportError:  # pragma: no cover
    from importlib_metadata import entry_points

from ferryclient.osc.v1 import base

GROUP = "openstack.backup.v1"
UUID = "88888888-8888-4888-8888-888888888888"

TREE = """
backup list
backup show
backup create
backup delete
backup undelete
backup verify
backup metrics show
backup record show
backup plan list
backup plan show
backup plan create
backup plan set
backup plan unset
backup plan delete
backup plan undelete
backup plan exception list
backup plan missed backup list
backup plan sla show
backup policy list
backup policy show
backup policy create
backup policy set
backup policy unset
backup policy assign
backup policy unassign
backup policy deprecate
backup policy retire
backup policy delete
backup vault list
backup vault show
backup vault create
backup vault set
backup vault unset
backup vault delete
backup resource list
backup retention simulate
backup restore list
backup restore show
backup restore create
backup restore estimate
backup attachment list
backup attachment create
backup attachment delete
backup job list
backup job show
backup job cancel
backup group list
backup group show
backup group create
backup group set
backup group delete
backup group register
backup group release
backup group recover
backup group test
backup group resync
backup group cleanup
backup group sla show
backup group readiness show
backup group mirror list
backup group run list
backup group run show
backup group run cancel
backup group run abort
backup group run resume
backup group delegation create
backup group delegation delete
backup group split brain acknowledge
backup group failback binding create
backup test profile list
backup test profile create
backup test profile set
backup test profile unset
backup test profile delete
backup recovery binding list
backup recovery binding show
backup recovery binding create
backup recovery binding delete
backup mapping profile list
backup mapping profile show
backup mapping profile create
backup mapping profile delete
backup standby list
backup standby show
backup standby create
backup standby delete
backup standby promote
backup repository list
backup repository show
backup repository create
backup repository set
backup repository unset
backup repository delete
backup repository usage show
backup repository group list
backup mover list
backup site list
backup legal hold create
backup legal hold list
backup legal hold delete
backup coverage show
backup usage show
backup key list
backup key export
backup key import
backup quota show
backup quota set
backup quota unset
backup project purge
backup support bundle create
backup support bundle show
backup version show
"""

GONE = """
backup point list
backup point show
backup point create
backup point delete
backup point verify
backup point metrics show
backup point document show
backup plan restore
backup plan refusal list
backup plan missed tick list
backup group arm
backup group disarm
backup group retire
backup group failback bindings create
backup bubble policy list
backup bubble policy create
backup bubble policy set
backup bubble policy delete
backup recovery binding dry run
backup recovery group list
backup recovery profile list
backup recovery profile create
backup recovery profile delete
"""


def _names(block):
    return [line for line in block.strip().splitlines() if line]


def _installed():
    eps = entry_points()
    selected = eps.select(group=GROUP) if hasattr(eps, "select") \
        else eps.get(GROUP, [])
    return {ep.name: ep.value for ep in selected}


def _declared():
    text = (pathlib.Path(__file__).resolve().parents[1]
            / "pyproject.toml").read_text()
    section = text.split(f'[project.entry-points."{GROUP}"]', 1)[1]
    section = section.split("\n[", 1)[0]
    return dict(re.findall(r'^(\w+) = "([^"]+)"$', section, re.MULTILINE))


@pytest.fixture(scope="module")
def manager():
    mgr = CommandManager(None)
    mgr.add_command_group(GROUP)
    return mgr


def test_the_installed_commands_are_the_declared_ones():
    assert _installed() == _declared(), (
        "the installed entry points are stale: pip install -e . again")


def test_the_tree_is_the_shared_tree():
    assert sorted(name.replace("_", " ") for name in _declared()) == \
        sorted(_names(TREE))


@pytest.mark.parametrize("argv, name, rest", [
    (["backup", "list"], "backup list", []),
    (["backup", "plan", "list"], "backup plan list", []),
    (["backup", "show", UUID], "backup show", [UUID]),
    (["backup", "create", "--plan", "web"], "backup create",
     ["--plan", "web"]),
    (["backup", "delete", UUID, UUID], "backup delete", [UUID, UUID]),
    (["backup", "metrics", "show", UUID], "backup metrics show", [UUID]),
    (["backup", "record", "show", UUID, "--repository", "cold"],
     "backup record show", [UUID, "--repository", "cold"]),
    (["backup", "test", "profile", "list"], "backup test profile list", []),
    (["backup", "group", "test", "payments"], "backup group test",
     ["payments"]),
    (["backup", "group", "delete", "delegation"], "backup group delete",
     ["delegation"]),
    (["backup", "group", "delegation", "create", "payments"],
     "backup group delegation create", ["payments"]),
    (["backup", "plan", "missed", "backup", "list", "web"],
     "backup plan missed backup list", ["web"]),
    (["backup", "repository", "group", "list", "cold"],
     "backup repository group list", ["cold"]),
])
def test_each_command_resolves_beside_its_neighbours(manager, argv, name,
                                                     rest):
    _factory, found, search_args = manager.find_command(argv)
    assert (found, search_args) == (name, rest)


@pytest.mark.parametrize("name", _names(TREE))
def test_every_command_in_the_tree_resolves(manager, name):
    _factory, found, search_args = manager.find_command(name.split())
    assert (found, search_args) == (name, [])


@pytest.mark.parametrize("name", _names(GONE))
def test_the_old_names_are_gone(manager, name):
    with pytest.raises(ValueError):
        manager.find_command(name.split() + ["x"])


class _Lister(base.FerryLister):
    def take_action(self, parsed_args):
        return (), ()


class _ShowOne(base.FerryShowOne):
    def take_action(self, parsed_args):
        return (), ()


CLIFF = {option for cls in (_Lister, _ShowOne)
         for action in cls(app=None, app_args=None).get_parser("x")._actions
         for option in action.option_strings}


def _options():
    for name, value in sorted(_installed().items()):
        module, _, attr = value.partition(":")
        cls = getattr(__import__(module, fromlist=[attr]), attr)
        parser = cls(app=None, app_args=None).get_parser("openstack " + name)
        for action in parser._actions:
            if set(action.option_strings) <= CLIFF:
                continue
            yield name, "/".join(action.option_strings), action.help


OWN = list(_options())


@pytest.mark.parametrize("name, option, text", OWN,
                         ids=[f"{n}:{o}" for n, o, _ in OWN])
def test_every_option_has_one_line_of_help(name, option, text):
    assert text, f"{name} {option} has no help"
    assert len(text) < 70, f"{name} {option}: {len(text)} characters"
    assert not text.endswith("."), f"{name} {option} ends with a period"
    assert text.isascii() and ";" not in text, f"{name} {option}: {text}"


def test_pyyaml_is_declared():
    text = (pathlib.Path(__file__).resolve().parents[1]
            / "pyproject.toml").read_text()
    dependencies = text.split("dependencies = [", 1)[1].split("]", 1)[0]
    assert re.search(r'"PyYAML\b', dependencies)


def test_a_table_reads_titles_and_a_machine_reads_api_names():
    assert base.title("state") == "Status"
    assert base.title("resource_kind") == "Resource Kind"
    assert base.title("created_at") == "Created At"
    assert base.title("tier") == "Recovery Tier"
    assert base.title("copies") == "Copies"
    assert base.title("group_uid") == "Group UID"

    items = [{"id": UUID, "state": "committed", "copies": "both"}]
    columns = ("id", "state", "copies")
    for formatter, headers in (("table", ("ID", "Status", "Copies")),
                               ("csv", ("ID", "Status", "Copies")),
                               ("json", columns), ("yaml", columns),
                               ("value", columns)):
        parsed = type("Args", (), {"formatter": formatter})()
        assert base.listing(items, columns, parsed)[0] == headers


@pytest.mark.parametrize("formatter, asked, wanted", [
    ("table", ["state", "Copies"], ["Status", "Copies"]),
    ("table", ["Status"], ["Status"]),
    ("json", ["Status", "copies"], ["state", "copies"]),
])
def test_a_column_is_picked_by_either_name(formatter, asked, wanted):
    parsed = type("Args", (), {"formatter": formatter, "columns": asked,
                               "sort_columns": asked})()
    base.listing([], ("id", "state", "copies"), parsed)
    assert parsed.columns == wanted and parsed.sort_columns == wanted
