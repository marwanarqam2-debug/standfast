"""Competency CLI: text, JSON and exit codes through the entry point."""

from __future__ import annotations

import json


def _seed(cli) -> None:  # type: ignore[no-untyped-def]
    assert cli("init")[0] == 0
    assert (
        cli(
            "training",
            "course-add",
            "--code",
            "TG20",
            "--title",
            "TG20 awareness",
            "--duration-minutes",
            "240",
        )[0]
        == 0
    )
    assert cli("crew", "add", "--name", "Alpha", "--member", "Jo:scaffolder")[0] == 0


def test_competency_cli_flow(cli) -> None:  # type: ignore[no-untyped-def]
    _seed(cli)
    code, out, _err = cli(
        "competency",
        "requirement-set",
        "--role",
        "scaffolder",
        "--course-code",
        "TG20",
        "--required-level",
        "2",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)["required_level_name"] == "practitioner"

    code, out, _err = cli("competency", "gaps", "--as-of", "2026-02-01", as_json=True)
    assert code == 0
    report = json.loads(out)
    assert report["gap_count"] == 1
    assert report["gaps"][0]["state"] == "missing"

    code, out, _err = cli(
        "competency",
        "assess",
        "--member-id",
        "1",
        "--course-code",
        "TG20",
        "--level",
        "2",
        "--assessed-on",
        "2026-02-01",
        "--assessor",
        "pat",
        "--expires-on",
        "2027-02-01",
    )
    assert code == 0
    assert "practitioner" in out

    code, out, _err = cli("report", "competency-gaps", "--as-of", "2026-02-02", as_json=True)
    assert code == 0
    assert json.loads(out)["gap_count"] == 0

    code, out, _err = cli(
        "competency", "expiry", "--as-of", "2026-02-02", "--within-days", "400", as_json=True
    )
    assert code == 0
    assert json.loads(out)["creates_gap_count"] == 1


def test_competency_cli_errors(cli) -> None:  # type: ignore[no-untyped-def]
    _seed(cli)
    code, _out, err = cli(
        "competency",
        "requirement-set",
        "--role",
        "scaffolder",
        "--course-code",
        "TG20",
        "--required-level",
        "9",
    )
    assert code == 2
    assert "level" in err
    code, _out, _err = cli("competency", "requirement-remove", "999")
    assert code == 1  # unknown record: negative answer
