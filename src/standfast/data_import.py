"""Import customers, components and suppliers from CSV or JSON.

Semantics, stated once and tested:

* The whole file runs in one transaction with a savepoint per row.
  A row that fails validation or a domain rule rolls back only
  itself; the rows before and after it still apply, and the report
  names every failure by row number with a typed code. A crash or an
  unexpected error rolls back the whole file -- a half-imported
  catalogue with no report is the one outcome never allowed.
* Partial success is a negative answer: the report carries
  ``exit_code`` 1 when any row failed, 0 when every row applied or
  was explicitly skipped.
* Duplicates are explicit. ``refuse`` (the default) fails a row whose
  identity already exists, ``skip`` leaves the existing record alone,
  ``update`` applies the fields present in the row. Identity is the
  customer or supplier name (case-insensitive) or the component SKU.
  Rows later in the same file see rows earlier in it, so a repeated
  identity inside one file follows the same mode.
* A dry run executes the identical code inside a transaction that is
  then rolled back, so its report is what a real run would do --
  including domain rules a field-level check cannot see.
* Rows go through the domain services (create/update/status), so
  validation and audit apply exactly as if typed at the CLI. The one
  exception is a component's stock pools, which are set together
  under a final-state check and audited as an import correction.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from standfast.catalogue import create_customer, set_customer_status, update_customer
from standfast.components import (
    create_component,
    set_component_status,
    update_component,
)
from standfast.errors import ConflictError, NotFoundError, StandfastError, ValidationError
from standfast.import_fields import (
    FIELD_SPECS,
    IDENTITY_FIELD,
    coerce_row,
    parse_import_text,
    require_duplicate_mode,
    require_import_entity,
)
from standfast.notifications import (
    set_contact_preferences,
)
from standfast.pricing import set_customer_pricing
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.suppliers import create_supplier, set_supplier_status, update_supplier
from standfast.validate import require_actor, require_sku


class _RowFailure(Exception):
    """One row's typed errors; the savepoint rolls the row back."""

    def __init__(self, errors: list[dict[str, Any]]) -> None:
        super().__init__(errors[0]["message"] if errors else "row failed")
        self.errors = errors


class _DryRunRollback(Exception):
    pass


def import_rows(
    db: Database,
    *,
    actor: str,
    entity: str,
    rows: list[tuple[int, dict[str, Any]]],
    on_duplicate: str = "refuse",
    dry_run: bool = False,
    source_name: str | None = None,
) -> Row:
    """Apply parsed import rows and return the full report."""
    actor = require_actor(actor)
    require_import_entity(entity)
    require_duplicate_mode(on_duplicate)
    report: Row = {
        "entity": entity,
        "dry_run": dry_run,
        "on_duplicate": on_duplicate,
        "source": source_name,
        "total_rows": len(rows),
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "failed": 0,
        "rows": [],
        "errors": [],
        "exit_code": 0,
    }
    try:
        with db.transaction() as conn:
            for row_number, raw in rows:
                conn.execute("SAVEPOINT import_row")
                try:
                    outcome = _apply_row(
                        db, conn, actor=actor, entity=entity, raw=raw, on_duplicate=on_duplicate
                    )
                except _RowFailure as failure:
                    conn.execute("ROLLBACK TO import_row")
                    conn.execute("RELEASE import_row")
                    report["failed"] += 1
                    for error in failure.errors:
                        report["errors"].append({"row": row_number, **error})
                    report["rows"].append({"row": row_number, "action": "failed"})
                    continue
                except StandfastError as exc:
                    conn.execute("ROLLBACK TO import_row")
                    conn.execute("RELEASE import_row")
                    report["failed"] += 1
                    report["errors"].append(
                        {"row": row_number, "code": exc.code, "message": exc.message}
                    )
                    report["rows"].append({"row": row_number, "action": "failed"})
                    continue
                conn.execute("RELEASE import_row")
                report[outcome["action"]] += 1
                report["rows"].append({"row": row_number, **outcome})
            if dry_run:
                raise _DryRunRollback
            db.audit(
                conn,
                actor=actor,
                action="data.import",
                entity_type="import",
                entity_id=None,
                detail={
                    "entity": entity,
                    "source": source_name,
                    "on_duplicate": on_duplicate,
                    "total_rows": report["total_rows"],
                    "created": report["created"],
                    "updated": report["updated"],
                    "skipped": report["skipped"],
                    "failed": report["failed"],
                },
            )
    except _DryRunRollback:
        pass
    report["exit_code"] = 1 if report["failed"] else 0
    return report


