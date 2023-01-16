"""Document builders: hire contract, quote, invoice, statement.

Each builder reads the record through the same services the CLI
uses, so a document always agrees with ``show`` output. Amounts in
tables are formatted decimal strings; totals stay integer cents in
the document structure and are formatted only at render time.
"""

from __future__ import annotations

from datetime import date

from standfast.billing import chargeable_weeks
from standfast.contract_reports import commitment_report
from standfast.contracts import get_contract
from standfast.documents.core import new_document
from standfast.errors import NotFoundError
from standfast.hires import get_hire
from standfast.money import format_money
from standfast.quotes import get_quote
from standfast.receivables import customer_statement, get_invoice
from standfast.store import Database, Row, fetch_one


def _party(db: Database, customer_id: int) -> tuple[str, list[str]]:
    with db.read() as conn:
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
    if customer is None:
        raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
    lines = [
        str(customer[key])
        for key in ("contact_name", "address", "email", "phone")
        if customer.get(key)
    ]
    return str(customer["name"]), lines


def _site_line(db: Database, site_id: int | None) -> str | None:
    if site_id is None:
        return None
    with db.read() as conn:
        site = fetch_one(conn, "SELECT * FROM sites WHERE id = ?", (site_id,))
    if site is None:
        return None
    return f"Site: {site['name']}" + (f", {site['address']}" if site["address"] else "")


def hire_contract_document(db: Database, hire_id: int, *, issued_on: date | None = None) -> Row:
    """Hire contract summary: period, lines, rates, deposit, terms."""
    hire = get_hire(db, hire_id)
    name, lines = _party(db, int(hire["customer_id"]))
    start = date.fromisoformat(str(hire["start_date"]))
    end = date.fromisoformat(str(hire["expected_end_date"]))
    weeks = chargeable_weeks(start, end)
    rows = []
    hire_total = 0
    for line in hire["lines"]:
        amount = int(line["quantity"]) * int(line["weekly_rate_cents"]) * weeks
        hire_total += amount
        rows.append(
            [
                str(line["sku"]),
                str(line["component_name"]),
                str(line["quantity"]),
                format_money(int(line["weekly_rate_cents"])),
                str(weeks),
                format_money(amount),
            ]
        )
    meta = [
        ("Status", str(hire["status"])),
        ("Start", str(hire["start_date"])),
        ("Expected end", str(hire["expected_end_date"])),
        ("Chargeable weeks", str(weeks)),
    ]
    site = _site_line(db, hire["site_id"])
    if site:
        meta.append(("Site", site.removeprefix("Site: ")))
    notes = [
        "Hire is charged per week with a one-week minimum. Damage and "
        "loss are charged at replacement cost; the deposit is held "
        "against both and applied to the final invoice.",
    ]
    if hire["notes"]:
        notes.append(str(hire["notes"]))
    return new_document(
        db,
        kind="hire_contract",
        title="Hire Contract Summary",
        reference=str(hire["reference"]),
        party_name=name,
        party_lines=lines,
        issued_on=issued_on,
        meta=meta,
        sections=[
            {
                "heading": "Components",
                "table": {
                    "headers": ["SKU", "Description", "Qty", "Weekly rate", "Weeks", "Amount"],
                    "rows": rows,
                },
            }
        ],
        totals=[
            ("Hire total (expected period, ex-tax)", hire_total),
            ("Deposit held", int(hire["deposit_cents"])),
            ("Total due", hire_total + int(hire["deposit_cents"])),
        ],
        notes=notes,
    )


