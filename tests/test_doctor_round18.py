"""Doctor checks for hire-purchase, waste and gate records."""

from __future__ import annotations

from tests.test_hp_lifecycle import active

from standfast.doctor import doctor_report
from standfast.store import Database


def test_doctor_clean_with_round18_data(db: Database) -> None:
    active(db)
    report = doctor_report(db)
    names = {check["name"] for check in report["checks"]}
    assert {
        "hp_schedule_sums_to_payable",
        "hp_payments_within_schedule",
        "hp_committed_within_stock",
        "hazardous_waste_has_evidence",
        "gate_movements_not_stale",
    } <= names
    assert report["problems"] == 0


def test_doctor_flags_stale_gate_movement(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO yards (name, created_at) VALUES ('North', '2026-01-01T00:00:00+00:00')"
        )
        conn.execute(
            "INSERT INTO gate_movements (yard_id, kind, subject_name, entered_at,"
            " created_by, created_at) VALUES (1, 'vehicle', 'SF-1',"
            " '2020-01-01T08:00', 'sam', '2020-01-01T08:00:00+00:00')"
        )
    report = doctor_report(db)
    stale = next(c for c in report["checks"] if c["name"] == "gate_movements_not_stale")
    assert stale["problems"] == 1
    assert report["exit_code"] == 1
