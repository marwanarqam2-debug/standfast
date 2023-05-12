"""Customer data pack: one document with everything current.

Active hires, inspections due, open snags, invoices and account
balance, framework contracts, site inductions and the current crew
certifications of inducted members -- assembled from
the same records the CLI shows. It is a document to hand over or
file; Standfast never sends it anywhere.
"""

from __future__ import annotations

from datetime import date

from standfast.documents.builders import _party
from standfast.documents.core import new_document
from standfast.errors import NotFoundError
from standfast.inspections import inspection_due
from standfast.money import format_money
from standfast.receivables import customer_statement
from standfast.store import Database, Row, fetch_all, fetch_one


def customer_pack_document(db: Database, customer_id: int, *, as_of: date | None = None) -> Row:
    effective = as_of or date.today()
    name, lines = _party(db, customer_id)
    with db.read() as conn:
        customer = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (customer_id,))
        if customer is None:
            raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
        hires = fetch_all(
            conn,
            "SELECT h.reference, h.status, h.start_date, h.expected_end_date,"
            " s.name AS site_name,"
            " COALESCE((SELECT SUM(hl.quantity - hl.returned_quantity"
            "   - hl.damaged_quantity - hl.lost_quantity) FROM hire_lines hl"
            "   WHERE hl.hire_id = h.id), 0) AS units_outstanding"
            " FROM hires h LEFT JOIN sites s ON s.id = h.site_id"
            " WHERE h.customer_id = ? AND h.status IN ('reserved', 'on_hire', 'off_hired')"
            " ORDER BY h.start_date, h.id",
            (customer_id,),
        )
        invoices = fetch_all(
            conn,
            "SELECT i.reference, i.status, i.issued_on, i.due_on, i.total_cents,"
            " i.total_cents"
            " - COALESCE((SELECT SUM(amount_cents) FROM payments p"
            "     WHERE p.invoice_id = i.id), 0)"
            " - COALESCE((SELECT SUM(amount_cents) FROM credit_notes cn"
            "     WHERE cn.invoice_id = i.id), 0) AS balance_cents"
            " FROM invoices i WHERE i.customer_id = ? AND i.status = 'issued'"
            " ORDER BY i.due_on, i.id",
            (customer_id,),
        )
        open_invoices = [row for row in invoices if int(row["balance_cents"]) > 0]
        contracts = fetch_all(
            conn,
            "SELECT reference, title, status, starts_on, ends_on FROM contracts"
            " WHERE customer_id = ? AND status = 'active' AND ends_on >= ?"
            " ORDER BY ends_on",
            (customer_id, effective.isoformat()),
        )
        inductions = fetch_all(
            conn,
            "SELECT s.name AS site_name, m.name AS member_name, i.expires_on"
            " FROM site_inductions i JOIN sites s ON s.id = i.site_id"
            " JOIN crew_members m ON m.id = i.member_id"
            " WHERE s.customer_id = ? AND i.revoked_on IS NULL"
            " AND i.inducted_on <= ? AND i.expires_on >= ?"
            " ORDER BY s.name, m.name",
            (customer_id, effective.isoformat(), effective.isoformat()),
        )
        certifications = fetch_all(
            conn,
            "SELECT DISTINCT m.name AS member_name, t.name AS cert_name,"
            " c.expires_on FROM crew_certifications c"
            " JOIN crew_members m ON m.id = c.member_id"
            " JOIN certification_types t ON t.id = c.certification_type_id"
            " JOIN site_inductions i ON i.member_id = m.id"
            " JOIN sites s ON s.id = i.site_id"
            " WHERE s.customer_id = ? AND i.revoked_on IS NULL"
            " AND i.inducted_on <= ? AND i.expires_on >= ?"
            " AND c.revoked_on IS NULL AND c.issued_on <= ?"
            " AND (c.expires_on IS NULL OR c.expires_on >= ?)"
            " ORDER BY m.name, t.name",
            (
                customer_id,
                effective.isoformat(),
                effective.isoformat(),
                effective.isoformat(),
                effective.isoformat(),
            ),
        )
        snags = fetch_all(
            conn,
            "SELECT sn.reference, sn.title, sn.severity, sn.status, sn.due_on,"
            " h.reference AS hire_reference FROM snags sn"
            " JOIN hires h ON h.id = sn.hire_id"
            " WHERE h.customer_id = ? AND sn.status IN ('open', 'in_progress', 'rectified')"
            " ORDER BY sn.raised_on, sn.id",
            (customer_id,),
        )
    hire_references = {str(hire["reference"]) for hire in hires}
    due = [
        row
        for row in inspection_due(db, as_of=effective, within_days=14)
        if str(row["hire_reference"]) in hire_references
    ]
    statement = customer_statement(db, customer_id, as_of=effective)
    sections: list[Row] = [
        {
            "heading": "Active hires",
            "table": {
                "headers": ["Reference", "Status", "Site", "Start", "Expected end", "Units out"],
                "rows": [
                    [
                        str(hire["reference"]),
                        str(hire["status"]),
                        str(hire["site_name"] or "-"),
                        str(hire["start_date"]),
                        str(hire["expected_end_date"]),
                        str(hire["units_outstanding"]),
                    ]
                    for hire in hires
                ],
            },
        },
        {
            "heading": "Inspections due within 14 days",
            "table": {
                "headers": ["Hire", "Next due", "Days overdue", "Open defects"],
                "rows": [
                    [
                        str(row["hire_reference"]),
                        str(row["next_due_date"]),
                        str(row["days_overdue"]),
                        str(row["open_defects"]),
                    ]
                    for row in due
                ],
            },
        },
        {
            "heading": "Open snags",
            "table": {
                "headers": ["Reference", "Hire", "Title", "Severity", "Status", "Due"],
                "rows": [
                    [
                        str(snag["reference"]),
                        str(snag["hire_reference"]),
                        str(snag["title"]),
                        str(snag["severity"]),
                        str(snag["status"]),
                        str(snag["due_on"] or "-"),
                    ]
                    for snag in snags
                ],
            },
        },
        {
            "heading": "Open invoices",
            "table": {
                "headers": ["Reference", "Issued", "Due", "Total", "Balance"],
                "rows": [
                    [
                        str(invoice["reference"]),
                        str(invoice["issued_on"] or "-"),
                        str(invoice["due_on"] or "-"),
                        format_money(int(invoice["total_cents"])),
                        format_money(int(invoice["balance_cents"])),
                    ]
                    for invoice in open_invoices
                ],
            },
        },
        {
            "heading": "Framework contracts",
            "table": {
                "headers": ["Reference", "Title", "Starts", "Ends"],
                "rows": [
                    [
                        str(contract["reference"]),
                        str(contract["title"]),
                        str(contract["starts_on"]),
                        str(contract["ends_on"]),
                    ]
                    for contract in contracts
                ],
            },
        },
        {
            "heading": "Crew inductions current on your sites",
            "table": {
                "headers": ["Site", "Crew member", "Induction expires"],
                "rows": [
                    [
                        str(row["site_name"]),
                        str(row["member_name"]),
                        str(row["expires_on"]),
                    ]
                    for row in inductions
                ],
            },
        },
        {
            "heading": "Crew certifications current",
            "table": {
                "headers": ["Crew member", "Certification", "Expires"],
                "rows": [
                    [
                        str(row["member_name"]),
                        str(row["cert_name"]),
                        str(row["expires_on"] or "no expiry"),
                    ]
                    for row in certifications
                ],
            },
        },
    ]
    return new_document(
        db,
        kind="customer_pack",
        title="Customer Data Pack",
        reference=f"customer-{customer_id}",
        party_name=name,
        party_lines=lines,
        issued_on=effective,
        meta=[
            ("As of", effective.isoformat()),
            ("Active hires", str(len(hires))),
            ("Open invoices", str(len(open_invoices))),
            ("Open snags", str(len(snags))),
        ],
        sections=sections,
        totals=[("Account balance due", int(statement["balance_cents"]))],
        notes=[
            "Generated from live records on the date shown. "
            "This pack is a snapshot; hires, inspections and balances move daily."
        ],
    )
