"""Hire profitability: full cost stack, distribution, roll-ups."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.errors import NotFoundError, ValidationError
from standfast.hire_profitability import (
    customer_profitability,
    hire_profitability,
    loss_making_hires,
    margin_distribution,
)
from standfast.store import Database

NOW = "2026-01-01T00:00:00+00:00"


def _seed_loss_making(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
        conn.execute(
            "INSERT INTO components (sku, name, category, stock_total, created_at)"
            " VALUES ('TUBE-1', 'Tube', 'tube', 100, ?)",
            (NOW,),
        )
        # 2026-04-06..2026-04-20 = 2 chargeable weeks, 10 at 500c.
        conn.execute(
            "INSERT INTO hires (reference, customer_id, status, start_date,"
            " expected_end_date, created_by, created_at)"
            " VALUES ('HIRE-1', 1, 'on_hire', '2026-04-06', '2026-04-20', 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO hire_lines (hire_id, component_id, quantity, weekly_rate_cents)"
            " VALUES (1, 1, 10, 500)"
        )
        conn.execute(
            "INSERT INTO jobs (reference, kind, hire_id, scheduled_date, start_time,"
            " end_time, status, created_by, created_at)"
            " VALUES ('JOB-1', 'erect', 1, '2026-04-06', '08:00', '16:00',"
            " 'completed', 'sam', ?)",
            (NOW,),
        )
        conn.execute("INSERT INTO crews (name, created_at) VALUES ('Alpha', ?)", (NOW,))
        conn.execute(
            "INSERT INTO crew_members (crew_id, name, created_at) VALUES (1, 'Jo', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO timesheets (member_id, week_start, status, created_by,"
            " created_at, submitted_by, approved_by)"
            " VALUES (1, '2026-04-06', 'approved', 'sam', ?, 'jo', 'sam')",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO timesheet_entries (timesheet_id, entry_date, job_id, minutes,"
            " rate_cents_snapshot, overtime_multiplier_bp_snapshot, cost_cents,"
            " created_at) VALUES (1, '2026-04-06', 1, 480, 2000, 15000, 16000, ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO deliveries (reference, kind, hire_id, scheduled_date,"
            " window_start, window_end, status, base_rate_cents, charge_cents,"
            " received_by, delivered_at, created_by, created_at)"
            " VALUES ('DEL-1', 'delivery', 1, '2026-04-06', '08:00', '10:00',"
            " 'delivered', 4500, 4500, 'Pat', '2026-04-06T09:00:00Z', 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO repair_orders (reference, component_id, quantity, source,"
            " source_hire_id, fault_description, status, labour_cost_cents,"
            " total_cost_cents, raised_on, completed_on, created_by, created_at)"
            " VALUES ('REP-1', 1, 2, 'hire', 1, 'bent', 'completed', 3000, 3000,"
            " '2026-04-15', '2026-04-16', 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO waiver_products (code, name, rate_bp, created_by, created_at)"
            " VALUES ('STD', 'Standard', 1000, 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO hire_waivers (reference, hire_id, product_id, rate_bp,"
            " excess_cents, hire_value_cents, premium_cents, attached_by,"
            " attached_on, created_at)"
            " VALUES ('WVR-1', 1, 1, 1000, 0, 10000, 1000, 'sam', '2026-04-06', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO waiver_claims (reference, hire_waiver_id, claim_on,"
            " damage_cents, excess_applied_cents, offset_cents, customer_pays_cents,"
            " description, recorded_by, created_at)"
            " VALUES ('WCL-1', 1, '2026-04-15', 2500, 0, 2500, 0, 'bent tubes',"
            " 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO assets (reference, kind, name, component_id, quantity,"
            " acquired_on, cost_cents, life_months, created_by, created_at)"
            " VALUES ('AST-1', 'component_batch', 'Tube batch', 1, 20, '2026-01-01',"
            " 720000, 60, 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO depreciation_entries (asset_id, period_month, amount_cents,"
            " book_value_cents, created_by, created_at)"
            " VALUES (1, '2026-04', 12000, 700000, 'sam', ?)",
            (NOW,),
        )


def _seed_profitable(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Beta', ?)", (NOW,))
        conn.execute(
            "INSERT INTO hires (reference, customer_id, status, start_date,"
            " expected_end_date, created_by, created_at)"
            " VALUES ('HIRE-2', 2, 'closed', '2026-05-04', '2026-05-18', 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO hire_lines (hire_id, component_id, quantity, weekly_rate_cents)"
            " VALUES (2, 1, 10, 5000)"
        )


def test_full_cost_stack_exact(db: Database) -> None:
    _seed_loss_making(db)
    report = hire_profitability(db, 1)
    assert report["revenue_cents"] == 10_000
    assert report["revenue_basis"] == "hire_lines_estimate"
    elements = {row["element"]: row["cost_cents"] for row in report["elements"]}
    assert elements == {
        "labour": 16_000,
        "transport": 4_500,
        "cross_hire": 0,
        "subcontract": 0,
        "damage": 3_000,
        # offsets 2500 - premium 1000
        "waiver_net": 1_500,
        # 12000 * 15/30 days * 10/20 quantity
        "depreciation": 3_000,
    }
    assert report["total_cost_cents"] == 28_000
    assert report["margin_cents"] == -18_000
    assert report["margin_bp"] == -18_000
    assert report["loss_making"] is True
    assert report["largest_cost_element"] == "labour"
    assert "prorated" in report["depreciation_method"]


def test_waiver_profit_is_negative_cost(db: Database) -> None:
    _seed_loss_making(db)
    with db.transaction() as conn:
        conn.execute("DELETE FROM waiver_claims")
    report = hire_profitability(db, 1)
    elements = {row["element"]: row["cost_cents"] for row in report["elements"]}
    assert elements["waiver_net"] == -1_000
    assert report["waiver_premium_cents"] == 1_000
    assert report["waiver_offset_cents"] == 0


def test_distribution_loss_and_customer_rollup(db: Database) -> None:
    _seed_loss_making(db)
    _seed_profitable(db)
    distribution = margin_distribution(db)
    assert distribution["hire_count"] == 2
    assert distribution["loss_making_count"] == 1
    assert distribution["no_revenue_count"] == 0
    buckets = {row["bucket"]: row["hires"] for row in distribution["buckets"]}
    assert buckets["below_-5000bp"] == 1
    assert buckets["5000bp_and_above"] == 1
    # margins -18000 and +100000 (2 weeks * 10 * 5000, no costs in May;
    # April depreciation does not overlap)
    assert distribution["total_margin_cents"] == 82_000
    assert distribution["median_margin_cents"] == 41_000

    losses = loss_making_hires(db)
    assert losses["loss_making_count"] == 1
    assert losses["total_loss_cents"] == -18_000
    assert losses["hires"][0]["largest_cost_element"] == "labour"

    customers = customer_profitability(db)
    assert customers["customer_count"] == 2
    assert customers["customers"][0]["customer_name"] == "Acme"
    assert customers["customers"][0]["margin_cents"] == -18_000
    assert customers["customers"][1]["margin_bp"] == 10_000


def test_period_filter_and_refusals(db: Database) -> None:
    _seed_loss_making(db)
    _seed_profitable(db)
    april = margin_distribution(db, date_from=date(2026, 4, 1), date_to=date(2026, 4, 30))
    assert april["hire_count"] == 1
    with pytest.raises(ValidationError):
        margin_distribution(db, date_from=date(2026, 5, 1), date_to=date(2026, 4, 1))
    with pytest.raises(ValidationError):
        loss_making_hires(db, limit=0)
    with pytest.raises(NotFoundError):
        hire_profitability(db, 99)


def test_empty_distribution(db: Database) -> None:
    distribution = margin_distribution(db)
    assert distribution["hire_count"] == 0
    assert distribution["median_margin_cents"] is None
    assert all(row["hires"] == 0 for row in distribution["buckets"])
