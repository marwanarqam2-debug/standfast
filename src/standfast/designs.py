"""Saved designs: persistence, revision, comparison, traceability.

A saved design freezes the spec and the computed result together.
Revising never edits in place: it inserts the next revision and
supersedes the old row, so a quote raised from revision 1 can still
be audited after revision 2 exists. Finalising locks a design as
the one to build from; a superseded or final design cannot be
revised further -- revise the current draft, or save a new design.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from standfast.design_kinds import DESIGN_KINDS, compute_design
from standfast.errors import NotFoundError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, filtered_rows, require_row
from standfast.validate import require_actor, require_text

DESIGN_STATUSES = ("draft", "final", "superseded")


def parse_spec_json(raw: str) -> dict[str, Any]:
    """A design spec (or template overrides) as a JSON object.

    One parser for save, revise and template instantiation: junk
    and non-objects refuse with the same code everywhere.
    """
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"--spec-json is not valid JSON: {exc}", code="spec_json_invalid"
        ) from None
    if not isinstance(parsed, dict):
        raise ValidationError("--spec-json must be a JSON object", code="spec_json_invalid")
    return parsed


def present_design(row: Row) -> Row:
    presented = dict(row)
    presented["spec"] = json.loads(str(row["spec_json"]))
    presented["result"] = json.loads(str(row["result_json"]))
    del presented["spec_json"]
    del presented["result_json"]
    return presented


def design_row(conn: sqlite3.Connection, design_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM designs WHERE id = ?",
        (design_id,),
        f"design {design_id} does not exist",
        code="design_not_found",
    )


def check_design_links(
    conn: sqlite3.Connection, *, customer_id: int | None, site_id: int | None
) -> None:
    if (
        customer_id is not None
        and fetch_one(conn, "SELECT id FROM customers WHERE id = ?", (customer_id,)) is None
    ):
        raise NotFoundError(f"customer {customer_id} does not exist", code="customer_not_found")
    if site_id is not None:
        site = fetch_one(conn, "SELECT id, customer_id FROM sites WHERE id = ?", (site_id,))
        if site is None:
            raise NotFoundError(f"site {site_id} does not exist", code="site_not_found")
        if customer_id is not None and int(site["customer_id"]) != customer_id:
            raise ValidationError(
                f"site {site_id} does not belong to customer {customer_id}",
                code="design_site_customer_mismatch",
            )


def insert_design(
    db: Database,
    conn: sqlite3.Connection,
    *,
    actor: str,
    name: str,
    kind: str,
    spec: dict[str, Any],
    revision: int,
    parent_design_id: int | None,
    customer_id: int | None,
    site_id: int | None,
    notes: str | None,
) -> Row:
    result = compute_design(kind, spec)
    cursor = conn.execute(
        "INSERT INTO designs (reference, name, kind, spec_json, result_json, revision,"
        " parent_design_id, customer_id, site_id, notes, created_by, created_at)"
        " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            name,
            result.kind,
            json.dumps(spec, sort_keys=True),
            json.dumps(result.as_dict(), sort_keys=True),
            revision,
            parent_design_id,
            customer_id,
            site_id,
            notes,
            actor,
            db.now_iso(),
        ),
    )
    design_id = int(cursor.lastrowid or 0)
    assign_reference(conn, "designs", design_id, "DS")
    db.audit(
        conn,
        actor,
        "design.save",
        "design",
        design_id,
        {"kind": result.kind, "revision": revision, "name": name},
    )
    return present_design(design_row(conn, design_id))


def save_design(
    db: Database,
    *,
    actor: str,
    name: str,
    kind: str,
    spec: dict[str, Any],
    customer_id: int | None = None,
    site_id: int | None = None,
    notes: str | None = None,
) -> Row:
    """Compute and save a design as revision 1, status draft."""
    actor = require_actor(actor)
    clean_name = require_text(name, field="design name")
    with db.transaction() as conn:
        check_design_links(conn, customer_id=customer_id, site_id=site_id)
        return insert_design(
            db,
            conn,
            actor=actor,
            name=clean_name,
            kind=kind,
            spec=spec,
            revision=1,
            parent_design_id=None,
            customer_id=customer_id,
            site_id=site_id,
            notes=notes,
        )


def get_design(db: Database, design_id: int) -> Row:
    with db.read() as conn:
        return present_design(design_row(conn, design_id))


def list_designs(
    db: Database,
    *,
    status: str | None = None,
    kind: str | None = None,
    customer_id: int | None = None,
) -> list[Row]:
    if status is not None and status not in DESIGN_STATUSES:
        raise ValidationError(
            f"design status must be one of {', '.join(DESIGN_STATUSES)}: {status!r}",
            code="design_status_invalid",
        )
    if kind is not None and kind not in DESIGN_KINDS:
        raise ValidationError(f"unknown design kind: {kind!r}", code="design_kind_invalid")
    rows = filtered_rows(
        db,
        "SELECT * FROM designs",
        filters={"status = ?": status, "kind = ?": kind, "customer_id = ?": customer_id},
        suffix=" ORDER BY id",
    )
    return [present_design(row) for row in rows]


def revise_design(
    db: Database,
    *,
    actor: str,
    design_id: int,
    spec: dict[str, Any],
    name: str | None = None,
) -> Row:
    """Insert the next revision and supersede the current draft.

    The kind cannot change across revisions -- a birdcage revised
    into a cantilever is a new design, not a revision -- and only a
    draft can be revised, so a finalised design stays final.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        current = design_row(conn, design_id)
        if current["status"] != "draft":
            raise ValidationError(
                f"design {design_id} is {current['status']}; only a draft can be revised",
                code="design_not_draft",
            )
        revised = insert_design(
            db,
            conn,
            actor=actor,
            name=require_text(name, field="design name") if name else str(current["name"]),
            kind=str(current["kind"]),
            spec=spec,
            revision=int(current["revision"]) + 1,
            parent_design_id=design_id,
            customer_id=current["customer_id"],
            site_id=current["site_id"],
            notes=current["notes"],
        )
        conn.execute("UPDATE designs SET status = 'superseded' WHERE id = ?", (design_id,))
        db.audit(
            conn,
            actor,
            "design.revise",
            "design",
            int(revised["id"]),
            {"supersedes": design_id, "revision": revised["revision"]},
        )
        return revised


