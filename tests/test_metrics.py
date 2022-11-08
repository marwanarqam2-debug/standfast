"""Operational metrics derived from a seeded yard."""

from __future__ import annotations

from datetime import date

from standfast.analytics.metrics import collect_metrics
from standfast.catalogue import create_component, create_customer
from standfast.hires import add_line, create_hire, dispatch_hire, reserve_hire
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


def test_metrics_overdue_invoice_and_never_inspected(db: Database, actor: str) -> None:
    from standfast.invoicing import add_invoice_line, create_invoice, issue_invoice

    hire_id = seed_yard(db, actor)
    assert hire_id == 1
    invoice = create_invoice(db, actor=actor, customer_id=1, payment_terms_days=7)
    invoice_id = int(invoice["id"])
    add_invoice_line(
        db,
        actor=actor,
        invoice_id=invoice_id,
        description="Transport",
        quantity=1,
        unit_price_cents=5000,
        kind="transport",
    )
    issue_invoice(db, actor=actor, invoice_id=invoice_id, issued_on=date(2026, 1, 5))
    metrics = collect_metrics(db, as_of=AS_OF)  # due 2026-01-12, unpaid
    assert metrics["invoices"]["overdue"] == 1
    assert metrics["invoices"]["overdue_balance_cents"] == 5000
    assert metrics["invoices"]["by_status"]["overdue"] == 1
    # On-hire since 2026-01-05 and never inspected: due from start date.
    assert metrics["inspections"]["never_inspected_due"] == 1
    assert metrics["inspections"]["overdue"] == 1


def test_metrics_include_quote_funnel_and_jobs(db: Database, actor: str) -> None:
    from standfast.jobs import schedule_job
    from standfast.quotes import add_quote_line, create_quote
    from standfast.workforce import create_crew

    customer = create_customer(db, actor=actor, name="Acme Builders")
    quote = create_quote(
        db,
        actor=actor,
        customer_id=int(customer["id"]),
        valid_until=date(2026, 2, 1),
        hire_start_date=date(2026, 2, 2),
        hire_end_date=date(2026, 2, 16),
    )
    add_quote_line(
        db,
        actor=actor,
        quote_id=int(quote["id"]),
        kind="erection",
        description="Erect",
        quantity=1,
        weekly_rate_cents=80000,
    )
    crew = create_crew(db, actor=actor, name="Alpha", members=[("Jo Mercer", "supervisor")])
    schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=date(2026, 1, 19),
        start_time="08:00",
        end_time="10:00",
        crew_id=int(crew["id"]),
        customer_id=int(customer["id"]),
    )
    schedule_job(
        db,
        actor=actor,
        kind="deliver",
        scheduled_date=AS_OF,
        start_time="08:00",
        end_time="10:00",
        crew_id=int(crew["id"]),
        customer_id=int(customer["id"]),
    )
    metrics = collect_metrics(db, as_of=AS_OF)
    assert metrics["quotes"]["by_status"]["draft"] == 1
    assert metrics["quotes"]["quoted_value_cents"] == 80000
    assert metrics["jobs"]["overdue"] == 1
    assert metrics["jobs"]["due_today"] == 1
    assert metrics["crews"]["by_status"]["active"] == 1


def test_metrics_labour_and_transfer_sections(db: Database) -> None:
    from datetime import date

    from standfast.analytics.metrics import collect_metrics
    from standfast.timesheet_lifecycle import approve_timesheet, submit_timesheet
    from standfast.timesheets import add_entry, create_timesheet
    from standfast.workforce import add_crew_member, create_crew

    crew = create_crew(db, actor="sam", name="Alpha")
    crew = add_crew_member(
        db, actor="sam", crew_id=int(crew["id"]), name="Jo", hourly_rate_cents=2400
    )
    sheet = create_timesheet(
        db,
        actor="sam",
        member_id=int(crew["members"][0]["id"]),
        week_start=date(2026, 12, 21),
    )
    add_entry(
        db,
        actor="sam",
        timesheet_id=int(sheet["id"]),
        entry_date=date(2026, 12, 21),
        minutes=480,
    )
    submit_timesheet(db, actor="sam", timesheet_id=int(sheet["id"]))
    approve_timesheet(db, actor="pat", timesheet_id=int(sheet["id"]))
    metrics = collect_metrics(db, as_of=date(2026, 12, 24))
    assert metrics["labour"]["by_status"]["approved"] == 1
    assert metrics["labour"]["approved_minutes"] == 480
    assert metrics["labour"]["approved_cost_cents"] == 19200
    assert metrics["labour"]["members_with_rate"] == 1
    assert metrics["transfers"]["total"] == 0
    assert metrics["transfers"]["in_transit_units"] == 0
