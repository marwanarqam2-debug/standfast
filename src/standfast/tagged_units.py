"""Tagged units: named, scannable subsets of pooled stock.

A tag never creates stock. Registering one names a unit already in
the pool, and every scan that changes condition moves the pooled
counters in the same transaction, so the two views cannot drift:

* ``damage`` (in yard -> damaged) increments ``stock_damaged``;
* ``in`` from damaged (repaired) decrements it;
* ``lost`` increments ``stock_lost`` (and decrements damaged when
  the unit was damaged);
* ``found`` reverses a loss;
* ``retire`` removes the unit from ``stock_total`` altogether.

``out``/``in`` against a hire move no counters -- the hire line
already commits the quantity -- but a scan-out is refused when the
hire has no line for the component or already holds that many tagged
units, so tags cannot promise more than the hire took.
"""

from __future__ import annotations

import sqlite3

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_sku, require_text

TAGGED_STATUSES = ("in_yard", "on_hire", "damaged", "lost", "retired")
SCAN_EVENTS = ("register", "out", "in", "inspection", "damage", "lost", "found", "retire")

# event -> statuses it may start from
_ALLOWED: dict[str, tuple[str, ...]] = {
    "out": ("in_yard",),
    "in": ("on_hire", "damaged", "in_yard"),
    "inspection": ("in_yard", "on_hire", "damaged"),
    "damage": ("in_yard",),
    "lost": ("in_yard", "damaged"),
    "found": ("lost",),
    "retire": ("in_yard", "damaged"),
}


def unit_row(conn: sqlite3.Connection, unit_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT t.*, c.sku, c.name AS component_name, h.reference AS hire_reference,"
        " yl.code AS location_code"
        " FROM tagged_units t JOIN components c ON c.id = t.component_id"
        " LEFT JOIN hires h ON h.id = t.hire_id"
        " LEFT JOIN yard_locations yl ON yl.id = t.yard_location_id"
        " WHERE t.id = ?",
        (unit_id,),
    )
    if row is None:
        raise NotFoundError(f"tagged unit {unit_id} does not exist", code="tagged_unit_not_found")
    return row


def unit_by_code(conn: sqlite3.Connection, code: str) -> Row:
    row = fetch_one(conn, "SELECT id FROM tagged_units WHERE code = ?", (require_sku(code),))
    if row is None:
        raise NotFoundError(f"tagged unit {code} does not exist", code="tagged_unit_not_found")
    return unit_row(conn, int(row["id"]))


def _record_event(
    db: Database,
    conn: sqlite3.Connection,
    *,
    actor: str,
    unit_id: int,
    event: str,
    hire_id: int | None = None,
    yard_location_id: int | None = None,
    notes: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO scan_events"
        " (tagged_unit_id, event, hire_id, yard_location_id, notes, created_by, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (unit_id, event, hire_id, yard_location_id, notes, actor, db.now_iso()),
    )
    conn.execute(
        "UPDATE tagged_units SET last_scanned_at = ?, updated_by = ?, updated_at = ? WHERE id = ?",
        (db.now_iso(), actor, db.now_iso(), unit_id),
    )


