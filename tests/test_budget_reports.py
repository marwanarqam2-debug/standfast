"""Budget variance/forecast/allocation arithmetic against seeded actuals."""

from __future__ import annotations

from datetime import date

from standfast.budget_reports import allocation_report, forecast_report, variance_report
from standfast.budgets import create_budget, set_allocation, set_budget_line
from standfast.store import Database
from standfast.yards import create_yard

NOW = "2026-01-01T00:00:00+00:00"


def _seed_actuals(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
        # Issued invoice April subtotal 100_000, draft ignored, credit note May 5_000.
        conn.execute(
            "INSERT INTO invoices (reference, customer_id, status, issued_on, due_on,"
            " subtotal_cents, total_cents, created_by, created_at)"
            " VALUES ('INV-1', 1, 'issued', '2026-04-10', '2026-05-10',"
            " 100000, 100000, 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO invoices (reference, customer_id, status, subtotal_cents,"
            " total_cents, created_by, created_at)"
            " VALUES ('INV-2', 1, 'draft', 999999, 999999, 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO credit_notes (reference, invoice_id, issued_on, amount_cents, reason,"
            " created_by, created_at) VALUES ('CN-1', 1, '2026-05-02', 5000, 'goodwill', 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO vehicles (registration, created_at) VALUES ('AB12 CDE', ?)", (NOW,)
        )
        conn.execute(
            "INSERT INTO fuel_logs (vehicle_id, logged_on, odometer_km, litres_millilitres,"
            " cost_cents, created_by, created_at) VALUES (1, '2026-04-15', 1000, 50000, 7000,"
            " 'sam', ?)",
            (NOW,),
        )
        conn.execute("INSERT INTO crews (name, created_at) VALUES ('Alpha', ?)", (NOW,))
        conn.execute(
            "INSERT INTO crew_members (crew_id, name, created_at) VALUES (1, 'Jo', ?)", (NOW,)
        )
        # Approved timesheet (Monday 2026-04-06) counts; draft does not.
        conn.execute(
            "INSERT INTO timesheets (member_id, week_start, status, created_by, created_at,"
            " submitted_by, approved_by) VALUES (1, '2026-04-06', 'approved',"
            " 'sam', ?, 'jo', 'sam')",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO timesheet_entries (timesheet_id, entry_date, minutes,"
            " rate_cents_snapshot, overtime_multiplier_bp_snapshot,"
            " cost_cents, created_at)"
            " VALUES (1, '2026-04-07', 480, 2000, 15000, 16000, ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO timesheets (member_id, week_start, status, created_by, created_at)"
            " VALUES (1, '2026-04-13', 'draft', 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO timesheet_entries (timesheet_id, entry_date, minutes,"
            " rate_cents_snapshot, overtime_multiplier_bp_snapshot,"
            " cost_cents, created_at)"
            " VALUES (2, '2026-04-14', 480, 2000, 15000, 777777, ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO components (sku, name, category, created_at)"
            " VALUES ('TUBE-1', 'Tube', 'tube', ?)",
            (NOW,),
        )
        # Cross-hire 10 units x 700c/week, 2026-04-22..2026-05-06 = 2 weeks,
        # period cost 14_000 over 14 days: April 9 days, May 5 days.
        conn.execute(
            "INSERT INTO cross_hire_orders (reference, supplier_name, component_id, quantity,"
            " received_quantity, weekly_rate_cents, period_from, period_to, status,"
            " created_by, created_at) VALUES ('XH-1', 'Rival Hire', 1, 10, 10, 700,"
            " '2026-04-22', '2026-05-06', 'received', 'sam', ?)",
            (NOW,),
        )


def _budget(db: Database, actor: str) -> int:
    budget = create_budget(db, actor=actor, name="FY27", start_month="2026-04", months=3)
    budget_id = int(budget["id"])
    for category, month, amount in [
        ("hire_revenue", "2026-04", 90_000),
        ("hire_revenue", "2026-05", 90_000),
        ("hire_revenue", "2026-06", 90_000),
        ("labour", "2026-04", 20_000),
        ("fuel", "2026-04", 5_000),
        ("other_cost", "2026-04", 3_000),
    ]:
        set_budget_line(
            db,
            actor=actor,
            budget_id=budget_id,
            category=category,
            month=month,
            amount_cents=amount,
        )
    return budget_id


def test_variance_exact(db: Database, actor: str) -> None:
    _seed_actuals(db)
    report = variance_report(db, _budget(db, actor))
    rows = {(row["category"], row["month"]): row for row in report["rows"]}
    april_rev = rows[("hire_revenue", "2026-04")]
    assert april_rev["actual_cents"] == 100_000
    assert april_rev["variance_cents"] == 10_000
    assert april_rev["variance_bp"] == 1111  # 10000/90000 half-up
    assert april_rev["favourable"] is True
    may_rev = rows[("hire_revenue", "2026-05")]
    assert may_rev["actual_cents"] == -5_000  # credit note month
    assert may_rev["favourable"] is False
    assert rows[("labour", "2026-04")]["actual_cents"] == 16_000
    assert rows[("labour", "2026-04")]["favourable"] is True  # under cost budget
    assert rows[("fuel", "2026-04")]["actual_cents"] == 7_000
    assert rows[("fuel", "2026-04")]["favourable"] is False
    # Cross-hire spread by overlapping days: 14000 * 9/14 and * 5/14.
    assert rows[("cross_hire", "2026-04")]["actual_cents"] == 9_000
    assert rows[("cross_hire", "2026-05")]["actual_cents"] == 5_000
    other = rows[("other_cost", "2026-04")]
    assert other["actual_cents"] is None and other["actual_measured"] is False
    assert other["variance_cents"] is None and other["favourable"] is None
    assert report["totals"]["revenue"] == {
        "budget_cents": 270_000,
        "actual_cents": 95_000,
        "variance_cents": -175_000,
    }
    assert report["budget_surplus_cents"] == 270_000 - 28_000


def test_forecast_rolling_and_run_rate(db: Database, actor: str) -> None:
    _seed_actuals(db)
    budget_id = _budget(db, actor)
    report = forecast_report(db, budget_id, as_of=date(2026, 4, 20))
    assert report["elapsed_months"] == ["2026-04"]
    assert report["remaining_months"] == ["2026-05", "2026-06"]
    rows = {row["category"]: row for row in report["rows"]}
    rev = rows["hire_revenue"]
    assert rev["actual_elapsed_cents"] == 100_000
    assert rev["forecast_cents"] == 100_000 + 180_000
    assert rev["run_rate_forecast_cents"] == 300_000
    before = forecast_report(db, budget_id, as_of=date(2026, 3, 1))
    assert before["elapsed_months"] == []
    assert {row["category"]: row for row in before["rows"]}["hire_revenue"][
        "run_rate_forecast_cents"
    ] is None


def test_allocation_exact_cents(db: Database, actor: str) -> None:
    budget_id = _budget(db, actor)
    north = create_yard(db, actor=actor, name="North")
    south = create_yard(db, actor=actor, name="South")
    set_allocation(
        db, actor=actor, budget_id=budget_id, yard_id=int(north["id"]), allocation_bp=3333
    )
    set_allocation(
        db, actor=actor, budget_id=budget_id, yard_id=int(south["id"]), allocation_bp=6667
    )
    report = allocation_report(db, budget_id)
    assert report["allocated_bp"] == 10_000
    shares = {row["yard_name"]: row for row in report["rows"]}
    # Revenue total 270_000: exact thirds, no remainder games.
    assert shares["North"]["revenue_cents"] == 89_991
    assert shares["South"]["revenue_cents"] == 180_009
    assert report["totals"]["unallocated_revenue_cents"] == 0
    cost_total = sum(row["cost_cents"] for row in report["rows"])
    assert cost_total == 28_000
    assert report["totals"]["unallocated_cost_cents"] == 0


def test_allocation_partial_reports_unallocated(db: Database, actor: str) -> None:
    budget_id = _budget(db, actor)
    north = create_yard(db, actor=actor, name="North")
    set_allocation(
        db, actor=actor, budget_id=budget_id, yard_id=int(north["id"]), allocation_bp=2500
    )
    report = allocation_report(db, budget_id)
    assert report["rows"][0]["revenue_cents"] == 67_500
    assert report["totals"]["unallocated_revenue_cents"] == 202_500
