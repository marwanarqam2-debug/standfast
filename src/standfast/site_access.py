"""Site access items: keys, fobs, permits and passes, out and back."""

from __future__ import annotations

from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.site_ops import _require_member, _require_site
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_date_range,
    require_text,
)

ACCESS_KINDS = ("key", "fob", "permit", "pass", "other")


def _access_state(row: Row, as_of: date) -> str:
    if row["lost_on"]:
        return "lost"
    if row["returned_on"]:
        return "returned"
    if row["holder_member_id"] is not None:
        if row["due_back_on"] and as_of.isoformat() > str(row["due_back_on"]):
            return "overdue"
        return "issued"
    return "held"


def register_access_item(
    db: Database,
    *,
    actor: str,
    site_id: int,
    kind: str,
    label: str,
    reference: str | None = None,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(kind, ACCESS_KINDS, field="access item kind")
    clean_label = require_text(label, field="label")
    with db.transaction() as conn:
        _require_site(conn, site_id)
        cursor = conn.execute(
            "INSERT INTO site_access_items (site_id, kind, label, reference,"
            " notes, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                site_id,
                clean_kind,
                clean_label,
                optional_text(reference, field="reference", max_length=100),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        item_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="site.access.register",
            entity_type="site_access_item",
            entity_id=item_id,
            detail={"site_id": site_id, "kind": clean_kind, "label": clean_label},
        )
    return get_access_item(db, item_id)


def get_access_item(db: Database, item_id: int, *, as_of: date | None = None) -> Row:
    effective = as_of or date.today()
    with db.read() as conn:
        row = fetch_one(
            conn,
            "SELECT a.*, s.name AS site_name, m.name AS holder_name"
            " FROM site_access_items a JOIN sites s ON s.id = a.site_id"
            " LEFT JOIN crew_members m ON m.id = a.holder_member_id WHERE a.id = ?",
            (item_id,),
        )
    if row is None:
        raise NotFoundError(f"access item {item_id} does not exist", code="access_not_found")
    row["state"] = _access_state(row, effective)
    return row


def list_access_items(
    db: Database, *, site_id: int | None = None, as_of: date | None = None
) -> list[Row]:
    effective = as_of or date.today()
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT a.*, s.name AS site_name, m.name AS holder_name"
            " FROM site_access_items a JOIN sites s ON s.id = a.site_id"
            " LEFT JOIN crew_members m ON m.id = a.holder_member_id"
            " WHERE (? IS NULL OR a.site_id = ?) ORDER BY s.name, a.kind, a.label",
            (site_id, site_id),
        )
    for row in rows:
        row["state"] = _access_state(row, effective)
    return rows


def issue_access_item(
    db: Database,
    *,
    actor: str,
    item_id: int,
    member_id: int,
    issued_on: date,
    due_back_on: date | None = None,
) -> Row:
    actor = require_actor(actor)
    if due_back_on is not None:
        require_date_range(
            issued_on, due_back_on, start_field="issued date", end_field="due back date"
        )
    with db.transaction() as conn:
        row = fetch_one(conn, "SELECT * FROM site_access_items WHERE id = ?", (item_id,))
        if row is None:
            raise NotFoundError(f"access item {item_id} does not exist", code="access_not_found")
        member = _require_member(conn, member_id)
        if row["lost_on"]:
            raise StateError(f"{row['label']} is recorded lost", code="access_lost")
        if row["holder_member_id"] is not None and not row["returned_on"]:
            raise ConflictError(
                f"{row['label']} is already issued to member {row['holder_member_id']}",
                code="access_already_issued",
            )
        conn.execute(
            "UPDATE site_access_items SET holder_member_id = ?, issued_on = ?,"
            " due_back_on = ?, returned_on = NULL WHERE id = ?",
            (
                member_id,
                issued_on.isoformat(),
                due_back_on.isoformat() if due_back_on else None,
                item_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="site.access.issue",
            entity_type="site_access_item",
            entity_id=item_id,
            detail={"member_id": member_id, "member_name": member["name"]},
        )
    return get_access_item(db, item_id, as_of=issued_on)


def return_access_item(db: Database, *, actor: str, item_id: int, returned_on: date) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = fetch_one(conn, "SELECT * FROM site_access_items WHERE id = ?", (item_id,))
        if row is None:
            raise NotFoundError(f"access item {item_id} does not exist", code="access_not_found")
        if row["holder_member_id"] is None or row["returned_on"]:
            raise StateError(f"{row['label']} is not issued out", code="access_not_issued")
        if returned_on.isoformat() < str(row["issued_on"]):
            raise ValidationError("return cannot predate issue", code="access_return_date")
        conn.execute(
            "UPDATE site_access_items SET returned_on = ? WHERE id = ?",
            (returned_on.isoformat(), item_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="site.access.return",
            entity_type="site_access_item",
            entity_id=item_id,
            detail={"holder_member_id": row["holder_member_id"]},
        )
    return get_access_item(db, item_id, as_of=returned_on)


def report_access_lost(
    db: Database, *, actor: str, item_id: int, lost_on: date, reason: str
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="lost reason")
    with db.transaction() as conn:
        row = fetch_one(conn, "SELECT * FROM site_access_items WHERE id = ?", (item_id,))
        if row is None:
            raise NotFoundError(f"access item {item_id} does not exist", code="access_not_found")
        if row["lost_on"]:
            raise StateError(f"{row['label']} is already recorded lost", code="access_lost")
        if row["returned_on"]:
            raise StateError(
                f"{row['label']} was returned; it cannot then be lost",
                code="access_returned",
            )
        conn.execute(
            "UPDATE site_access_items SET lost_on = ?, lost_reason = ? WHERE id = ?",
            (lost_on.isoformat(), clean_reason, item_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="site.access.lost",
            entity_type="site_access_item",
            entity_id=item_id,
            detail={"reason": clean_reason, "holder_member_id": row["holder_member_id"]},
        )
    return get_access_item(db, item_id, as_of=lost_on)


def access_overdue_report(db: Database, *, as_of: date) -> list[Row]:
    return [row for row in list_access_items(db, as_of=as_of) if row["state"] == "overdue"]
