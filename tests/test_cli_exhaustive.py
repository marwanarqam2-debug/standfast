"""Exhaustive CLI listing: every command exists and answers --help.

The parser tree is walked recursively; every leaf command must
print help and exit 0, and the leaf count is floored so a command
group silently dropping out of the registry fails here.
"""

from __future__ import annotations

import argparse

import pytest

from standfast.cli import build_parser, main


def _leaf_commands(
    parser: argparse.ArgumentParser, prefix: tuple[str, ...] = ()
) -> list[tuple[str, ...]]:
    leaves: list[tuple[str, ...]] = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, subparser in action.choices.items():
                leaves.extend(_leaf_commands(subparser, (*prefix, name)))
    if not leaves and prefix:
        return [prefix]
    return leaves


def test_cli_has_a_full_command_surface() -> None:
    leaves = _leaf_commands(build_parser())
    assert len(leaves) >= 200, f"only {len(leaves)} leaf commands registered"
    # No duplicate registrations of the same command path.
    assert len(leaves) == len(set(leaves))


def test_every_leaf_command_answers_help(capsys) -> None:  # type: ignore[no-untyped-def]
    failures: list[str] = []
    for leaf in _leaf_commands(build_parser()):
        with pytest.raises(SystemExit) as excinfo:
            main([*leaf, "--help"])
        if excinfo.value.code != 0:
            failures.append(" ".join(leaf))
    capsys.readouterr()
    assert failures == []


def test_top_level_groups_cover_the_domain() -> None:
    leaves = _leaf_commands(build_parser())
    groups = {leaf[0] for leaf in leaves}
    assert groups >= {
        "customer",
        "hire",
        "invoice",
        "quote",
        "design",
        "delivery",
        "repair-order",
        "purchase-order",
        "doctor",
        "health",
        "report",
    }
