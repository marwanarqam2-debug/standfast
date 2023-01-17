"""Contract spend, commitment pace, expiry and rebate accrual.

Spend is net ex-tax invoiced value: subtotals of issued invoices
linked to the contract and issued in the period, less credit notes
against those invoices whenever issued. Draft and void invoices
never count. Units are hire-line quantities on hires under the
contract that were reserved or beyond (draft/cancelled promised
nothing), starting in the period.

A rebate accrual freezes one period's spend and the tier it earned
(highest threshold the spend reached; rebate rounded half-up). The
period can be accrued once -- the schema enforces it -- and credited
once, as a credit note against a named invoice with enough balance.
Later credit notes against the period's invoices do not restate an
accrual already made; that is a deliberate, documented freeze.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from standfast.analytics.common import basis_points, month_label, month_starts
from standfast.contracts import contract_row, derived_status
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.invoicing import add_invoice_line, create_invoice, load_invoice
from standfast.payments import issue_credit_note
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_date_range, require_non_negative_int


def _spend(conn: sqlite3.Connection, contract_id: int, start: date, end: date) -> Row:
    row = fetch_one(
        conn,
        "SELECT COALESCE(SUM(i.subtotal_cents), 0) AS gross_cents,"
        " COALESCE(SUM((SELECT COALESCE(SUM(cn.amount_cents), 0) FROM credit_notes cn"
        "   WHERE cn.invoice_id = i.id)), 0) AS credit_cents,"
        " COUNT(*) AS invoice_count"
        " FROM invoices i WHERE i.contract_id = ? AND i.status = 'issued'"
        " AND i.issued_on >= ? AND i.issued_on <= ?",
        (contract_id, start.isoformat(), end.isoformat()),
    )
    assert row is not None
    gross, credits = int(row["gross_cents"]), int(row["credit_cents"])
    units = fetch_one(
        conn,
        "SELECT COALESCE(SUM(hl.quantity), 0) AS units FROM hire_lines hl"
        " JOIN hires h ON h.id = hl.hire_id"
        " WHERE h.contract_id = ? AND h.status IN ('reserved', 'on_hire', 'off_hired', 'closed')"
        " AND h.start_date >= ? AND h.start_date <= ?",
        (contract_id, start.isoformat(), end.isoformat()),
    )
    assert units is not None
    return {
        "gross_spend_cents": gross,
        "credit_notes_cents": credits,
        "net_spend_cents": gross - credits,
        "invoice_count": int(row["invoice_count"]),
        "units": int(units["units"]),
    }


def contract_spend(db: Database, *, contract_id: int, period_start: date, period_end: date) -> Row:
    require_date_range(period_start, period_end, start_field="period start", end_field="period end")
    with db.read() as conn:
        contract = contract_row(conn, contract_id)
        spend = _spend(conn, contract_id, period_start, period_end)
    return {
        "contract_id": contract_id,
        "reference": contract["reference"],
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        **spend,
    }


def commitment_report(db: Database, *, contract_id: int, as_of: date) -> Row:
    """Spend/units against commitment, with time-elapsed pace."""
    with db.read() as conn:
        contract = contract_row(conn, contract_id)
        starts = date.fromisoformat(str(contract["starts_on"]))
        ends = date.fromisoformat(str(contract["ends_on"]))
        spend = _spend(conn, contract_id, starts, min(as_of, ends))
    total_days = (ends - starts).days + 1
    elapsed_days = min(max((as_of - starts).days + 1, 0), total_days)
    time_bp = basis_points(elapsed_days, total_days)
    min_spend = int(contract["committed_min_spend_cents"])
    min_units = int(contract["committed_min_units"])
    net = int(spend["net_spend_cents"])
    spend_bp = basis_points(net, min_spend) if min_spend else None
    units_bp = basis_points(int(spend["units"]), min_units) if min_units else None
    pace = "no_commitment"
    if spend_bp is not None and time_bp is not None:
        pace = "ahead" if spend_bp >= time_bp else "behind"
    return {
        "contract_id": contract_id,
        "reference": contract["reference"],
        "derived_status": derived_status(contract, as_of),
        "as_of": as_of.isoformat(),
        **spend,
        "committed_min_spend_cents": min_spend,
        "spend_remaining_cents": max(0, min_spend - net),
        "spend_basis_points": spend_bp,
        "committed_min_units": min_units,
        "units_remaining": max(0, min_units - int(spend["units"])),
        "units_basis_points": units_bp,
        "time_elapsed_basis_points": time_bp,
        "pace": pace,
    }


def expiry_report(db: Database, *, as_of: date, within_days: int = 90) -> list[Row]:
    """Active contracts expiring within the window, plus expired ones."""
    require_non_negative_int(within_days, field="within days")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.*, cu.name AS customer_name FROM contracts c"
            " JOIN customers cu ON cu.id = c.customer_id"
            " WHERE c.status = 'active' ORDER BY c.ends_on, c.id",
        )
    report = []
    for row in rows:
        ends = date.fromisoformat(str(row["ends_on"]))
        days_remaining = (ends - as_of).days
        if days_remaining > within_days:
            continue
        report.append(
            {
                "contract_id": int(row["id"]),
                "reference": row["reference"],
                "customer_id": int(row["customer_id"]),
                "customer_name": row["customer_name"],
                "title": row["title"],
                "ends_on": row["ends_on"],
                "days_remaining": days_remaining,
                "derived_status": derived_status(row, as_of),
                "committed_min_spend_cents": int(row["committed_min_spend_cents"]),
            }
        )
    return report


def _tier_for(conn: sqlite3.Connection, contract_id: int, spend_cents: int) -> Row | None:
    return fetch_one(
        conn,
        "SELECT * FROM contract_rebate_tiers WHERE contract_id = ? AND threshold_cents <= ?"
        " ORDER BY threshold_cents DESC LIMIT 1",
        (contract_id, spend_cents),
    )


def rebate_preview(db: Database, *, contract_id: int, period_start: date, period_end: date) -> Row:
    """What a period would accrue, without writing anything."""
    require_date_range(period_start, period_end, start_field="period start", end_field="period end")
    with db.read() as conn:
        contract = contract_row(conn, contract_id)
        spend = _spend(conn, contract_id, period_start, period_end)
        net = max(0, int(spend["net_spend_cents"]))
        tier = _tier_for(conn, contract_id, net)
    rebate_bp = int(tier["rebate_basis_points"]) if tier else 0
    rebate = (2 * net * rebate_bp + 10_000) // 20_000 if rebate_bp else 0
    return {
        "contract_id": contract_id,
        "reference": contract["reference"],
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        **spend,
        "tier_threshold_cents": int(tier["threshold_cents"]) if tier else None,
        "rebate_basis_points": rebate_bp,
        "rebate_cents": rebate,
    }


def accrue_rebate(
    db: Database,
    *,
    actor: str,
    contract_id: int,
    period_start: date,
    period_end: date,
) -> Row:
    actor = require_actor(actor)
    preview = rebate_preview(
        db, contract_id=contract_id, period_start=period_start, period_end=period_end
    )
    with db.transaction() as conn:
        contract = contract_row(conn, contract_id)
        if period_start < date.fromisoformat(
            str(contract["starts_on"])
        ) or period_end > date.fromisoformat(str(contract["ends_on"])):
            raise ValidationError(
                f"rebate period {period_start.isoformat()}..{period_end.isoformat()} "
                f"is outside contract {contract['reference']} term "
                f"{contract['starts_on']}..{contract['ends_on']}",
                code="rebate_period_outside_term",
            )
        existing = fetch_one(
            conn,
            "SELECT id FROM contract_rebate_accruals WHERE contract_id = ?"
            " AND period_start = ? AND period_end = ?",
            (contract_id, period_start.isoformat(), period_end.isoformat()),
        )
        if existing is not None:
            raise ConflictError(
                f"contract {contract['reference']} already has a rebate accrual "
                f"for {period_start.isoformat()}..{period_end.isoformat()}",
                code="rebate_already_accrued",
            )
        cursor = conn.execute(
            "INSERT INTO contract_rebate_accruals (contract_id, period_start, period_end,"
            " spend_cents, tier_threshold_cents, rebate_basis_points, rebate_cents,"
            " created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                contract_id,
                period_start.isoformat(),
                period_end.isoformat(),
                max(0, int(preview["net_spend_cents"])),
                preview["tier_threshold_cents"],
                preview["rebate_basis_points"],
                preview["rebate_cents"],
                actor,
                db.now_iso(),
            ),
        )
        accrual_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="contract.rebate_accrue",
            entity_type="contract",
            entity_id=contract_id,
            detail={
                "accrual_id": accrual_id,
                "period_start": period_start.isoformat(),
                "period_end": period_end.isoformat(),
                "spend_cents": preview["net_spend_cents"],
                "rebate_cents": preview["rebate_cents"],
            },
        )
        row = fetch_one(conn, "SELECT * FROM contract_rebate_accruals WHERE id = ?", (accrual_id,))
        assert row is not None
        return row


def list_accruals(db: Database, *, contract_id: int) -> list[Row]:
    with db.read() as conn:
        contract_row(conn, contract_id)
        return fetch_all(
            conn,
            "SELECT * FROM contract_rebate_accruals WHERE contract_id = ?"
            " ORDER BY period_start, id",
            (contract_id,),
        )


def credit_accrual(
    db: Database, *, actor: str, accrual_id: int, invoice_id: int, issued_on: date
) -> Row:
    """Settle an accrual as a credit note against a named invoice."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        accrual = fetch_one(
            conn, "SELECT * FROM contract_rebate_accruals WHERE id = ?", (accrual_id,)
        )
        if accrual is None:
            raise NotFoundError(
                f"rebate accrual {accrual_id} does not exist", code="accrual_not_found"
            )
        if accrual["status"] != "accrued":
            raise StateError(
                f"rebate accrual {accrual_id} is {accrual['status']} and cannot be credited",
                code="accrual_transition_invalid",
            )
        if int(accrual["rebate_cents"]) <= 0:
            raise StateError(
                f"rebate accrual {accrual_id} earned no rebate to credit",
                code="accrual_no_rebate",
            )
        invoice = fetch_one(conn, "SELECT * FROM invoices WHERE id = ?", (invoice_id,))
        if invoice is None:
            raise NotFoundError(f"invoice {invoice_id} does not exist", code="invoice_not_found")
        if invoice["contract_id"] is None or int(invoice["contract_id"]) != int(
            accrual["contract_id"]
        ):
            raise ValidationError(
                f"invoice {invoice['reference']} is not under the accrual's contract",
                code="accrual_invoice_mismatch",
            )
        contract = contract_row(conn, int(accrual["contract_id"]))
        credited = issue_credit_note(
            db,
            actor=actor,
            invoice_id=invoice_id,
            amount_cents=int(accrual["rebate_cents"]),
            reason=(
                f"Framework rebate {contract['reference']} "
                f"{accrual['period_start']}..{accrual['period_end']}"
            ),
            issued_on=issued_on,
        )
        credit_note_id = int(credited["credit_note"]["id"])
        conn.execute(
            "UPDATE contract_rebate_accruals SET status = 'credited', invoice_id = ?,"
            " credit_note_id = ?, credited_by = ?, credited_at = ? WHERE id = ?",
            (invoice_id, credit_note_id, actor, db.now_iso(), accrual_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="contract.rebate_credit",
            entity_type="contract",
            entity_id=int(accrual["contract_id"]),
            detail={
                "accrual_id": accrual_id,
                "invoice_id": invoice_id,
                "credit_note_id": credit_note_id,
                "rebate_cents": int(accrual["rebate_cents"]),
            },
        )
        row = fetch_one(conn, "SELECT * FROM contract_rebate_accruals WHERE id = ?", (accrual_id,))
        assert row is not None
        row["credit_note_reference"] = credited["credit_note"]["reference"]
        return row


def spend_by_month(db: Database, *, contract_id: int) -> list[Row]:
    """Net spend per calendar month across the contract term."""
    with db.read() as conn:
        contract = contract_row(conn, contract_id)
        starts_on = date.fromisoformat(str(contract["starts_on"]))
        ends_on = date.fromisoformat(str(contract["ends_on"]))
        rows = []
        for month_start in month_starts(starts_on, ends_on):
            if month_start.month == 12:
                month_end = date(month_start.year, 12, 31)
            else:
                month_end = date(month_start.year, month_start.month + 1, 1)
                month_end = month_end - timedelta(days=1)
            spend = _spend(
                conn,
                contract_id,
                max(month_start, starts_on),
                min(month_end, ends_on),
            )
            rows.append({"month": month_label(month_start), **spend})
        return rows


def shortfall_invoice(db: Database, *, actor: str, contract_id: int, as_of: date) -> Row:
    """Draft an invoice for unmet committed minimum spend at term end.

    Only once the term has ended (``as_of`` after ``ends_on``), only
    when net spend fell short, and only once: a live invoice already
    carrying the shortfall line for this contract refuses a second.
    The invoice is a draft under the contract; issuing stays explicit.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        contract = contract_row(conn, contract_id)
        ends_on = date.fromisoformat(str(contract["ends_on"]))
        if as_of <= ends_on:
            raise StateError(
                f"contract {contract['reference']} runs to {contract['ends_on']}; "
                "shortfall can only be invoiced after the term ends",
                code="contract_shortfall_early",
            )
        committed = int(contract["committed_min_spend_cents"])
        if committed <= 0:
            raise StateError(
                f"contract {contract['reference']} has no committed minimum spend",
                code="contract_no_commitment",
            )
        spend = _spend(
            conn,
            contract_id,
            date.fromisoformat(str(contract["starts_on"])),
            ends_on,
        )
        shortfall = committed - int(spend["net_spend_cents"])
        if shortfall <= 0:
            raise StateError(
                f"contract {contract['reference']} met its commitment "
                f"({spend['net_spend_cents']} of {committed} cents)",
                code="contract_commitment_met",
            )
        marker = f"Minimum spend shortfall {contract['reference']}"
        existing = fetch_one(
            conn,
            "SELECT i.reference FROM invoices i JOIN invoice_lines il"
            " ON il.invoice_id = i.id WHERE i.contract_id = ? AND i.status != 'void'"
            " AND il.description = ?",
            (contract_id, marker),
        )
        if existing is not None:
            raise ConflictError(
                f"shortfall already invoiced on {existing['reference']}",
                code="contract_shortfall_invoiced",
            )
        invoice = create_invoice(
            db,
            actor=actor,
            customer_id=int(contract["customer_id"]),
            contract_id=contract_id,
            notes=f"Framework minimum spend shortfall {contract['reference']}",
        )
        updated = add_invoice_line(
            db,
            actor=actor,
            invoice_id=int(invoice["id"]),
            description=marker,
            quantity=1,
            unit_price_cents=shortfall,
            kind="manual",
        )
        db.audit(
            conn,
            actor=actor,
            action="contract.shortfall_invoice",
            entity_type="contract",
            entity_id=contract_id,
            detail={"invoice_id": int(invoice["id"]), "shortfall_cents": shortfall},
        )
        return load_invoice(conn, int(invoice["id"])) | {"lines": updated["lines"]}


def rebate_liability_report(db: Database) -> Row:
    """Accrued-but-uncredited rebates: what the yard still owes.

    One grouped query across every contract; credited accruals are
    settled and excluded from the liability but counted for context.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.id AS contract_id, c.reference, c.title,"
            " cu.name AS customer_name,"
            " COUNT(a.id) AS accrual_count,"
            " COALESCE(SUM(a.rebate_cents), 0) AS liability_cents"
            " FROM contract_rebate_accruals a"
            " JOIN contracts c ON c.id = a.contract_id"
            " JOIN customers cu ON cu.id = c.customer_id"
            " WHERE a.status = 'accrued'"
            " GROUP BY c.id ORDER BY liability_cents DESC, c.id",
        )
        settled = fetch_one(
            conn,
            "SELECT COUNT(*) AS n, COALESCE(SUM(rebate_cents), 0) AS cents"
            " FROM contract_rebate_accruals WHERE status = 'credited'",
        )
    return {
        "contracts": rows,
        "liability_cents": sum(int(row["liability_cents"]) for row in rows),
        "accrual_count": sum(int(row["accrual_count"]) for row in rows),
        "credited_count": int(settled["n"]) if settled else 0,
        "credited_cents": int(settled["cents"]) if settled else 0,
    }