def import_file(
    db: Database,
    *,
    actor: str,
    entity: str,
    path: str | Path,
    format: str | None = None,
    on_duplicate: str = "refuse",
    dry_run: bool = False,
) -> Row:
    """Import one CSV or JSON file; format inferred from the suffix."""
    source = Path(path)
    if format is None:
        suffix = source.suffix.lower().lstrip(".")
        if suffix not in ("csv", "json"):
            raise ValidationError(
                f"cannot infer import format from {source.name!r}; use --format csv|json",
                code="import_format_unknown",
            )
        format = suffix
    try:
        text = source.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise NotFoundError(
            f"import file {source} does not exist", code="import_file_not_found"
        ) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise ValidationError(
            f"cannot read import file {source}: {exc}", code="import_file_unreadable"
        ) from exc
    rows = parse_import_text(entity, text, format=format)
    return import_rows(
        db,
        actor=actor,
        entity=entity,
        rows=rows,
        on_duplicate=on_duplicate,
        dry_run=dry_run,
        source_name=source.name,
    )


def _apply_row(
    db: Database,
    conn: sqlite3.Connection,
    *,
    actor: str,
    entity: str,
    raw: dict[str, Any],
    on_duplicate: str,
) -> Row:
    values, errors = coerce_row(entity, raw)
    if errors:
        raise _RowFailure(errors)
    identity_field = IDENTITY_FIELD[entity]
    identity = str(values[identity_field]).strip()
    existing = _find_existing(conn, entity, identity)
    if existing is not None:
        if on_duplicate == "skip":
            return {"action": "skipped", "id": existing["id"], "identity": identity}
        if on_duplicate == "refuse":
            raise ConflictError(
                f"{entity[:-1]} {identity!r} already exists (id {existing['id']}); "
                "use --on-duplicate skip or update",
                code="import_duplicate",
            )
        updated = _update_existing(
            db, conn, actor=actor, entity=entity, existing=existing, values=values
        )
        return {"action": "updated", "id": updated["id"], "identity": identity}
    missing = [
        field.name for field in FIELD_SPECS[entity] if field.required and field.name not in values
    ]
    if missing:
        raise _RowFailure(
            [
                {
                    "code": "import_field_missing",
                    "field": name,
                    "message": f"{name} is required to create a {entity[:-1]}",
                }
                for name in missing
            ]
        )
    created = _create(db, conn, actor=actor, entity=entity, values=values)
    return {"action": "created", "id": created["id"], "identity": identity}


def _find_existing(conn: sqlite3.Connection, entity: str, identity: str) -> Row | None:
    if entity == "components":
        return fetch_one(conn, "SELECT * FROM components WHERE sku = ?", (require_sku(identity),))
    table = "customers" if entity == "customers" else "suppliers"
    matches = fetch_all(
        conn,
        f"SELECT * FROM {table} WHERE name = ? COLLATE NOCASE ORDER BY id",  # noqa: S608
        (identity,),
    )
    if len(matches) > 1:
        raise ConflictError(
            f"{len(matches)} {entity} are named {identity!r}; the import identity is ambiguous",
            code="import_identity_ambiguous",
        )
    return matches[0] if matches else None


