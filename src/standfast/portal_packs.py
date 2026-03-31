"""Customer portal packs: scheduled summaries, record only.

A pack definition names a customer, a closed set of sections and
a cadence. Generating builds the document for the period ending
on the generation date, stores the manifest hash (SHA-256 of the
canonical section data) and a generation log row, and advances
the next due date by the cadence from the previous due date --
not from whenever someone remembered, so a late pack does not
drift the schedule. Nothing is sent anywhere; the log proves
what was generated and when, a person decides what leaves.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta

from standfast.dates import add_months
from standfast.documents.portal import portal_pack_document
from standfast.errors import ConflictError, ValidationError
from standfast.money import format_money
from standfast.portal_access import denial_reason, grant_row, permitted_sections, record_access
from standfast.portal_sections import PACK_SECTIONS, parse_sections
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_status,
    require_text,
)

CADENCES = ("weekly", "monthly", "quarterly")
PACK_STATUSES = ("active", "paused", "archived")
_CADENCE_MONTHS = {"monthly": 1, "quarterly": 3}

__all__ = ["CADENCES", "PACK_SECTIONS", "PACK_STATUSES", "parse_sections"]


def next_due(cadence: str, due_on: date) -> date:
    if cadence == "weekly":
        return due_on + timedelta(days=7)
    return add_months(due_on, _CADENCE_MONTHS[cadence])


def period_start(cadence: str, period_to: date) -> date:
    if cadence == "weekly":
        return period_to - timedelta(days=6)
    return add_months(period_to, -_CADENCE_MONTHS[cadence]) + timedelta(days=1)


def _pack_row(conn: sqlite3.Connection, pack_id: int) -> Row:
    return require_row(
        conn,
        "SELECT p.*, c.name AS customer_name FROM portal_packs p"
        " JOIN customers c ON c.id = p.customer_id WHERE p.id = ?",
        (pack_id,),
        f"portal pack {pack_id} does not exist",
        code="portal_pack_not_found",
    )


def create_pack(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    name: str,
    sections: str,
    cadence: str,
    first_due_on: date,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="pack name")
    clean_sections = parse_sections(sections)
    clean_cadence = require_choice(cadence, CADENCES, field="pack cadence")
    with db.transaction() as conn:
        require_row(
            conn,
            "SELECT id FROM customers WHERE id = ?",
            (customer_id,),
            f"customer {customer_id} does not exist",
            code="customer_not_found",
        )
        duplicate = fetch_all(
            conn,
            "SELECT id FROM portal_packs WHERE customer_id = ? AND name = ?",
            (customer_id, clean_name),
        )
        if duplicate:
            raise ConflictError(
                f"customer already has a pack named {clean_name!r}",
                code="portal_pack_exists",
            )
        cursor = conn.execute(
            "INSERT INTO portal_packs (reference, customer_id, name, sections, cadence,"
            " next_due_on, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                clean_name,
                ",".join(clean_sections),
                clean_cadence,
                first_due_on.isoformat(),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        pack_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "portal_packs", pack_id, "PPACK")
        db.audit(
            conn,
            actor,
            "portal.pack_create",
            "portal_pack",
            pack_id,
            {"customer_id": customer_id, "cadence": clean_cadence},
        )
        return _pack_row(conn, pack_id)


def list_packs(
    db: Database, *, status: str | None = None, customer_id: int | None = None
) -> list[Row]:
    if status is not None:
        require_choice(status, PACK_STATUSES, field="pack status")
    return filtered_rows(
        db,
        "SELECT p.*, c.name AS customer_name FROM portal_packs p"
        " JOIN customers c ON c.id = p.customer_id",
        filters={"p.status = ?": status, "p.customer_id = ?": customer_id},
        suffix=" ORDER BY p.next_due_on, p.id",
    )


def get_pack(db: Database, pack_id: int) -> Row:
    with db.read() as conn:
        pack = _pack_row(conn, pack_id)
        pack["generations"] = fetch_all(
            conn,
            "SELECT * FROM portal_pack_generations WHERE pack_id = ?"
            " ORDER BY generated_on DESC, id DESC",
            (pack_id,),
        )
    pack["section_list"] = str(pack["sections"]).split(",")
    return pack


def _set_status(
    db: Database, *, actor: str, pack_id: int, status: str, allowed: tuple[str, ...]
) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        pack = _pack_row(conn, pack_id)
        require_status(
            pack,
            allowed,
            f"pack {pack['reference']} is {pack['status']}; it cannot become {status}",
            code="portal_pack_transition_invalid",
        )
        conn.execute("UPDATE portal_packs SET status = ? WHERE id = ?", (status, pack_id))
        db.audit(conn, actor, f"portal.pack_{status}", "portal_pack", pack_id)
        return _pack_row(conn, pack_id)


def pause_pack(db: Database, *, actor: str, pack_id: int) -> Row:
    return _set_status(db, actor=actor, pack_id=pack_id, status="paused", allowed=("active",))


def resume_pack(db: Database, *, actor: str, pack_id: int) -> Row:
    return _set_status(db, actor=actor, pack_id=pack_id, status="active", allowed=("paused",))


def archive_pack(db: Database, *, actor: str, pack_id: int) -> Row:
    return _set_status(
        db, actor=actor, pack_id=pack_id, status="archived", allowed=("active", "paused")
    )


def due_packs(db: Database, *, as_of: date) -> list[Row]:
    """Active packs due on or before ``as_of``, most overdue first."""
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT p.*, c.name AS customer_name FROM portal_packs p"
            " JOIN customers c ON c.id = p.customer_id"
            " WHERE p.status = 'active' AND p.next_due_on <= ?"
            " ORDER BY p.next_due_on, p.id",
            (as_of.isoformat(),),
        )


@dataclass(frozen=True)
class _SectionSpec:
    """One pack section: query, headings, row fields, money fields."""

    title: str
    columns: tuple[str, ...]
    query: str
    fields: tuple[str, ...]
    period: bool = False
    money_fields: frozenset[str] = frozenset()


_SECTION_SPECS: dict[str, _SectionSpec] = {
    "hires": _SectionSpec(
        "Current hires",
        ("Reference", "Status", "Start", "Expected end"),
        "SELECT reference, status, start_date, expected_end_date FROM hires"
        " WHERE customer_id = ? AND status IN ('reserved', 'on_hire', 'off_hired')"
        " ORDER BY start_date, id",
        ("reference", "status", "start_date", "expected_end_date"),
    ),
    "invoices": _SectionSpec(
        "Invoices issued in period",
        ("Reference", "Issued", "Due", "Total"),
        "SELECT reference, issued_on, due_on, total_cents FROM invoices"
        " WHERE customer_id = ? AND status = 'issued'"
        " AND issued_on BETWEEN ? AND ? ORDER BY issued_on, id",
        ("reference", "issued_on", "due_on", "total_cents"),
        period=True,
        money_fields=frozenset({"total_cents"}),
    ),
    "inspections": _SectionSpec(
        "Inspections in period",
        ("Hire", "Inspected", "Result", "Next due"),
        "SELECT h.reference AS hire_reference, i.inspected_on, i.result,"
        " i.next_due_date FROM inspections i JOIN hires h ON h.id = i.hire_id"
        " WHERE h.customer_id = ? AND i.inspected_on BETWEEN ? AND ?"
        " ORDER BY i.inspected_on, i.id",
        ("hire_reference", "inspected_on", "result", "next_due_date"),
        period=True,
    ),
    "requests": _SectionSpec(
        "Service requests in period",
        ("Reference", "Kind", "Priority", "Status", "Requested"),
        "SELECT reference, kind, priority, status, requested_on"
        " FROM service_requests WHERE customer_id = ?"
        " AND requested_on BETWEEN ? AND ? ORDER BY requested_on, id",
        ("reference", "kind", "priority", "status", "requested_on"),
        period=True,
    ),
    "balance": _SectionSpec(
        "Account balance",
        ("Open invoices", "Balance"),
        "SELECT COUNT(*) AS open_invoices,"
        " COALESCE(SUM(i.total_cents"
        " - COALESCE((SELECT SUM(amount_cents) FROM payments p"
        "   WHERE p.invoice_id = i.id), 0)"
        " - COALESCE((SELECT SUM(amount_cents) FROM credit_notes cn"
        "   WHERE cn.invoice_id = i.id), 0)), 0) AS balance_cents"
        " FROM invoices i WHERE i.customer_id = ? AND i.status = 'issued'",
        ("open_invoices", "balance_cents"),
        money_fields=frozenset({"balance_cents"}),
    ),
    "contracts": _SectionSpec(
        "Framework contracts",
        ("Reference", "Title", "Status", "Ends"),
        "SELECT reference, title, status, ends_on FROM contracts"
        " WHERE customer_id = ? AND status = 'active' ORDER BY ends_on, id",
        ("reference", "title", "status", "ends_on"),
    ),
}


def _section_data(
    conn: sqlite3.Connection,
    pack: Row,
    period_from: date,
    period_to: date,
    section_names: list[str] | None = None,
) -> list[Row]:
    customer_id = int(pack["customer_id"])
    sections: list[Row] = []
    for name in section_names or str(pack["sections"]).split(","):
        spec = _SECTION_SPECS[name]
        params: tuple[object, ...] = (customer_id,)
        if spec.period:
            params = (customer_id, period_from.isoformat(), period_to.isoformat())
        rows = fetch_all(conn, spec.query, params)
        sections.append(
            {
                "name": name,
                "title": spec.title,
                "columns": list(spec.columns),
                "rows": [
                    [
                        format_money(int(row[field]))
                        if field in spec.money_fields
                        else str(row[field])
                        for field in spec.fields
                    ]
                    for row in rows
                ],
            }
        )
    return sections


def manifest_hash(sections: list[Row]) -> str:
    canonical = json.dumps(sections, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _log_denied_generation(
    db: Database, *, actor: str, pack_id: int, grant_id: int, generated_on: date
) -> None:
    """Log a grant-denied generation, committed, before refusing.

    The denial is evidence, so it cannot live in the transaction
    that the refusal rolls back. The main generation transaction
    re-checks the grant under its write lock; this pre-check only
    decides whether a denial row is owed.
    """
    with db.transaction() as conn:
        pack = _pack_row(conn, pack_id)
        grant = grant_row(conn, grant_id)
        pack_sections = str(pack["sections"]).split(",")
        effective = permitted_sections(grant, pack_sections)
        reason = denial_reason(
            grant,
            as_of=generated_on,
            customer_id=int(pack["customer_id"]),
            sections=effective or pack_sections,
        )
        if reason is None and not effective:
            reason = (
                f"grant {grant['reference']} covers none of pack"
                f" {pack['reference']}'s sections ({pack['sections']})"
            )
        if reason is None:
            return
        record_access(
            db,
            conn,
            actor=actor,
            grant_id=grant_id,
            action="generate",
            outcome="denied",
            recorded_on=generated_on,
            sections=pack_sections,
            detail=reason,
            pack_id=pack_id,
        )
        db.audit(
            conn,
            actor,
            "portal.pack_generate_denied",
            "portal_pack",
            pack_id,
            {"grant_id": grant_id, "reason": reason},
        )
    raise ValidationError(reason, code="portal_grant_denied")


def generate_pack(
    db: Database,
    *,
    actor: str,
    pack_id: int,
    generated_on: date,
    grant_id: int | None = None,
) -> Row:
    """Generate one pack document and log it; record only, never sent."""
    actor = require_actor(actor)
    if grant_id is not None:
        _log_denied_generation(
            db, actor=actor, pack_id=pack_id, grant_id=grant_id, generated_on=generated_on
        )
    with db.transaction() as conn:
        pack = _pack_row(conn, pack_id)
        require_status(
            pack,
            ("active",),
            f"pack {pack['reference']} is {pack['status']}; only an active pack generates",
            code="portal_pack_not_active",
        )
        pack_sections = str(pack["sections"]).split(",")
        effective_sections = pack_sections
        grant = None
        if grant_id is not None:
            grant = grant_row(conn, grant_id)
            effective_sections = permitted_sections(grant, pack_sections)
            reason = denial_reason(
                grant,
                as_of=generated_on,
                customer_id=int(pack["customer_id"]),
                sections=effective_sections or pack_sections,
            )
            if reason is None and not effective_sections:
                reason = (
                    f"grant {grant['reference']} covers none of pack"
                    f" {pack['reference']}'s sections ({pack['sections']})"
                )
            if reason is not None:
                raise ValidationError(reason, code="portal_grant_denied")
        period_to = generated_on
        period_from = period_start(str(pack["cadence"]), period_to)
        sections = _section_data(conn, pack, period_from, period_to, effective_sections)
        digest = manifest_hash(sections)
        counts = {str(section["name"]): len(section["rows"]) for section in sections}
        cursor = conn.execute(
            "INSERT INTO portal_pack_generations (pack_id, generated_on, period_from,"
            " period_to, document_reference, manifest_sha256, section_counts,"
            " generated_by, generated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pack_id,
                generated_on.isoformat(),
                period_from.isoformat(),
                period_to.isoformat(),
                pack["reference"],
                digest,
                json.dumps(counts, sort_keys=True),
                actor,
                db.now_iso(),
            ),
        )
        generation_id = int(cursor.lastrowid or 0)
        due = date.fromisoformat(str(pack["next_due_on"]))
        advanced = due
        while advanced <= generated_on:
            advanced = next_due(str(pack["cadence"]), advanced)
        conn.execute(
            "UPDATE portal_packs SET last_generated_on = ?, next_due_on = ? WHERE id = ?",
            (generated_on.isoformat(), advanced.isoformat(), pack_id),
        )
        db.audit(
            conn,
            actor,
            "portal.pack_generate",
            "portal_pack",
            pack_id,
            {"generation_id": generation_id, "manifest_sha256": digest},
        )
        if grant is not None and grant_id is not None:
            record_access(
                db,
                conn,
                actor=actor,
                grant_id=grant_id,
                action="generate",
                outcome="allowed",
                recorded_on=generated_on,
                sections=effective_sections,
                pack_id=pack_id,
                generation_id=generation_id,
            )
        updated = _pack_row(conn, pack_id)
    document = portal_pack_document(
        db,
        pack=updated,
        customer_name=str(updated["customer_name"]),
        period_from=period_from,
        period_to=period_to,
        manifest_sha256=digest,
        sections=sections,
    )
    return {
        "pack": updated,
        "generation_id": generation_id,
        "generated_on": generated_on.isoformat(),
        "period_from": period_from.isoformat(),
        "period_to": period_to.isoformat(),
        "manifest_sha256": digest,
        "section_counts": counts,
        "next_due_on": updated["next_due_on"],
        "document": document,
        "sent": False,
        "grant_id": grant_id,
        "effective_sections": effective_sections,
        "withheld_sections": [name for name in pack_sections if name not in effective_sections],
    }