def register_tagged_unit(
    db: Database,
    *,
    actor: str,
    code: str,
    sku: str,
    serial: str | None = None,
    yard_location_id: int | None = None,
    notes: str | None = None,
) -> Row:
    """Name one pooled unit. Refused when tags would exceed the pool."""
    actor = require_actor(actor)
    clean_code = require_sku(code)
    clean_sku = require_sku(sku)
    clean_serial = optional_text(serial, field="serial", max_length=100)
    with db.transaction() as conn:
        component = fetch_one(
            conn, "SELECT * FROM component_availability WHERE sku = ?", (clean_sku,)
        )
        if component is None:
            raise NotFoundError(f"component {clean_sku} does not exist", code="component_not_found")
        if fetch_one(conn, "SELECT id FROM tagged_units WHERE code = ?", (clean_code,)):
            raise ConflictError(f"tag code {clean_code} is already used", code="tag_code_taken")
        if clean_serial and fetch_one(
            conn, "SELECT id FROM tagged_units WHERE serial = ?", (clean_serial,)
        ):
            raise ConflictError(f"serial {clean_serial} is already tagged", code="serial_taken")
        if yard_location_id is not None and not fetch_one(
            conn, "SELECT id FROM yard_locations WHERE id = ?", (yard_location_id,)
        ):
            raise NotFoundError(
                f"yard location {yard_location_id} does not exist", code="location_not_found"
            )
        named = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM tagged_units"
            " WHERE component_id = ? AND status NOT IN ('lost', 'retired')",
            (component["id"],),
        )
        assert named is not None
        pool = int(component["stock_total"]) - int(component["stock_lost"])
        if int(named["n"]) >= pool:
            raise ConflictError(
                f"all {pool} pooled unit(s) of {clean_sku} are already tagged; "
                "a tag names stock, it does not create it",
                code="tag_exceeds_pool",
            )
        cursor = conn.execute(
            "INSERT INTO tagged_units"
            " (code, serial, component_id, yard_location_id, notes, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                clean_code,
                clean_serial,
                component["id"],
                yard_location_id,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        unit_id = int(cursor.lastrowid or 0)
        _record_event(
            db,
            conn,
            actor=actor,
            unit_id=unit_id,
            event="register",
            yard_location_id=yard_location_id,
        )
        db.audit(
            conn,
            actor=actor,
            action="tagged_unit.register",
            entity_type="tagged_unit",
            entity_id=unit_id,
            detail={"code": clean_code, "sku": clean_sku, "serial": clean_serial},
        )
        return unit_row(conn, unit_id)


def get_tagged_unit(db: Database, unit_id: int) -> Row:
    with db.read() as conn:
        unit = unit_row(conn, unit_id)
        unit["scan_events"] = fetch_all(
            conn,
            "SELECT * FROM scan_events WHERE tagged_unit_id = ? ORDER BY id",
            (unit_id,),
        )
        return unit


def list_tagged_units(
    db: Database, *, status: str | None = None, sku: str | None = None
) -> list[Row]:
    if status is not None and status not in TAGGED_STATUSES:
        raise ValidationError(
            f"status must be one of {', '.join(TAGGED_STATUSES)}", code="status_invalid"
        )
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT t.*, c.sku, c.name AS component_name, h.reference AS hire_reference"
            " FROM tagged_units t JOIN components c ON c.id = t.component_id"
            " LEFT JOIN hires h ON h.id = t.hire_id"
            " WHERE (? IS NULL OR t.status = ?) AND (? IS NULL OR c.sku = ?)"
            " ORDER BY t.code",
            (status, status, require_sku(sku) if sku else None, require_sku(sku) if sku else None),
        )


def _adjust_pool(
    conn: sqlite3.Connection, component_id: int, *, total: int = 0, damaged: int = 0, lost: int = 0
) -> None:
    conn.execute(
        "UPDATE components SET stock_total = stock_total + ?,"
        " stock_damaged = stock_damaged + ?, stock_lost = stock_lost + ? WHERE id = ?",
        (total, damaged, lost, component_id),
    )