def _with_defaults(entity: str, values: dict[str, Any]) -> dict[str, Any]:
    merged = {
        field.name: field.default for field in FIELD_SPECS[entity] if field.default is not None
    }
    merged.update(values)
    return merged


_CUSTOMER_PRICING_FIELDS = (
    "pricing_tier",
    "discount_basis_points",
    "contact_channel",
    "notifications_opt_out",
)


def _apply_customer_pricing(
    db: Database, *, actor: str, customer_id: int, values: dict[str, Any]
) -> Row:
    """Apply imported pricing/contact fields through their services."""
    row = set_customer_pricing(
        db,
        actor=actor,
        customer_id=customer_id,
        pricing_tier=values.get("pricing_tier"),
        discount_basis_points=values.get("discount_basis_points"),
    )
    opt_out = values.get("notifications_opt_out")
    if opt_out is not None and opt_out not in (0, 1):
        raise ValidationError(
            f"notifications_opt_out must be 0 or 1: {opt_out}",
            code="import_field_choice",
        )
    return (
        set_contact_preferences(
            db,
            actor=actor,
            customer_id=customer_id,
            contact_channel=values.get("contact_channel"),
            notifications_opt_out=None if opt_out is None else bool(opt_out),
        )
        or row
    )


def _create(
    db: Database, conn: sqlite3.Connection, *, actor: str, entity: str, values: dict[str, Any]
) -> Row:
    data = _with_defaults(entity, values)
    if entity == "customers":
        row = create_customer(
            db,
            actor=actor,
            name=data["name"],
            contact_name=data.get("contact_name"),
            email=data.get("email"),
            phone=data.get("phone"),
            address=data.get("address"),
            credit_limit_cents=data["credit_limit_cents"],
            payment_terms_days=data["payment_terms_days"],
        )
        row = _apply_customer_pricing(db, actor=actor, customer_id=int(row["id"]), values=data)
        if data["status"] != "active":
            row = set_customer_status(
                db, actor=actor, customer_id=int(row["id"]), status=data["status"]
            )
        return row
    if entity == "suppliers":
        row = create_supplier(
            db,
            actor=actor,
            name=data["name"],
            contact_name=data.get("contact_name"),
            email=data.get("email"),
            phone=data.get("phone"),
            address=data.get("address"),
            payment_terms_days=data["payment_terms_days"],
            notes=data.get("notes"),
        )
        if data["status"] != "active":
            row = set_supplier_status(
                db, actor=actor, supplier_id=int(row["id"]), status=data["status"]
            )
        return row
    # components
    _check_stock_pools(
        stock_total=data["stock_total"],
        stock_damaged=data["stock_damaged"],
        stock_lost=data["stock_lost"],
        stock_quarantined=data["stock_quarantined"],
        committed=0,
        sku=data["sku"],
    )
    row = create_component(
        db,
        actor=actor,
        sku=data["sku"],
        name=data["name"],
        category=data["category"],
        stock_total=data["stock_total"],
        weekly_hire_rate_cents=data["weekly_hire_rate_cents"],
        replacement_cost_cents=data["replacement_cost_cents"],
        weight_grams=data["weight_grams"],
        volume_litres=data["volume_litres"],
        reorder_point=data["reorder_point"],
        description=data.get("description"),
    )
    if data["stock_damaged"] or data["stock_lost"] or data["stock_quarantined"]:
        conn.execute(
            "UPDATE components SET stock_damaged = ?, stock_lost = ?,"
            " stock_quarantined = ? WHERE id = ?",
            (
                data["stock_damaged"],
                data["stock_lost"],
                data["stock_quarantined"],
                row["id"],
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="component.import_stock",
            entity_type="component",
            entity_id=int(row["id"]),
            detail={
                "sku": row["sku"],
                "stock_total": data["stock_total"],
                "stock_damaged": data["stock_damaged"],
                "stock_lost": data["stock_lost"],
                "stock_quarantined": data["stock_quarantined"],
            },
        )
        row = fetch_one(conn, "SELECT * FROM components WHERE id = ?", (row["id"],)) or row
    if data["status"] != "active":
        row = set_component_status(db, actor=actor, sku=str(row["sku"]), status=data["status"])
    return row


_STOCK_POOLS = ("stock_total", "stock_damaged", "stock_lost", "stock_quarantined")


def _check_stock_pools(
    *,
    stock_total: int,
    stock_damaged: int,
    stock_lost: int,
    stock_quarantined: int,
    committed: int,
    sku: str,
) -> None:
    pools = {
        "stock_total": stock_total,
        "stock_damaged": stock_damaged,
        "stock_lost": stock_lost,
        "stock_quarantined": stock_quarantined,
    }
    for field, value in pools.items():
        if value < 0:
            raise ValidationError(f"{field} must not be negative", code="int_negative")
    floor = stock_damaged + stock_lost + stock_quarantined + committed
    if stock_total < floor:
        raise ConflictError(
            f"stock_total {stock_total} for {sku} is below damaged {stock_damaged} + "
            f"lost {stock_lost} + quarantined {stock_quarantined}"
            f" + committed {committed}",
            code="stock_below_commitments",
        )


def _update_existing(
    db: Database,
    conn: sqlite3.Connection,
    *,
    actor: str,
    entity: str,
    existing: Row,
    values: dict[str, Any],
) -> Row:
    identity_field = IDENTITY_FIELD[entity]
    fields = {key: value for key, value in values.items() if key not in (identity_field, "status")}
    row = existing
    if entity == "customers":
        pricing_fields = {key: fields.pop(key) for key in _CUSTOMER_PRICING_FIELDS if key in fields}
        if fields:
            row = update_customer(db, actor=actor, customer_id=int(existing["id"]), **fields)
        if pricing_fields:
            row = _apply_customer_pricing(
                db, actor=actor, customer_id=int(existing["id"]), values=pricing_fields
            )
        if "status" in values and values["status"] != row["status"]:
            row = set_customer_status(
                db, actor=actor, customer_id=int(existing["id"]), status=values["status"]
            )
        return row
    if entity == "suppliers":
        if fields:
            row = update_supplier(db, actor=actor, supplier_id=int(existing["id"]), **fields)
        if "status" in values and values["status"] != row["status"]:
            row = set_supplier_status(
                db, actor=actor, supplier_id=int(existing["id"]), status=values["status"]
            )
        return row
    # components: catalogue fields, stock pools, then status
    stock_fields = {key: fields.pop(key) for key in _STOCK_POOLS if key in fields}
    if fields:
        row = update_component(db, actor=actor, sku=str(existing["sku"]), **fields)
    if stock_fields:
        availability = fetch_one(
            conn, "SELECT * FROM component_availability WHERE id = ?", (existing["id"],)
        )
        assert availability is not None
        final = {key: stock_fields.get(key, int(availability[key])) for key in _STOCK_POOLS}
        _check_stock_pools(
            **final, committed=int(availability["committed"]), sku=str(existing["sku"])
        )
        conn.execute(
            "UPDATE components SET stock_total = ?, stock_damaged = ?, stock_lost = ?,"
            " stock_quarantined = ? WHERE id = ?",
            (*(final[key] for key in _STOCK_POOLS), existing["id"]),
        )
        db.audit(
            conn,
            actor=actor,
            action="component.import_stock",
            entity_type="component",
            entity_id=int(existing["id"]),
            detail={
                "sku": existing["sku"],
                "from": {key: availability[key] for key in _STOCK_POOLS},
                "to": final,
            },
        )
        row = fetch_one(conn, "SELECT * FROM components WHERE id = ?", (existing["id"],)) or row
    if "status" in values and values["status"] != row["status"]:
        row = set_component_status(
            db, actor=actor, sku=str(existing["sku"]), status=values["status"]
        )
    return row
