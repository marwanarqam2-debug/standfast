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


def seed_customer_component(capsys, db_path: str) -> None:
    assert (
        main(["--db", db_path, "--actor", "sam", "customer", "add", "--name", "Acme Builders"]) == 0
    )
    assert (
        main(
            [
                "--db",
                db_path,
                "--actor",
                "sam",
                "component",
                "add",
                "--sku",
                "BOARD-225",
                "--name",
                "Scaffold board",
                "--category",
                "board",
                "--stock",
                "500",
                "--weekly-rate",
                "1.20",
            ]
        )
        == 0
    )
    capsys.readouterr()


def test_quote_create_add_line_show_list(capsys, db_path: str) -> None:
    seed_customer_component(capsys, db_path)
    code, quote = run_json(
        capsys,
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "create",
            "--customer-id",
            "1",
            "--valid-until",
            "2026-02-01",
            "--start",
            "2026-02-02",
            "--end",
            "2026-02-16",
            "--deposit",
            "250.00",
            "--tax-rate-bp",
            "2000",
        ],
    )
    assert code == 0
    assert quote["reference"] == "Q-000001"  # type: ignore[index]
    code, quote = run_json(
        capsys,
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "add-line",
            "1",
            "--sku",
            "BOARD-225",
            "--quantity",
            "90",
        ],
    )
    assert code == 0
    assert quote["subtotal_cents"] == 90 * 2 * 120  # type: ignore[index]
    code, quote = run_json(
        capsys,
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "add-line",
            "1",
            "--kind",
            "erection",
            "--description",
            "Erect scaffold",
            "--quantity",
            "1",
            "--weekly-rate",
            "800.00",
        ],
    )
    assert code == 0
    assert quote["total_cents"] == 121920  # type: ignore[index]
    code, shown = run_json(capsys, ["--db", db_path, "--json", "quote", "show", "1"])
    assert code == 0
    assert len(shown["lines"]) == 2  # type: ignore[index]
    code, listed = run_json(
        capsys, ["--db", db_path, "--json", "quote", "list", "--status", "draft"]
    )
    assert code == 0
    assert [row["reference"] for row in listed] == ["Q-000001"]  # type: ignore[union-attr]


def test_quote_mutation_without_actor_exit_2(capsys, db_path: str) -> None:
    code = main(
        [
            "--db",
            db_path,
            "--json",
            "quote",
            "create",
            "--customer-id",
            "1",
            "--valid-until",
            "2026-02-01",
            "--start",
            "2026-02-02",
            "--end",
            "2026-02-16",
        ]
    )
    assert code == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "actor_required"