def scan_tagged_unit(
    db: Database,
    *,
    actor: str,
    unit_id: int,
    event: str,
    hire_id: int | None = None,
    yard_location_id: int | None = None,
    notes: str | None = None,
) -> Row:
    """Record one scan and apply its state/pool effects atomically."""
    actor = require_actor(actor)
    clean_event = event.strip().lower()
    if clean_event not in _ALLOWED:
        raise ValidationError(
            f"scan event must be one of {', '.join(sorted(_ALLOWED))}",
            code="scan_event_invalid",
        )
    clean_notes = optional_text(notes, field="notes")
    with db.transaction() as conn:
        unit = unit_row(conn, unit_id)
        if unit["status"] not in _ALLOWED[clean_event]:
            raise StateError(
                f"unit {unit['code']} is {unit['status']}; cannot scan {clean_event}",
                code="scan_transition_invalid",
            )
        component_id = int(unit["component_id"])
        new_status = str(unit["status"])
        new_hire: int | None = unit["hire_id"]
        new_location: int | None = unit["yard_location_id"]
        if yard_location_id is not None and not fetch_one(
            conn, "SELECT id FROM yard_locations WHERE id = ?", (yard_location_id,)
        ):
            raise NotFoundError(
                f"yard location {yard_location_id} does not exist", code="location_not_found"
            )
        if clean_event == "out":
            if hire_id is None:
                raise ValidationError("scan out needs a hire", code="scan_hire_required")
            hire = fetch_one(conn, "SELECT * FROM hires WHERE id = ?", (hire_id,))
            if hire is None:
                raise NotFoundError(f"hire {hire_id} does not exist", code="hire_not_found")
            if hire["status"] not in ("reserved", "on_hire"):
                raise StateError(
                    f"hire {hire['reference']} is {hire['status']}; units go out on "
                    "reserved or on-hire hires",
                    code="scan_hire_not_live",
                )
            line = fetch_one(
                conn,
                "SELECT quantity FROM hire_lines WHERE hire_id = ? AND component_id = ?",
                (hire_id, component_id),
            )
            if line is None:
                raise ConflictError(
                    f"hire {hire['reference']} has no line for {unit['sku']}",
                    code="scan_no_hire_line",
                )
            already = fetch_one(
                conn,
                "SELECT COUNT(*) AS n FROM tagged_units"
                " WHERE hire_id = ? AND component_id = ? AND status = 'on_hire'",
                (hire_id, component_id),
            )
            assert already is not None
            if int(already["n"]) >= int(line["quantity"]):
                raise ConflictError(
                    f"hire {hire['reference']} already holds {already['n']} tagged "
                    f"unit(s) of {unit['sku']} against a line of {line['quantity']}",
                    code="scan_exceeds_hire_line",
                )
            new_status, new_hire, new_location = "on_hire", hire_id, None
        elif clean_event == "in":
            # From in_yard this is a relocation scan: same status,
            # new location, diary entry. From damaged it is the
            # repaired return; from on_hire the ordinary return.
            if unit["status"] == "in_yard" and yard_location_id is None:
                raise StateError(
                    f"unit {unit['code']} is already in the yard; "
                    "a relocation scan needs a location",
                    code="scan_transition_invalid",
                )
            if unit["status"] == "damaged":
                _adjust_pool(conn, component_id, damaged=-1)
            new_status, new_hire = "in_yard", None
            new_location = yard_location_id if yard_location_id is not None else new_location
        elif clean_event == "damage":
            component = fetch_one(
                conn, "SELECT * FROM component_availability WHERE id = ?", (component_id,)
            )
            assert component is not None
            if int(component["owned_available"]) <= 0:
                raise ConflictError(
                    f"no serviceable pooled unit of {unit['sku']} to mark damaged",
                    code="scan_damage_exceeds_pool",
                )
            _adjust_pool(conn, component_id, damaged=1)
            new_status = "damaged"
        elif clean_event == "lost":
            _adjust_pool(
                conn, component_id, lost=1, damaged=-1 if unit["status"] == "damaged" else 0
            )
            new_status, new_hire, new_location = "lost", None, None
        elif clean_event == "found":
            _adjust_pool(conn, component_id, lost=-1)
            new_status = "in_yard"
            new_location = yard_location_id
        elif clean_event == "retire":
            _adjust_pool(
                conn, component_id, total=-1, damaged=-1 if unit["status"] == "damaged" else 0
            )
            new_status, new_hire, new_location = "retired", None, None
        conn.execute(
            "UPDATE tagged_units SET status = ?, hire_id = ?, yard_location_id = ? WHERE id = ?",
            (new_status, new_hire, new_location, unit_id),
        )
        _record_event(
            db,
            conn,
            actor=actor,
            unit_id=unit_id,
            event=clean_event,
            hire_id=hire_id if clean_event == "out" else unit["hire_id"],
            yard_location_id=yard_location_id,
            notes=clean_notes,
        )
        db.audit(
            conn,
            actor=actor,
            action=f"tagged_unit.scan_{clean_event}",
            entity_type="tagged_unit",
            entity_id=unit_id,
            detail={"code": unit["code"], "from": unit["status"], "to": new_status},
        )
        return unit_row(conn, unit_id)


