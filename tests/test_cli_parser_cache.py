"""Parser-build caching: same tree reused, environment still honoured.

Building the parser registers every command group; doing it on
every ``main`` call made the exhaustive help test spend minutes
rebuilding an identical tree. The cache is keyed on the two
environment defaults the tree actually depends on.
"""

from __future__ import annotations

import pytest

from standfast.cli import build_parser, main


def test_parser_is_reused_between_calls() -> None:
    assert build_parser() is build_parser()


def test_environment_defaults_still_apply(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STANDFAST_DB", "from-env.db")
    monkeypatch.setenv("STANDFAST_ACTOR", "env-actor")
    args = build_parser().parse_args(["health"])
    assert args.db == "from-env.db"
    assert args.actor == "env-actor"
    monkeypatch.setenv("STANDFAST_DB", "other.db")
    monkeypatch.delenv("STANDFAST_ACTOR")
    args = build_parser().parse_args(["health"])
    assert args.db == "other.db"
    assert args.actor is None


def test_reused_parser_parses_independently() -> None:
    parser = build_parser()
    first = parser.parse_args(["--json", "health"])
    second = parser.parse_args(["health"])
    assert first.json is True
    assert second.json is False
    assert first.command == second.command == "health"


def test_help_still_exits_zero_through_main(capsys: pytest.CaptureFixture[str]) -> None:
    for leaf in (["hire", "--help"], ["waiver", "claim", "--help"], ["--help"]):
        with pytest.raises(SystemExit) as excinfo:
            main(leaf)
        assert excinfo.value.code == 0
    capsys.readouterr()
