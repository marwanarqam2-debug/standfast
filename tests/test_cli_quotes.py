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


def priced_cli_quote(capsys, db_path: str) -> None:
    seed_customer_component(capsys, db_path)
    assert (
        main(
            [
                "--db",
                db_path,
                "--actor",
                "sam",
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
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "--db",
                db_path,
                "--actor",
                "sam",
                "quote",
                "add-line",
                "1",
                "--sku",
                "BOARD-225",
                "--quantity",
                "90",
            ]
        )
        == 0
    )
    capsys.readouterr()


def test_quote_send_accept_convert_cli(capsys, db_path: str) -> None:
    priced_cli_quote(capsys, db_path)
    code, quote = run_json(
        capsys,
        ["--db", db_path, "--actor", "sam", "--json", "quote", "send", "1", "--date", "2026-01-20"],
    )
    assert (code, quote["status"]) == (0, "sent")  # type: ignore[index]
    code, quote = run_json(
        capsys,
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "accept",
            "1",
            "--date",
            "2026-01-25",
        ],
    )
    assert (code, quote["status"]) == (0, "accepted")  # type: ignore[index]
    code, quote = run_json(
        capsys,
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "convert",
            "1",
            "--date",
            "2026-01-26",
        ],
    )
    assert code == 0
    assert quote["status"] == "converted"  # type: ignore[index]
    assert quote["hire"]["reference"] == "SF-000001"  # type: ignore[index]
    assert quote["hire"]["lines"][0]["quantity"] == 90  # type: ignore[index]
    # Double conversion is a negative answer: exit 1 with a stable code.
    code = main(
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "convert",
            "1",
            "--date",
            "2026-01-27",
        ]
    )
    assert code == 1
    assert json.loads(capsys.readouterr().err)["error"]["code"] == ("quote_transition_invalid")


def test_quote_reject_and_expire_cli(capsys, db_path: str) -> None:
    priced_cli_quote(capsys, db_path)
    code, quote = run_json(
        capsys,
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "reject",
            "1",
            "--date",
            "2026-01-21",
        ],
    )
    assert (code, quote["status"]) == (0, "rejected")  # type: ignore[index]
    # A second, lapsed quote expires by sweep.
    assert (
        main(
            [
                "--db",
                db_path,
                "--actor",
                "sam",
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
        == 0
    )
    capsys.readouterr()
    code, expired = run_json(
        capsys,
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "expire-sweep",
            "--date",
            "2026-02-02",
        ],
    )
    assert code == 0
    assert [row["reference"] for row in expired] == ["Q-000002"]  # type: ignore[union-attr]


def test_quote_from_design_and_report_cli(capsys, db_path: str) -> None:
    from standfast.quote_design import DEFAULT_SKU_MAPPING

    assert (
        main(["--db", db_path, "--actor", "sam", "customer", "add", "--name", "Acme Builders"]) == 0
    )
    for key, sku in DEFAULT_SKU_MAPPING.items():
        category = "board" if "board" in key else "coupler" if "coupler" in key else "tube"
        if key in ("ties", "base_plates"):
            category = "fitting"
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
                    sku,
                    "--name",
                    key,
                    "--category",
                    category,
                    "--stock",
                    "1000",
                    "--weekly-rate",
                    "1.00",
                ]
            )
            == 0
        )
    capsys.readouterr()
    code, quote = run_json(
        capsys,
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "from-design",
            "--customer-id",
            "1",
            "--valid-until",
            "2026-02-01",
            "--start",
            "2026-02-02",
            "--end",
            "2026-02-16",
            "--facade-length",
            "10",
            "--height",
            "6",
        ],
    )
    assert code == 0
    assert len(quote["lines"]) == 13  # type: ignore[index]
    assert quote["design"]["geometry"]["bays"] == 5  # type: ignore[index]
    code, report = run_json(capsys, ["--db", db_path, "--json", "quote", "report"])
    assert code == 0
    assert report["quotes_total"] == 1  # type: ignore[index]
    assert report["by_status"]["draft"] == 1  # type: ignore[index]
    assert report["conversion_rate_percent"] is None  # type: ignore[index]


def test_quote_from_design_bad_sku_map_exit_2(capsys, db_path: str) -> None:
    code = main(
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "from-design",
            "--customer-id",
            "1",
            "--valid-until",
            "2026-02-01",
            "--start",
            "2026-02-02",
            "--end",
            "2026-02-16",
            "--facade-length",
            "10",
            "--height",
            "6",
            "--sku-map",
            "boards",
        ]
    )
    assert code == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == ("quote_design_mapping_invalid")


def test_metrics_cli_json_and_text(capsys, db_path: str) -> None:
    priced_cli_quote(capsys, db_path)
    code, metrics = run_json(
        capsys, ["--db", db_path, "--json", "metrics", "--as-of", "2026-01-20"]
    )
    assert code == 0
    assert metrics["as_of"] == "2026-01-20"  # type: ignore[index]
    assert metrics["schema_version"] >= 11  # type: ignore[index]
    assert metrics["quotes"]["by_status"]["draft"] == 1  # type: ignore[index]
    assert metrics["stock"]["component_lines"] == 1  # type: ignore[index]
    assert metrics["audit"]["total_events"] > 0  # type: ignore[index]
    assert main(["--db", db_path, "metrics", "--as-of", "2026-01-20"]) == 0
    out = capsys.readouterr().out
    assert "hires:" in out
    assert "utilisation_percent" in out


def test_metrics_cli_missing_database_exit_2(capsys, tmp_path) -> None:
    code = main(["--db", str(tmp_path / "absent.db"), "--json", "metrics"])
    assert code == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "database_missing"


def test_quote_show_text_and_remove_line_cli(capsys, db_path: str) -> None:
    priced_cli_quote(capsys, db_path)
    assert main(["--db", db_path, "quote", "show", "1"]) == 0
    out = capsys.readouterr().out
    assert "reference=Q-000001" in out
    assert "line id=1" in out
    assert "sku=BOARD-225" in out
    code, quote = run_json(
        capsys, ["--db", db_path, "--actor", "sam", "--json", "quote", "remove-line", "1", "1"]
    )
    assert code == 0
    assert quote["lines"] == []  # type: ignore[index]
    assert quote["subtotal_cents"] == 0  # type: ignore[index]


def test_quote_expire_single_and_unknown_quote_cli(capsys, db_path: str) -> None:
    priced_cli_quote(capsys, db_path)
    code, quote = run_json(
        capsys,
        [
            "--db",
            db_path,
            "--actor",
            "sam",
            "--json",
            "quote",
            "expire",
            "1",
            "--date",
            "2026-02-02",
        ],
    )
    assert (code, quote["status"]) == (0, "expired")  # type: ignore[index]
    code = main(["--db", db_path, "--json", "quote", "show", "999"])
    assert code == 1
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "quote_not_found"


def test_design_takeoff_warnings_in_text(capsys, tmp_path) -> None:
    code = main(
        [
            "--db",
            str(tmp_path / "absent.db"),
            "design",
            "takeoff",
            "--facade-length",
            "10.5",
            "--height",
            "6.5",
            "--boarded-lifts",
            "2",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "warnings=" in out
    assert "actual bay length" in out
