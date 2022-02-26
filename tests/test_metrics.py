"""Operational metrics derived from a seeded yard."""

from __future__ import annotations

from datetime import date

from standfast.catalogue import create_component, create_customer
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
from standfast.metrics import collect_metrics
from standfast.store import Database

AS_OF = date(2026, 1, 20)


def seed_yard(db: Database, actor: str) -> int:
    customer = create_customer(db, actor=actor, name="Acme Builders")
    create_component(
        db,
        actor=actor,
        sku="BOARD-225",
        name="Scaffold board",
        category="board",
        stock_total=100,
        weekly_hire_rate_cents=120,
    )
    create_component(
        db,
        actor=actor,
        sku="COUPLER-RA",
        name="Right-angle coupler",
        category="coupler",
        stock_total=50,
        weekly_hire_rate_cents=30,
    )
    hire = create_hire(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        start_date=date(2026, 1, 5),
        expected_end_date=date(2026, 1, 19),
    )
    hire_id = int(hire["id"])
    add_line(db, actor=actor, hire_id=hire_id, sku="BOARD-225", quantity=40)
    add_line(db, actor=actor, hire_id=hire_id, sku="COUPLER-RA", quantity=50)
    reserve_hire(db, actor=actor, hire_id=hire_id)
    dispatch_hire(db, actor=actor, hire_id=hire_id)
    return hire_id


def test_metrics_empty_yard(db: Database) -> None:
    metrics = collect_metrics(db, as_of=AS_OF)
    assert metrics["as_of"] == "2026-01-20"
    assert metrics["hires"]["total"] == 0
    assert metrics["stock"]["utilisation_percent"] is None
    assert metrics["customers"]["total"] == 0


def test_metrics_hires_and_stock(db: Database, actor: str) -> None:
    seed_yard(db, actor)
    metrics = collect_metrics(db, as_of=AS_OF)
    assert metrics["hires"]["by_status"]["on_hire"] == 1
    assert metrics["hires"]["units_out"] == 90
    assert metrics["hires"]["units_committed"] == 90
    assert metrics["hires"]["overdue"] == 1  # expected back 2026-01-19
    stock = metrics["stock"]
    assert stock["stock_total"] == 150
    assert stock["committed"] == 90
    assert stock["available"] == 60
    assert stock["utilisation_percent"] == 60.0
    assert stock["out_of_stock_lines"] == 1  # couplers fully committed
    assert metrics["customers"]["by_status"]["active"] == 1


def test_metrics_inspections_invoices_and_audit(db: Database, actor: str) -> None:
    from standfast.hire_invoicing import create_invoice_from_hire
    from standfast.inspections import record_inspection
    from standfast.invoicing import issue_invoice
    from standfast.payments import record_payment

    hire_id = seed_yard(db, actor)
    # Inspected 2026-01-06, next due 2026-01-13: overdue by 2026-01-20.
    record_inspection(
        db,
        actor=actor,
        hire_id=hire_id,
        inspected_on=date(2026, 1, 6),
        result="advisory",
        defects=[("Loose toe board", "minor")],
    )
    invoice = create_invoice_from_hire(db, actor=actor, hire_id=hire_id, tax_rate_basis_points=0)
    invoice_id = int(invoice["id"])
    issue_invoice(db, actor=actor, invoice_id=invoice_id, issued_on=date(2026, 1, 10))
    record_payment(
        db, actor=actor, invoice_id=invoice_id, amount_cents=1000, paid_on=date(2026, 1, 12)
    )
    metrics = collect_metrics(db, as_of=AS_OF)
    inspections = metrics["inspections"]
    assert inspections["overdue"] == 1
    assert inspections["due_today_or_overdue"] == 1
    assert inspections["open_defects"] == 1
    assert inspections["open_critical_defects"] == 0
    invoices = metrics["invoices"]
    # Two hire weeks: boards 40x2x120 + couplers 50x2x30 = 12600.
    assert invoices["revenue_invoiced_cents"] == 12600
    assert invoices["collected_cents"] == 1000
    assert invoices["outstanding_cents"] == 11600
    assert invoices["by_status"]["part_paid"] == 1  # due 2026-02-09, not overdue
    assert invoices["overdue"] == 0
    audit = metrics["audit"]
    assert audit["total_events"] > 0
    assert audit["distinct_actors"] == 1
    assert audit["latest_event_at"] is not None
