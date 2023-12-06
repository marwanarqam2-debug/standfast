"""Doctor checks for intake, KPI and report-builder records."""

from __future__ import annotations

from datetime import date, timedelta

from tests.test_intake import import_json, order, seed

from standfast.doctor import doctor_report
from standfast.kpi import capture_snapshot
from standfast.report_builder import create_definition
from standfast.store import Database

NEW_CHECKS = {
    "intake_accepted_links_match_kind",
    "intake_pending_not_stale",
    "kpi_snapshots_have_values",
    "kpi_ratios_have_denominators",
    "report_definitions_versioned",
}


def problems(db: Database) -> set[str]:
    report = doctor_report(db)
    return {c["name"] for c in report["checks"] if c["status"] == "problem"}


def test_doctor_round19_clean(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    import_json(db, actor, [order("EDI-1", customer_id)])
    capture_snapshot(db, actor=actor, as_of=date(2026, 2, 1))
    create_definition(
        db, actor=actor, name="customers", spec={"entity": "customers", "columns": ["name"]}
    )
    report = doctor_report(db)
    names = {check["name"] for check in report["checks"]}
    assert names >= NEW_CHECKS
    assert not (NEW_CHECKS & problems(db))


def test_doctor_round19_flags_corruption(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    import_json(db, actor, [order("EDI-1", customer_id)])
    capture_snapshot(db, actor=actor, as_of=date(2026, 2, 1))
    definition = create_definition(
        db, actor=actor, name="customers", spec={"entity": "customers", "columns": ["name"]}
    )
    stale = (date.today() - timedelta(days=40)).isoformat()
    with db.transaction() as conn:
        conn.execute(
            "UPDATE intake_orders SET created_at = ? WHERE idempotency_key = 'EDI-1'",
            (stale + "T00:00:00+00:00",),
        )
        conn.execute(
            "UPDATE kpi_snapshot_values SET value = 5000"
            " WHERE kpi_key = 'collection_bp' AND denominator = 0"
        )
        conn.execute(
            "UPDATE report_definitions SET version = 9 WHERE id = ?",
            (int(definition["id"]),),
        )
    flagged = problems(db)
    assert "intake_pending_not_stale" in flagged
    assert "kpi_ratios_have_denominators" in flagged
    assert "report_definitions_versioned" in flagged