def rename_tagged_unit(db: Database, *, actor: str, unit_id: int, notes: str) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        unit = unit_row(conn, unit_id)
        conn.execute(
            "UPDATE tagged_units SET notes = ?, updated_by = ?, updated_at = ? WHERE id = ?",
            (require_text(notes, field="notes", max_length=500), actor, db.now_iso(), unit_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="tagged_unit.notes",
            entity_type="tagged_unit",
            entity_id=unit_id,
            detail={"code": unit["code"]},
        )
        return unit_row(conn, unit_id)


def register_tagged_range(
    db: Database,
    *,
    actor: str,
    code_prefix: str,
    start: int,
    count: int,
    sku: str,
    yard_location_id: int | None = None,
) -> list[Row]:
    """Register a numbered run of tags atomically (TAG-001..TAG-050).

    All-or-nothing: one taken code or a pool too small refuses the
    whole run, so a half-labelled batch never reaches the yard.
    """
    actor = require_actor(actor)
    prefix = require_text(code_prefix, field="code prefix", max_length=40).upper()
    if start < 0:
        raise ValidationError("start must not be negative", code="int_negative")
    if count <= 0 or count > 500:
        raise ValidationError("count must be between 1 and 500", code="count_out_of_range")
    codes = [f"{prefix}{start + offset:03d}" for offset in range(count)]
    with db.transaction() as conn:
        component = fetch_one(
            conn, "SELECT * FROM component_availability WHERE sku = ?", (require_sku(sku),)
        )
        if component is None:
            raise NotFoundError(f"component {sku} does not exist", code="component_not_found")
        named = fetch_one(
            conn,
            "SELECT COUNT(*) AS n FROM tagged_units"
            " WHERE component_id = ? AND status NOT IN ('lost', 'retired')",
            (component["id"],),
        )
        assert named is not None
        pool = int(component["stock_total"]) - int(component["stock_lost"])
        if int(named["n"]) + count > pool:
            raise ConflictError(
                f"registering {count} tags would name {int(named['n']) + count} of "
                f"{pool} pooled unit(s) of {sku}",
                code="tag_exceeds_pool",
            )
        wanted = set(codes)
        taken = sorted(
            str(row["code"])
            for row in fetch_all(
                conn,
                "SELECT code FROM tagged_units WHERE substr(code, 1, ?) = ?",
                (len(prefix), prefix),
            )
            if str(row["code"]) in wanted
        )
        if taken:
            raise ConflictError(
                f"tag code(s) already used: {', '.join(taken)}", code="tag_code_taken"
            )
        units: list[Row] = []
        for code in codes:
            cursor = conn.execute(
                "INSERT INTO tagged_units"
                " (code, component_id, yard_location_id, created_by, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (code, component["id"], yard_location_id, actor, db.now_iso()),
            )
            unit_id = int(cursor.lastrowid or 0)
            _record_event(
                db,
                conn,
                actor=actor,
                unit_id=unit_id,
                event="register",
                yard_location_id=yard_location_id,
            )
            units.append(unit_row(conn, unit_id))
        db.audit(
            conn,
            actor=actor,
            action="tagged_unit.register_range",
            entity_type="component",
            entity_id=int(component["id"]),
            detail={"sku": sku, "codes": [codes[0], codes[-1]], "count": count},
        )
        return units
