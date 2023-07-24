"""Job costing: estimate vs actual elements, margin arithmetic."""

from __future__ import annotations

import pytest

from standfast.errors import NotFoundError, ValidationError
from standfast.job_costing import hire_costing, job_costing, margin_report, set_cost_estimate
from standfast.store import Database

NOW = "2026-01-01T00:00:00+00:00"


def _seed(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
        conn.execute(
            "INSERT INTO components (sku, name, category, created_at)"
            " VALUES ('TUBE-1', 'Tube', 'tube', ?)",
            (NOW,),
        )
        # Hire 2026-04-06..2026-04-20 = 2 weeks, 10 tubes at 500c/week.
        conn.execute(
            "INSERT INTO hires (reference, customer_id, status, start_date, expected_end_date,"
            " created_by, created_at) VALUES ('HIRE-1', 1, 'on_hire', '2026-04-06',"
            " '2026-04-20', 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO hire_lines (hire_id, component_id, quantity, weekly_rate_cents)"
            " VALUES (1, 1, 10, 500)"
        )
        conn.execute(
            "INSERT INTO jobs (reference, kind, hire_id, scheduled_date, start_time, end_time,"
            " status, created_by, created_at) VALUES ('JOB-1', 'erect', 1, '2026-04-06',"
            " '08:00', '16:00', 'completed', 'sam', ?)",
            (NOW,),
        )
        conn.execute("INSERT INTO crews (name, created_at) VALUES ('Alpha', ?)", (NOW,))
        conn.execute(
            "INSERT INTO crew_members (crew_id, name, created_at) VALUES (1, 'Jo', ?)", (NOW,)
        )
        conn.execute(
            "INSERT INTO timesheets (member_id, week_start, status, created_by, created_at,"
            " submitted_by, approved_by) VALUES (1, '2026-04-06', 'approved', 'sam', ?,"
            " 'jo', 'sam')",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO timesheet_entries (timesheet_id, entry_date, job_id, minutes,"
            " rate_cents_snapshot, overtime_multiplier_bp_snapshot, cost_cents, created_at)"
            " VALUES (1, '2026-04-06', 1, 480, 2000, 15000, 16000, ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO deliveries (reference, kind, hire_id, scheduled_date, window_start,"
            " window_end, status, base_rate_cents, charge_cents, received_by,"
            " delivered_at, created_by, created_at)"
            " VALUES ('DEL-1', 'delivery', 1, '2026-04-06', '08:00', '10:00', 'delivered',"
            " 4500, 4500, 'Pat', '2026-04-06T09:00:00Z', 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO repair_orders (reference, component_id, quantity, source,"
            " source_hire_id, fault_description, status, labour_cost_cents, total_cost_cents,"
            " raised_on,"
            " completed_on, created_by, created_at) VALUES ('REP-1', 1, 2, 'hire', 1,"
            " 'bent', 'completed', 3000, 3000, '2026-04-15', '2026-04-16', 'sam', ?)",
            (NOW,),
        )


def test_hire_costing_estimate_basis(db: Database, actor: str) -> None:
    _seed(db)
    set_cost_estimate(db, actor=actor, hire_id=1, labour_cents=12_000, transport_cents=4_000)
    report = hire_costing(db, 1)
    assert report["revenue_basis"] == "hire_lines_estimate"
    assert report["revenue_cents"] == 10 * 500 * 2
    elements = {row["element"]: row for row in report["elements"]}
    assert elements["labour"]["actual_cents"] == 16_000
    assert elements["labour"]["variance_cents"] == 4_000
    assert elements["transport"]["actual_cents"] == 4_500
    assert elements["damage"]["actual_cents"] == 3_000
    assert report["estimated_total_cents"] == 16_000
    assert report["actual_total_cents"] == 23_500
    assert report["margin_cents"] == 10_000 - 23_500
    assert report["margin_bp"] == -13_500


def test_hire_costing_invoice_basis(db: Database, actor: str) -> None:
    _seed(db)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO invoices (reference, customer_id, hire_id, status, issued_on, due_on,"
            " subtotal_cents, total_cents, created_by, created_at)"
            " VALUES ('INV-1', 1, 1, 'issued', '2026-04-21', '2026-05-21', 40000, 40000,"
            " 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO credit_notes (reference, invoice_id, issued_on, amount_cents, reason,"
            " created_by, created_at) VALUES ('CN-1', 1, '2026-04-25', 2500, 'goodwill',"
            " 'sam', ?)",
            (NOW,),
        )
    report = hire_costing(db, 1)
    assert report["revenue_basis"] == "invoice"
    assert report["revenue_cents"] == 37_500
    assert report["estimate_recorded"] is False
    assert report["margin_cents"] == 37_500 - 23_500


def test_job_costing_and_estimate_upsert(db: Database, actor: str) -> None:
    _seed(db)
    first = set_cost_estimate(db, actor=actor, job_id=1, labour_cents=10_000)
    second = set_cost_estimate(db, actor=actor, job_id=1, labour_cents=11_000, other_cents=500)
    assert first["id"] == second["id"]
    assert second["total_cents"] == 11_500
    report = job_costing(db, 1)
    assert report["actual_total_cents"] == 16_000  # labour only; delivery is hire-linked
    assert report["variance_cents"] == 4_500


def test_estimate_validation(db: Database, actor: str) -> None:
    _seed(db)
    with pytest.raises(ValidationError):
        set_cost_estimate(db, actor=actor)
    with pytest.raises(ValidationError):
        set_cost_estimate(db, actor=actor, hire_id=1, job_id=1)
    with pytest.raises(NotFoundError):
        set_cost_estimate(db, actor=actor, hire_id=999)
    with pytest.raises(NotFoundError):
        hire_costing(db, 999)
    with pytest.raises(NotFoundError):
        job_costing(db, 999)


def test_margin_report(db: Database, actor: str) -> None:
    _seed(db)
    report = margin_report(db)
    assert report["hire_count"] == 1
    assert report["total_margin_cents"] == -13_500
    with pytest.raises(ValidationError):
        margin_report(db, limit=0)
