"""KPI and report-builder edge cases beyond the happy paths."""

from __future__ import annotations

from datetime import date

import pytest
from tests.test_intake import seed

from standfast.catalogue import create_customer
from standfast.errors import ValidationError
from standfast.kpi import capture_snapshot, kpi_definition, list_snapshots
from standfast.kpi_reports import kpi_alerts, kpi_trend
from standfast.report_builder import create_definition, validate_spec
from standfast.report_run import render_text, run_definition
from standfast.store import Database


def test_kpi_definition_case_insensitive_and_unknown(db: Database) -> None:
    assert kpi_definition(" Units_Out ").key == "units_out"
    with pytest.raises(Exception) as exc:
        kpi_definition("bogus")
    assert getattr(exc.value, "code", "") == "kpi_unknown"


def test_list_snapshots_reversed_range_refused(db: Database, actor: str) -> None:
    capture_snapshot(db, actor=actor, as_of=date(2026, 1, 1))
    with pytest.raises(ValidationError):
        list_snapshots(db, from_date=date(2026, 2, 1), to_date=date(2026, 1, 1))
    with pytest.raises(ValidationError):
        kpi_trend(db, from_date=date(2026, 2, 1), to_date=date(2026, 1, 1))


def test_alerts_without_snapshot_refused(db: Database) -> None:
    with pytest.raises(Exception) as exc:
        kpi_alerts(db)
    assert getattr(exc.value, "code", "") == "kpi_snapshot_missing"


def test_trend_negative_delta_bp(db: Database, actor: str) -> None:
    seed(db, actor)
    capture_snapshot(db, actor=actor, as_of=date(2026, 1, 1))
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_total = 250 WHERE sku = 'TUBE-48'")
    capture_snapshot(db, actor=actor, as_of=date(2026, 1, 8))
    stock = kpi_trend(db, keys=["serviceable_stock"])["trends"][0]
    assert stock["delta"] == -250 and stock["delta_bp"] == -5000


def test_report_filter_ops(db: Database, actor: str) -> None:
    create_customer(db, actor=actor, name="Acme", credit_limit_cents=1000)
    create_customer(db, actor=actor, name="Beta", credit_limit_cents=2000)
    cases = [
        ({"column": "name", "op": "ne", "value": "Acme"}, ["Beta"]),
        ({"column": "credit_limit_cents", "op": "lt", "value": 2000}, ["Acme"]),
        ({"column": "credit_limit_cents", "op": "le", "value": 1000}, ["Acme"]),
        ({"column": "credit_limit_cents", "op": "gt", "value": 1000}, ["Beta"]),
        ({"column": "email", "op": "is_null"}, ["Acme", "Beta"]),
        ({"column": "name", "op": "not_null"}, ["Acme", "Beta"]),
        ({"column": "name", "op": "in", "value": ["Beta", "Gamma"]}, ["Beta"]),
    ]
    for index, (filter_spec, expected) in enumerate(cases):
        definition = create_definition(
            db,
            actor=actor,
            name=f"case {index}",
            spec={"entity": "customers", "columns": ["name"], "filters": [filter_spec]},
        )
        result = run_definition(db, actor=actor, definition_id=int(definition["id"]))
        assert [row["name"] for row in result["rows"]] == expected, filter_spec


def test_report_spec_more_refusals() -> None:
    with pytest.raises(ValidationError):
        validate_spec(
            {
                "entity": "customers",
                "columns": ["name"],
                "filters": [{"column": "name", "op": "eq", "value": "x"}] * 21,
            }
        )
    with pytest.raises(ValidationError):
        validate_spec(
            {
                "entity": "customers",
                "columns": ["name"],
                "filters": [{"column": "name", "op": "in", "value": list(range(101))}],
            }
        )
    with pytest.raises(ValidationError):
        validate_spec({"entity": "customers", "columns": ["name"], "group_by": "secret"})
    with pytest.raises(ValidationError):
        validate_spec({"entity": "customers", "columns": ["name"], "sort_by": "secret"})


def test_render_text_truncates_long_cells() -> None:
    content = render_text(["name"], [{"name": "x" * 60}, {"name": None}])
    lines = content.splitlines()
    assert "…" in lines[2] and len(lines[2]) == 40
    assert lines[3] == ""
