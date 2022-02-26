"""CLI end-to-end for design take-off, quotes and metrics."""

from __future__ import annotations

import json

import pytest

from standfast.cli import main


@pytest.fixture
def db_path(tmp_path) -> str:
    path = str(tmp_path / "yard.db")
    assert main(["--db", path, "init"]) == 0
    return path


def run_json(capsys, argv: list[str]) -> tuple[int, object]:
    capsys.readouterr()
    code = main(argv)
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else None


def test_design_takeoff_json_and_disclaimer(capsys, tmp_path) -> None:
    # No database needed: the take-off is pure arithmetic.
    code, payload = run_json(
        capsys,
        [
            "--db",
            str(tmp_path / "absent.db"),
            "--json",
            "design",
            "takeoff",
            "--facade-length",
            "10",
            "--height",
            "6",
        ],
    )
    assert code == 0
    assert payload["bays"] == 5  # type: ignore[index]
    assert payload["lifts"] == 3  # type: ignore[index]
    quantities = {item["key"]: item["quantity"] for item in payload["items"]}  # type: ignore[index]
    assert quantities["boards"] == 90
    assert quantities["couplers_right_angle"] == 212
    assert "not structural certification" in payload["disclaimer"]  # type: ignore[index]


def test_design_takeoff_text(capsys, tmp_path) -> None:
    code = main(
        [
            "--db",
            str(tmp_path / "absent.db"),
            "design",
            "takeoff",
            "--facade-length",
            "10",
            "--height",
            "6",
            "--load-class",
            "heavy",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "item key=boards" in out
    assert "load_kg_per_m2=300" in out
    assert "not structural certification" in out


def test_design_takeoff_invalid_input_exit_2(capsys, tmp_path) -> None:
    code = main(
        [
            "--db",
            str(tmp_path / "absent.db"),
            "--json",
            "design",
            "takeoff",
            "--facade-length",
            "10",
            "--height",
            "6",
            "--bay-length",
            "2.4",
            "--load-class",
            "heavy",
        ]
    )
    assert code == 2
    error = json.loads(capsys.readouterr().err)
    assert error["error"]["code"] == "bay_length_exceeds_load_class"