def quote_document(db: Database, quote_id: int, *, issued_on: date | None = None) -> Row:
    """Quote document: validity, hire period, lines, tax, deposit."""
    quote = get_quote(db, quote_id)
    name, lines = _party(db, int(quote["customer_id"]))
    rows = [
        [
            str(line["sku"] or line["kind"]),
            str(line["description"]),
            str(line["quantity"]),
            format_money(int(line["weekly_rate_cents"])),
            str(line["weeks"]),
            format_money(int(line["amount_cents"])),
        ]
        for line in quote["lines"]
    ]
    meta = [
        ("Status", str(quote["status"])),
        ("Valid until", str(quote["valid_until"])),
        ("Hire period", f"{quote['hire_start_date']} to {quote['hire_end_date']}"),
        ("Hire weeks", str(quote["hire_weeks"])),
    ]
    site = _site_line(db, quote["site_id"])
    if site:
        meta.append(("Site", site.removeprefix("Site: ")))
    notes = [
        "This quote is valid until the date shown; component rates "
        "are snapshotted and will not change for this quote."
    ]
    if quote["notes"]:
        notes.append(str(quote["notes"]))
    return new_document(
        db,
        kind="quote",
        title="Quote",
        reference=str(quote["reference"]),
        party_name=name,
        party_lines=lines,
        issued_on=issued_on,
        meta=meta,
        sections=[
            {
                "heading": "Lines",
                "table": {
                    "headers": ["Item", "Description", "Qty", "Rate", "Weeks", "Amount"],
                    "rows": rows,
                },
            }
        ],
        totals=[
            ("Subtotal", int(quote["subtotal_cents"])),
            (f"Tax ({int(quote['tax_rate_basis_points']) / 100:g}%)", int(quote["tax_cents"])),
            ("Total", int(quote["total_cents"])),
            ("Deposit", int(quote["deposit_cents"])),
            ("Total due including deposit", int(quote["total_due_cents"])),
        ],
        notes=notes,
    )


def invoice_document(db: Database, invoice_id: int, *, issued_on: date | None = None) -> Row:
    """Invoice document: lines, tax, deposit applied, payments, balance."""
    invoice = get_invoice(db, invoice_id, as_of=issued_on)
    name, lines = _party(db, int(invoice["customer_id"]))
    rows = [
        [
            str(line["kind"]),
            str(line["description"]),
            str(line["quantity"]),
            format_money(int(line["unit_price_cents"])),
            str(line["weeks"]),
            format_money(int(line["amount_cents"])),
        ]
        for line in invoice["lines"]
    ]
    meta = [
        ("Status", str(invoice["status"])),
        ("Issued", str(invoice["issued_on"] or "not yet issued")),
        ("Due", str(invoice["due_on"] or "-")),
        ("Payment terms", f"{invoice['payment_terms_days']} days"),
    ]
    if invoice["hire_reference"]:
        meta.append(("Hire", str(invoice["hire_reference"])))
    sections: list[Row] = [
        {
            "heading": "Lines",
            "table": {
                "headers": ["Kind", "Description", "Qty", "Unit price", "Weeks", "Amount"],
                "rows": rows,
            },
        }
    ]
    if invoice["payments"]:
        sections.append(
            {
                "heading": "Payments received",
                "table": {
                    "headers": ["Date", "Method", "Reference", "Amount"],
                    "rows": [
                        [
                            str(p["paid_on"]),
                            str(p["method"]),
                            str(p["reference"] or "-"),
                            format_money(int(p["amount_cents"])),
                        ]
                        for p in invoice["payments"]
                    ],
                },
            }
        )
    if invoice["credit_notes"]:
        sections.append(
            {
                "heading": "Credit notes",
                "table": {
                    "headers": ["Reference", "Date", "Reason", "Amount"],
                    "rows": [
                        [
                            str(c["reference"]),
                            str(c["issued_on"]),
                            str(c["reason"]),
                            format_money(int(c["amount_cents"])),
                        ]
                        for c in invoice["credit_notes"]
                    ],
                },
            }
        )
    totals = [
        ("Subtotal", int(invoice["subtotal_cents"])),
        (f"Tax ({int(invoice['tax_rate_basis_points']) / 100:g}%)", int(invoice["tax_cents"])),
    ]
    if int(invoice["deposit_applied_cents"]):
        totals.append(("Deposit applied", -int(invoice["deposit_applied_cents"])))
    totals.append(("Total", int(invoice["total_cents"])))
    if int(invoice["paid_cents"]) or int(invoice["credited_cents"]):
        totals.append(
            ("Paid and credited", -(int(invoice["paid_cents"]) + int(invoice["credited_cents"])))
        )
        totals.append(("Balance due", int(invoice["balance_cents"])))
    notes = [str(invoice["notes"])] if invoice["notes"] else []
    return new_document(
        db,
        kind="invoice",
        title="Invoice",
        reference=str(invoice["reference"]),
        party_name=name,
        party_lines=lines,
        issued_on=issued_on,
        meta=meta,
        sections=sections,
        totals=totals,
        notes=notes,
    )


