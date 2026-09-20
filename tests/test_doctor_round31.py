"""Doctor checks for approvals, data quality and rostering (84)."""

from __future__ import annotations

from standfast.doctor import doctor_report
from standfast.store import Database


def test_round31_checks_present_and_clean(db: Database) -> None:
    report = doctor_report(db)
    assert len(report["checks"]) == 101
    names = {check["name"] for check in report["checks"]}
    assert {
        "approval_chain_coherence",
        "approval_delegation_overlap",
        "data_quality_run_counts",
        "roster_coherence",
    } <= names
    assert all(c["status"] == "ok" for c in report["checks"])


def test_doctor_flags_incoherent_rows(db: Database, actor: str) -> None:
    from datetime import date

    from standfast.approvals import create_chain
    from standfast.catalogue import create_customer
    from standfast.data_quality import create_rule, run_rules

    customer = create_customer(db, actor=actor, name="Acme")
    chain = create_chain(
        db,
        actor=actor,
        subject_kind="credit_limit",
        subject_id=int(customer["id"]),
        title="Raise",
        steps=["role:manager"],
        requested_on=date(2026, 12, 27),
        expires_on=date(2027, 1, 10),
        amount_cents=500_000,
    )
    create_rule(
        db,
        actor=actor,
        code="customer-email",
        name="Email",
        check_kind="customer_missing_email",
    )
    run = run_rules(db, actor=actor, run_on=date(2026, 12, 27))
    with db.transaction() as conn:
        # Corrupt behind the services: approved chain, pending step;
        # run counts that disagree with stored violations.
        conn.execute(
            "UPDATE approval_chains SET status = 'approved',"
            " decided_on = '2026-12-28' WHERE id = ?",
            (int(chain["id"]),),
        )
        conn.execute(
            "UPDATE data_quality_runs SET violation_count = 99 WHERE id = ?",
            (int(run["id"]),),
        )
    checks = {c["name"]: c for c in doctor_report(db)["checks"]}
    assert checks["approval_chain_coherence"]["status"] == "problem"
    assert checks["data_quality_run_counts"]["status"] == "problem"
