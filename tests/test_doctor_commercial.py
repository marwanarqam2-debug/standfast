"""Doctor: budget/tender cross-row integrity checks."""

from __future__ import annotations

from datetime import date

from standfast.budgets import create_budget, set_allocation, set_budget_line
from standfast.catalogue import create_customer
from standfast.doctor import doctor_report
from standfast.store import Database
from standfast.tenders import create_tender
from standfast.yards import create_yard


def _problems(db: Database) -> set[str]:
    report = doctor_report(db)
    return {c["name"] for c in report["checks"] if c["status"] == "problem"}


def test_doctor_commercial_checks_clean_then_corrupt(db: Database, actor: str) -> None:
    budget = create_budget(db, actor=actor, name="FY27", start_month="2026-04", months=3)
    set_budget_line(
        db,
        actor=actor,
        budget_id=budget["id"],
        category="labour",
        month="2026-04",
        amount_cents=1000,
    )
    yard = create_yard(db, actor=actor, name="North")
    set_allocation(db, actor=actor, budget_id=budget["id"], yard_id=yard["id"], allocation_bp=6000)
    customer_id = int(create_customer(db, actor=actor, name="Acme")["id"])
    create_tender(
        db, actor=actor, customer_id=customer_id, title="Tower", deadline_date=date(2026, 5, 1)
    )
    assert _problems(db) == set()
    # Corrupt cross-row state the schema alone cannot prevent.
    with db.transaction() as conn:
        conn.execute(
            "UPDATE budget_allocations SET allocation_bp = 10000 WHERE budget_id = ?",
            (budget["id"],),
        )
        conn.execute("INSERT INTO yards (name, created_at) VALUES ('South', 'now')")
        south_id = conn.execute("SELECT MAX(id) FROM yards").fetchone()[0]
        conn.execute(
            "INSERT INTO budget_allocations (budget_id, yard_id, allocation_bp) VALUES (?, ?, 1)",
            (budget["id"], south_id),
        )
        conn.execute(
            "INSERT INTO budget_lines (budget_id, category, month, amount_cents,"
            " created_by, created_at) VALUES (?, 'fuel', '2027-01', 5, 'sam', 'now')",
            (budget["id"],),
        )
        conn.execute("UPDATE budgets SET status = 'active', activated_by = 'sam'")
    problems = _problems(db)
    assert "budget_allocations_within_100_percent" in problems
    assert "budget_lines_within_period" in problems