def statement_document(db: Database, customer_id: int, *, as_of: date | None = None) -> Row:
    """Statement of account: dated entries with a running balance."""
    statement = customer_statement(db, customer_id, as_of=as_of)
    name, lines = _party(db, customer_id)
    rows = [
        [
            str(entry["date"]),
            str(entry["kind"]),
            str(entry["reference"]),
            format_money(int(entry["debit_cents"])) if entry["debit_cents"] else "-",
            format_money(int(entry["credit_cents"])) if entry["credit_cents"] else "-",
            format_money(int(entry["running_balance_cents"])),
        ]
        for entry in statement["entries"]
    ]
    return new_document(
        db,
        kind="statement",
        title="Statement of Account",
        reference=f"customer-{customer_id}",
        party_name=name,
        party_lines=lines,
        issued_on=as_of,
        meta=[
            ("As of", str(statement["as_of"] or "today")),
            ("Open invoices", str(statement["open_invoice_count"])),
        ],
        sections=[
            {
                "heading": "Entries",
                "table": {
                    "headers": ["Date", "Kind", "Reference", "Debit", "Credit", "Balance"],
                    "rows": rows,
                },
            }
        ],
        totals=[
            ("Total invoiced", int(statement["total_invoiced_cents"])),
            ("Total paid", -int(statement["total_paid_cents"])),
            ("Total credited", -int(statement["total_credited_cents"])),
            ("Balance due", int(statement["balance_cents"])),
        ],
    )


def framework_contract_document(
    db: Database, contract_id: int, *, issued_on: date | None = None
) -> Row:
    """Framework contract summary: term, commitment, rebate tiers, pace."""
    as_of = issued_on or date.today()
    contract = get_contract(db, contract_id, as_of=as_of)
    commitment = commitment_report(db, contract_id=contract_id, as_of=as_of)
    name, lines = _party(db, int(contract["customer_id"]))
    tier_rows = [
        [
            format_money(int(tier["threshold_cents"])),
            f"{int(tier['rebate_basis_points']) / 100:.2f}%",
        ]
        for tier in contract["rebate_tiers"]
    ]
    meta = [
        ("Title", str(contract["title"])),
        ("Status", str(contract["derived_status"])),
        ("Term", f"{contract['starts_on']} to {contract['ends_on']}"),
        ("Committed minimum spend", format_money(int(contract["committed_min_spend_cents"]))),
        ("Committed minimum units", str(contract["committed_min_units"])),
        ("Net spend to date", format_money(int(commitment["net_spend_cents"]))),
        ("Units to date", str(commitment["units"])),
        ("Pace", str(commitment["pace"])),
    ]
    if contract["price_list_name"]:
        meta.append(("Rate card", str(contract["price_list_name"])))
    return new_document(
        db,
        kind="framework_contract",
        title="Framework Contract Summary",
        reference=str(contract["reference"]),
        party_name=name,
        party_lines=lines,
        issued_on=issued_on,
        meta=meta,
        sections=[
            {
                "heading": "Rebate tiers",
                "table": {
                    "headers": ["Spend threshold", "Rebate"],
                    "rows": tier_rows,
                },
            }
        ],
        totals=[
            ("Net spend to date (ex-tax)", int(commitment["net_spend_cents"])),
            ("Spend remaining to commitment", int(commitment["spend_remaining_cents"])),
        ],
        notes=[
            "Spend is net ex-tax invoiced value under this contract. "
            "Rebate tiers apply to a period's net spend at the highest "
            "threshold reached."
        ],
    )