def finalise_design(db: Database, *, actor: str, design_id: int) -> Row:
    """Lock a draft design as final; final designs are not revised."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        current = design_row(conn, design_id)
        if current["status"] != "draft":
            raise ValidationError(
                f"design {design_id} is {current['status']}; only a draft can be finalised",
                code="design_not_draft",
            )
        conn.execute(
            "UPDATE designs SET status = 'final', finalised_by = ?, finalised_at = ? WHERE id = ?",
            (actor, db.now_iso(), design_id),
        )
        db.audit(
            conn, actor, "design.finalise", "design", design_id, {"reference": current["reference"]}
        )
        return present_design(design_row(conn, design_id))


def compare_designs(db: Database, left_id: int, right_id: int) -> Row:
    """Diff two saved designs item by item and total by total."""
    with db.read() as conn:
        left = present_design(design_row(conn, left_id))
        right = present_design(design_row(conn, right_id))
    left_items = {item["key"]: item for item in left["result"]["items"]}
    right_items = {item["key"]: item for item in right["result"]["items"]}
    items = []
    for key in sorted(set(left_items) | set(right_items)):
        left_qty = int(left_items.get(key, {}).get("quantity", 0))
        right_qty = int(right_items.get(key, {}).get("quantity", 0))
        if left_qty != right_qty:
            items.append(
                {
                    "key": key,
                    "label": (right_items.get(key) or left_items[key])["label"],
                    "left_quantity": left_qty,
                    "right_quantity": right_qty,
                    "difference": right_qty - left_qty,
                }
            )
    totals = {}
    for field in (
        "total_components",
        "total_weight_kg",
        "erection_crew_hours",
        "dismantle_crew_hours",
        "platform_area_m2",
        "imposed_load_kg",
    ):
        left_value = left["result"][field]
        right_value = right["result"][field]
        totals[field] = {
            "left": left_value,
            "right": right_value,
            "difference": round(right_value - left_value, 2),
        }
    return {
        "left": {
            "id": left["id"],
            "reference": left["reference"],
            "kind": left["kind"],
            "revision": left["revision"],
        },
        "right": {
            "id": right["id"],
            "reference": right["reference"],
            "kind": right["kind"],
            "revision": right["revision"],
        },
        "same_kind": left["kind"] == right["kind"],
        "item_differences": items,
        "totals": totals,
    }


def design_traceability(db: Database, design_id: int) -> Row:
    """The chain from a design to the quotes and hires raised from it."""
    with db.read() as conn:
        design = present_design(design_row(conn, design_id))
        quotes = fetch_all(
            conn,
            "SELECT id, reference, status, customer_id, converted_hire_id"
            " FROM quotes WHERE design_id = ? ORDER BY id",
            (design_id,),
        )
        hires = fetch_all(
            conn,
            "SELECT id, reference, status, customer_id FROM hires WHERE design_id = ? ORDER BY id",
            (design_id,),
        )
        revisions = fetch_all(
            conn,
            "SELECT id, reference, revision, status FROM designs"
            " WHERE id = ? OR parent_design_id = ? ORDER BY revision",
            (design_id, design_id),
        )
    return {
        "design": {
            "id": design["id"],
            "reference": design["reference"],
            "name": design["name"],
            "kind": design["kind"],
            "revision": design["revision"],
            "status": design["status"],
        },
        "revisions": revisions,
        "quotes": quotes,
        "hires": hires,
    }
