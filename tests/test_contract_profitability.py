"""Contract profitability, renewal inputs and cohorts."""

from __future__ import annotations

from datetime import date

import pytest

from standfast.contract_profitability import (
    contract_cohorts,
    contract_profitability,
    contract_profitability_list,
    renewal_inputs,
)
from standfast.errors import NotFoundError, ValidationError
from standfast.store import Database

NOW = "2026-01-01T00:00:00+00:00"


def _seed(db: Database) -> None:
    """One active contract, two hires, one frozen rebate accrual.

    Hire 1: 10 units x 500c x 2 weeks = 10,000c revenue, no costs.
    Hire 2: 10 units x 100c x 1 week = 1,000c revenue.
    Draft hire 3 must not count. Rebate accrued 550c for 2026.
    """
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
        conn.execute(
            "INSERT INTO components (sku, name, category, stock_total, created_at)"
            " VALUES ('TUBE-1', 'Tube', 'tube', 100, ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO contracts (reference, customer_id, title, starts_on,"
            " ends_on, status, committed_min_spend_cents, activated_at, created_by, created_at)"
            " VALUES ('FC-000001', 1, 'Acme framework', '2026-01-01',"
            " '2026-12-31', 'active', 100000, ?, 'sam', ?)",
            (NOW, NOW),
        )
        conn.execute(
            "INSERT INTO contract_rebate_tiers (contract_id, threshold_cents,"
            " rebate_basis_points, created_by, created_at)"
            " VALUES (1, 0, 500, 'sam', ?)",
            (NOW,),
        )
        for hire_id, status, start, end, rate in (
            (1, "closed", "2026-02-02", "2026-02-16", 500),
            (2, "closed", "2026-03-02", "2026-03-09", 100),
            (3, "draft", "2026-04-06", "2026-04-13", 999),
        ):
            conn.execute(
                "INSERT INTO hires (id, reference, customer_id, contract_id, status,"
                " start_date, expected_end_date, created_by, created_at)"
                " VALUES (?, ?, 1, 1, ?, ?, ?, 'sam', ?)",
                (hire_id, f"HIRE-{hire_id}", status, start, end, NOW),
            )
            conn.execute(
                "INSERT INTO hire_lines (hire_id, component_id, quantity,"
                " weekly_rate_cents) VALUES (?, 1, 10, ?)",
                (hire_id, rate),
            )
        conn.execute(
            "INSERT INTO contract_rebate_accruals (contract_id, period_start,"
            " period_end, spend_cents, tier_threshold_cents,"
            " rebate_basis_points, rebate_cents, status, created_by, created_at)"
            " VALUES (1, '2026-01-01', '2026-12-31', 11000, 0, 500, 550,"
            " 'accrued', 'sam', ?)",
            (NOW,),
        )


def test_contract_profitability_exact(db: Database) -> None:
    _seed(db)
    result = contract_profitability(db, contract_id=1)
    assert result["hire_count"] == 2
    assert result["revenue_cents"] == 11_000
    assert result["hire_cost_cents"] == 0
    assert result["rebate_accrued_cents"] == 550
    assert result["rebate_accrual_count"] == 1
    assert result["total_cost_cents"] == 550
    assert result["margin_cents"] == 10_450
    assert result["margin_bp"] == 9500
    assert "frozen accruals" in result["allocation"]
    elements = {item["element"]: item["cost_cents"] for item in result["elements"]}
    assert elements["damage"] == 0
    assert elements["waiver_net"] == 0


def test_contract_profitability_window(db: Database) -> None:
    _seed(db)
    result = contract_profitability(
        db, contract_id=1, period_start=date(2026, 3, 1), period_end=date(2026, 3, 31)
    )
    assert result["hire_count"] == 1
    assert result["revenue_cents"] == 1_000
    # the accrual period is not inside the window: not counted
    assert result["rebate_accrued_cents"] == 0
    assert result["margin_cents"] == 1_000
    with pytest.raises(ValidationError):
        contract_profitability(
            db, contract_id=1, period_start=date(2026, 3, 31), period_end=date(2026, 3, 1)
        )
    with pytest.raises(NotFoundError):
        contract_profitability(db, contract_id=99)


def test_contract_profitability_list(db: Database) -> None:
    _seed(db)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO contracts (reference, customer_id, title, starts_on,"
            " ends_on, status, created_by, created_at)"
            " VALUES ('FC-000002', 1, 'Empty', '2026-01-01', '2026-12-31',"
            " 'draft', 'sam', ?)",
            (NOW,),
        )
    listing = contract_profitability_list(db)
    assert listing["contract_count"] == 2
    # worst margin first: the empty contract at zero
    assert listing["contracts"][0]["reference"] == "FC-000002"
    assert listing["contracts"][0]["margin_bp"] is None
    assert listing["total_margin_cents"] == 10_450
    with pytest.raises(ValidationError):
        contract_profitability_list(db, period_start=date(2026, 1, 1))


def test_renewal_inputs_renew(db: Database) -> None:
    _seed(db)
    result = renewal_inputs(db, contract_id=1, as_of=date(2026, 6, 1))
    assert result["margin_bp"] == 9500
    assert result["days_to_expiry"] == (date(2026, 12, 31) - date(2026, 6, 1)).days
    # margin clears the threshold but spend pace is behind the
    # 100,000c commitment, so the recommendation is renegotiate
    assert result["commitment_pace"] == "behind"
    assert result["recommendation"] == "renegotiate"
    assert any("behind commitment pace" in reason for reason in result["reasons"])
    assert result["thresholds"]["renew_margin_bp"] == 1500


def test_renewal_inputs_insufficient_data(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
        conn.execute(
            "INSERT INTO contracts (reference, customer_id, title, starts_on,"
            " ends_on, status, activated_at, created_by, created_at)"
            " VALUES ('FC-000001', 1, 'Empty', '2026-01-01', '2026-12-31',"
            " 'active', ?, 'sam', ?)",
            (NOW, NOW),
        )
    result = renewal_inputs(db, contract_id=1, as_of=date(2026, 12, 1))
    assert result["recommendation"] == "insufficient_data"
    assert result["margin_bp"] is None
    assert any("decide now" in reason for reason in result["reasons"])


def test_contract_cohorts(db: Database) -> None:
    _seed(db)
    by_status = contract_cohorts(db, cohort="status", as_of=date(2026, 6, 1))
    assert by_status["cohort_count"] == 1
    group = by_status["cohorts"][0]
    assert group["cohort"] == "active"
    assert group["contracts"] == 1
    assert group["hires"] == 2
    assert group["margin_cents"] == 10_450
    assert group["margin_bp"] == 9500
    by_year = contract_cohorts(db, cohort="start_year", as_of=date(2026, 6, 1))
    assert by_year["cohorts"][0]["cohort"] == "2026"
    by_customer = contract_cohorts(db, cohort="customer", as_of=date(2026, 6, 1))
    assert by_customer["cohorts"][0]["cohort"] == "Acme"
    with pytest.raises(ValidationError):
        contract_cohorts(db, cohort="region", as_of=date(2026, 6, 1))
