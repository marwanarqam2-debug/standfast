"""Round 32 doctor checks: lifecycle and contract-link coherence."""

from __future__ import annotations

from tests.test_contract_profitability import NOW, _seed

from standfast.doctor import doctor_report
from standfast.store import Database


def _check(db: Database, name: str) -> dict:
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    return next(check for check in report["checks"] if check["name"] == name)


def test_doctor_round32_checks_pass_clean(db: Database) -> None:
    _seed(db)
    assert _check(db, "lifecycle_coherence")["status"] == "ok"
    assert _check(db, "contract_link_coherence")["status"] == "ok"


def test_doctor_detects_contract_customer_mismatch(db: Database) -> None:
    _seed(db)
    with db.transaction() as conn:
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Other', ?)", (NOW,))
        conn.execute("UPDATE hires SET customer_id = 2 WHERE id = 1")
    check = _check(db, "contract_link_coherence")
    assert check["status"] == "problem"
    assert "1 contract-linked" in check["detail"]


def test_doctor_detects_lifecycle_incoherence(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO components (sku, name, category, stock_total, created_at)"
            " VALUES ('TUBE-1', 'Tube', 'tube', 10, ?)",
            (NOW,),
        )
        # Direct insert bypasses the service guard: retired more
        # than was ever acquired, which doctor must catch.
        conn.execute(
            "INSERT INTO component_lifecycle_events (component_id, kind, quantity,"
            " occurred_on, created_by, created_at)"
            " VALUES (1, 'retired', 5, '2026-01-01', 'sam', ?)",
            (NOW,),
        )
    check = _check(db, "lifecycle_coherence")
    assert check["status"] == "problem"
