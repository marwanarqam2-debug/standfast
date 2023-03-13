"""Raising an invoice from a hire contract.

Kept apart from :mod:`standfast.invoicing` (manual invoices and the
issue/void lifecycle) because translating a hire -- weeks, damage,
loss, deposit -- into invoice lines is its own piece of domain logic
with its own failure modes: double-invoicing, billing a cancelled
hire, and charging for a period that has not finished yet.
"""

from __future__ import annotations

from datetime import date

from standfast.billing import chargeable_weeks, damage_charge, loss_charge
from standfast.customers import customer_row
from standfast.errors import ValidationError
from standfast.invoicing import (
    check_hire_billable,
    insert_invoice_draft,
    insert_invoice_line,
    invoice_lines,
    load_invoice,
    recompute_invoice_totals,
)
from standfast.store import Database, Row, fetch_all
from standfast.validate import (
    require_actor,
    require_payment_terms_days,
    require_tax_rate_basis_points,
)


def create_invoice_from_hire(
    db: Database,
    *,
    actor: str,
    hire_id: int,
    tax_rate_basis_points: int = 0,
    payment_terms_days: int | None = None,
    apply_deposit: bool = True,
    notes: str | None = None,
) -> Row:
    """Draft an invoice for a hire: hire weeks, damage, loss, deposit.

    The hire period runs to the actual end date once the scaffold is
    back, otherwise to the expected end date, billed in whole weeks
    with the usual one-week minimum. Damage and loss are charged at
    replacement cost for the quantities recorded on each line. The
    deposit held is applied against the gross total (see the module
    docstring) unless ``apply_deposit`` is false.
    """
    actor = require_actor(actor)
    require_tax_rate_basis_points(tax_rate_basis_points)
    if payment_terms_days is not None:
        require_payment_terms_days(payment_terms_days)
    with db.transaction() as conn:
        hire = check_hire_billable(conn, hire_id)
        customer = customer_row(conn, int(hire["customer_id"]))
        hire_lines = fetch_all(
            conn,
            "SELECT hl.*, c.sku, c.name AS component_name, c.replacement_cost_cents"
            " FROM hire_lines hl JOIN components c ON c.id = hl.component_id"
            " WHERE hl.hire_id = ? ORDER BY c.sku",
            (hire_id,),
        )
        if not hire_lines:
            raise ValidationError(
                f"hire {hire['reference']} has no lines to invoice", code="invoice_no_lines"
            )
        start = date.fromisoformat(str(hire["start_date"]))
        end = date.fromisoformat(str(hire["actual_end_date"] or hire["expected_end_date"]))
        weeks = chargeable_weeks(start, end)
        terms = (
            payment_terms_days
            if payment_terms_days is not None
            else int(customer["payment_terms_days"])
        )
        deposit = int(hire["deposit_cents"]) if apply_deposit else 0
        invoice_id = insert_invoice_draft(
            db,
            conn,
            actor=actor,
            customer_id=int(hire["customer_id"]),
            hire_id=hire_id,
            tax_rate_basis_points=tax_rate_basis_points,
            payment_terms_days=terms,
            deposit_applied_cents=deposit,
            notes=notes,
            contract_id=int(hire["contract_id"]) if hire["contract_id"] is not None else None,
        )
        for line in hire_lines:
            quantity = int(line["quantity"])
            rate = int(line["weekly_rate_cents"])
            insert_invoice_line(
                db,
                conn,
                invoice_id=invoice_id,
                hire_line_id=int(line["id"]),
                kind="hire",
                description=(
                    f"Hire {line['sku']} {line['component_name']}"
                    f" ({quantity} x {weeks} week{'s' if weeks != 1 else ''})"
                ),
                quantity=quantity,
                weeks=weeks,
                unit_price_cents=rate,
            )
            for kind, count, charge in (
                (
                    "damage",
                    int(line["damaged_quantity"]),
                    damage_charge(
                        damaged_quantity=int(line["damaged_quantity"]),
                        replacement_cost_cents=int(line["replacement_cost_cents"]),
                    ),
                ),
                (
                    "loss",
                    int(line["lost_quantity"]),
                    loss_charge(
                        lost_quantity=int(line["lost_quantity"]),
                        replacement_cost_cents=int(line["replacement_cost_cents"]),
                    ),
                ),
            ):
                if count:
                    insert_invoice_line(
                        db,
                        conn,
                        invoice_id=invoice_id,
                        hire_line_id=int(line["id"]),
                        kind=kind,
                        description=f"{kind.capitalize()} {line['sku']} {line['component_name']}",
                        quantity=count,
                        weeks=1,
                        unit_price_cents=int(line["replacement_cost_cents"]),
                    )
                    assert charge == count * int(line["replacement_cost_cents"])
        recompute_invoice_totals(conn, invoice_id)
        invoice = load_invoice(conn, invoice_id)
        db.audit(
            conn,
            actor=actor,
            action="invoice.create_from_hire",
            entity_type="invoice",
            entity_id=invoice_id,
            detail={
                "reference": invoice["reference"],
                "hire_id": hire_id,
                "hire_reference": hire["reference"],
                "weeks": weeks,
                "total_cents": invoice["total_cents"],
            },
        )
        invoice["lines"] = invoice_lines(conn, invoice_id)
        invoice["weeks"] = weeks
        return invoice
