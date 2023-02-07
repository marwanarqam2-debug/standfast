"""Doctor deep checks and audit filters."""

from __future__ import annotations

import json

from standfast.analytics.core import audit_trail
from standfast.catalogue import create_component, create_customer
from standfast.cli import main
from standfast.designs import save_design
from standfast.doctor import doctor_report
from standfast.store import Database


def test_doctor_clean_database(db: Database, actor: str) -> None:
    create_customer(db, actor=actor, name="Acme")
    save_design(
        db,
        actor=actor,
        name="Atrium",
        kind="birdcage",
        spec={"length_m": "6", "width_m": "4", "height_m": "6"},
    )
    report = doctor_report(db)
    assert report["status"] == "ok"
    assert report["exit_code"] == 0
    assert report["problems"] == 0
    assert {check["name"] for check in report["checks"]} >= {
        "stock_pools_coherent",
        "invoice_totals_reconcile",
        "designs_recompute",
    }
    json.dumps(report)


def test_doctor_flags_incoherent_pools(db: Database, actor: str) -> None:
    component = create_component(
        db,
        actor=actor,
        sku="TUBE-1",
        name="Tube",
        category="tube",
        stock_total=10,
        weekly_hire_rate_cents=100,
    )
    with db.transaction() as conn:
        conn.execute("UPDATE components SET stock_damaged = 99 WHERE id = ?", (component["id"],))
    report = doctor_report(db)
    assert report["status"] == "problems"
    assert report["exit_code"] == 1
    flagged = {c["name"] for c in report["checks"] if c["status"] == "problem"}
    assert "stock_pools_coherent" in flagged


def test_doctor_unusable_database_exit_2(tmp_path) -> None:
    report = doctor_report(Database(tmp_path / "absent.db"))
    assert report["exit_code"] == 2
    code = main(["--db", str(tmp_path / "absent.db"), "--json", "doctor"])
    assert code == 2


def test_audit_filters(db: Database, actor: str) -> None:
    create_customer(db, actor=actor, name="Acme")
    create_customer(db, actor="jo", name="Beta")
    assert {row["actor"] for row in audit_trail(db, actor="jo")} == {"jo"}
    assert audit_trail(db, action="customer.create")
    assert audit_trail(db, since="2999-01-01") == []
    assert audit_trail(db, until="2999-01-01")
