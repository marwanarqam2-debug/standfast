"""Waste streams and consignments: what left the yard, with whom.

A consignment is the transfer-note record: stream, weight, carrier,
destination and cost, optionally tied to the yard it left and the
incident that produced it. Hazardous streams demand a carrier
licence and a transfer-note reference -- the two fields an auditor
asks for first -- and refuse to record without them. Mistakes are
voided with a reason, never deleted, and void rows drop out of
every total.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal, InvalidOperation

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import (
    Database,
    Row,
    fetch_all,
    fetch_one,
    fetch_required,
    require_row,
    transition_row,
)
from standfast.validate import optional_text, require_actor, require_choice, require_text

WASTE_CATEGORIES = (
    "timber",
    "metal",
    "plastic",
    "cardboard",
    "general",
    "hazardous",
    "liquid",
    "electrical",
    "soil",
    "other",
)
DESTINATION_TYPES = ("recycling", "reuse", "landfill", "incineration", "treatment", "transfer")
# Destinations that count as diverted from landfill in reports.
DIVERTED_TYPES = ("recycling", "reuse")


def parse_weight_kg(text: str) -> int:
    """Kilograms (up to 3 decimals) to exact grams; finer is refused."""
    cleaned = text.strip()
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValidationError(
            f"weight must be kilograms like 1250.5: {text!r}", code="weight_invalid"
        ) from None
    if not value.is_finite() or value <= 0:
        raise ValidationError(f"weight must be positive: {text!r}", code="weight_invalid")
    grams = value * 1000
    if grams != grams.to_integral_value():
        raise ValidationError(
            f"weight has a fraction of a gram: {text!r}", code="weight_fractional_gram"
        )
    return int(grams)


def stream_row(conn: sqlite3.Connection, code: str) -> Row:
    return require_row(
        conn,
        "SELECT * FROM waste_streams WHERE code = ?",
        (code.strip().upper(),),
        f"waste stream {code} does not exist",
        code="waste_stream_not_found",
    )


def create_stream(
    db: Database,
    *,
    actor: str,
    code: str,
    name: str,
    category: str,
    hazardous: bool = False,
    recyclable: bool = False,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_code = require_text(code, field="stream code", max_length=32).upper()
    clean_name = require_text(name, field="stream name")
    clean_category = require_choice(category, WASTE_CATEGORIES, field="waste category")
    if clean_category == "hazardous" and not hazardous:
        raise ValidationError(
            "a hazardous-category stream must be flagged hazardous",
            code="waste_hazardous_flag",
        )
    with db.transaction() as conn:
        existing = fetch_one(conn, "SELECT id FROM waste_streams WHERE code = ?", (clean_code,))
        if existing is not None:
            raise ConflictError(
                f"waste stream {clean_code} already exists", code="waste_stream_exists"
            )
        cursor = conn.execute(
            "INSERT INTO waste_streams (code, name, category, hazardous, recyclable,"
            " notes, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_code,
                clean_name,
                clean_category,
                int(hazardous),
                int(recyclable),
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        stream_id = int(cursor.lastrowid or 0)
        db.audit(
            conn, actor, "waste.stream_create", "waste_stream", stream_id, {"code": clean_code}
        )
        row = fetch_required(conn, "SELECT * FROM waste_streams WHERE id = ?", (stream_id,))
    return row


def set_stream_status(db: Database, *, actor: str, code: str, status: str) -> Row:
    status = require_choice(status, ("active", "retired"), field="stream status")
    with db.read() as conn:
        stream_id = int(stream_row(conn, code)["id"])
    return transition_row(
        db,
        actor,
        "waste_streams",
        stream_id,
        lambda conn, row_id: require_row(
            conn,
            "SELECT * FROM waste_streams WHERE id = ?",
            (row_id,),
            f"waste stream {code} does not exist",
            code="waste_stream_not_found",
        ),
        ("active", "retired"),
        {"status": status},
        action="waste.stream_status",
        entity_type="waste_stream",
        code="waste_stream_state_invalid",
        message=lambda row: f"waste stream {row['code']} is {row['status']}",
        detail={"status": status},
    )


def list_streams(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        status = require_choice(status, ("active", "retired"), field="stream status")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT * FROM waste_streams WHERE (? IS NULL OR status = ?) ORDER BY code",
            (status, status),
        )


def record_consignment(
    db: Database,
    *,
    actor: str,
    stream_code: str,
    carrier_name: str,
    destination: str,
    destination_type: str,
    weight_grams: int,
    consigned_on: date,
    yard_id: int | None = None,
    incident_id: int | None = None,
    carrier_licence: str | None = None,
    transfer_note_ref: str | None = None,
    cost_cents: int = 0,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    carrier = require_text(carrier_name, field="carrier name")
    destination_name = require_text(destination, field="destination")
    clean_type = require_choice(destination_type, DESTINATION_TYPES, field="destination type")
    if weight_grams <= 0:
        raise ValidationError("weight must be positive", code="weight_invalid")
    require_non_negative_cents(cost_cents, field="consignment cost")
    licence = optional_text(carrier_licence, field="carrier licence", max_length=100)
    note_ref = optional_text(transfer_note_ref, field="transfer note reference", max_length=100)
    with db.transaction() as conn:
        stream = stream_row(conn, stream_code)
        if stream["status"] != "active":
            raise ConflictError(
                f"waste stream {stream_code} is retired", code="waste_stream_retired"
            )
        if stream["hazardous"] and (licence is None or note_ref is None):
            raise ValidationError(
                "hazardous consignments need a carrier licence and a transfer-note reference",
                code="waste_hazardous_evidence",
            )
        if (
            yard_id is not None
            and fetch_one(conn, "SELECT id FROM yards WHERE id = ?", (yard_id,)) is None
        ):
            raise NotFoundError(f"yard {yard_id} does not exist", code="yard_not_found")
        if (
            incident_id is not None
            and fetch_one(conn, "SELECT id FROM incidents WHERE id = ?", (incident_id,)) is None
        ):
            raise NotFoundError(f"incident {incident_id} does not exist", code="incident_not_found")
        cursor = conn.execute(
            "INSERT INTO waste_consignments (reference, stream_id, yard_id, incident_id,"
            " carrier_name, carrier_licence, destination, destination_type, weight_grams,"
            " consigned_on, transfer_note_ref, cost_cents, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                stream["id"],
                yard_id,
                incident_id,
                carrier,
                licence,
                destination_name,
                clean_type,
                weight_grams,
                consigned_on.isoformat(),
                note_ref,
                cost_cents,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        consignment_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "waste_consignments", consignment_id, "WST")
        db.audit(
            conn,
            actor,
            "waste.consignment_record",
            "waste_consignment",
            consignment_id,
            {"stream": stream["code"], "weight_grams": weight_grams},
        )
    return get_consignment(db, consignment_id)


def get_consignment(db: Database, consignment_id: int) -> Row:
    with db.read() as conn:
        row = fetch_one(
            conn,
            "SELECT w.*, s.code AS stream_code, s.name AS stream_name,"
            " s.category AS stream_category, s.hazardous AS hazardous"
            " FROM waste_consignments w JOIN waste_streams s ON s.id = w.stream_id"
            " WHERE w.id = ?",
            (consignment_id,),
        )
    if row is None:
        raise NotFoundError(
            f"waste consignment {consignment_id} does not exist", code="waste_consignment_not_found"
        )
    return row


def list_consignments(
    db: Database,
    *,
    stream_code: str | None = None,
    status: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[Row]:
    if status is not None:
        status = require_choice(status, ("recorded", "void"), field="consignment status")
    code = stream_code.strip().upper() if stream_code else None
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT w.*, s.code AS stream_code FROM waste_consignments w"
            " JOIN waste_streams s ON s.id = w.stream_id"
            " WHERE (? IS NULL OR s.code = ?) AND (? IS NULL OR w.status = ?)"
            " AND (? IS NULL OR w.consigned_on >= ?) AND (? IS NULL OR w.consigned_on <= ?)"
            " ORDER BY w.consigned_on, w.id",
            (
                code,
                code,
                status,
                status,
                from_date.isoformat() if from_date else None,
                from_date.isoformat() if from_date else None,
                to_date.isoformat() if to_date else None,
                to_date.isoformat() if to_date else None,
            ),
        )


def void_consignment(
    db: Database, *, actor: str, consignment_id: int, voided_on: date, reason: str
) -> Row:
    actor = require_actor(actor)
    reason = require_text(reason, field="void reason")
    with db.transaction() as conn:
        row = fetch_one(conn, "SELECT * FROM waste_consignments WHERE id = ?", (consignment_id,))
        if row is None:
            raise NotFoundError(
                f"waste consignment {consignment_id} does not exist",
                code="waste_consignment_not_found",
            )
        if row["status"] != "recorded":
            raise StateError("consignment is already void", code="waste_already_void")
        conn.execute(
            "UPDATE waste_consignments SET status = 'void', void_reason = ?,"
            " voided_on = ? WHERE id = ?",
            (reason, voided_on.isoformat(), consignment_id),
        )
        db.audit(
            conn,
            actor,
            "waste.consignment_void",
            "waste_consignment",
            consignment_id,
            {"reason": reason},
        )
    return get_consignment(db, consignment_id)
