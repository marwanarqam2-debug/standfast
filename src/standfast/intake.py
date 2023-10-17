"""Order intake service: receive files, validate, record, report.

Import never creates a hire or quote. It records what arrived --
valid orders as ``pending``, invalid ones with their errors,
re-sent keys as ``duplicate`` -- and acceptance is a separate
explicit step (:mod:`standfast.intake_accept`). A dry run performs
the identical validation against the database and persists
nothing, so a sender can be told exactly what would happen.

Customer resolution is exact: an id must exist, a name must match
exactly one customer (case-insensitively), and when both are given
they must agree. Ambiguity is an error on the order, never a guess.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3

from standfast.errors import NotFoundError, ValidationError
from standfast.intake_parse import ParsedOrder, parse_orders
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import require_actor, require_choice, require_text

ORDER_STATUSES = ("pending", "accepted", "rejected", "duplicate", "invalid")
_CLAIMED = ("pending", "accepted", "rejected")


def _resolve_customer(conn: sqlite3.Connection, order: ParsedOrder) -> int | None:
    by_id: Row | None = None
    if order.customer_id is not None:
        by_id = fetch_one(conn, "SELECT * FROM customers WHERE id = ?", (order.customer_id,))
        if by_id is None:
            order.errors.append(f"customer_id {order.customer_id} does not exist")
    by_name: Row | None = None
    if order.customer_name is not None:
        matches = fetch_all(
            conn,
            "SELECT * FROM customers WHERE name = ? COLLATE NOCASE ORDER BY id",
            (order.customer_name,),
        )
        if not matches:
            order.errors.append(f"no customer named {order.customer_name!r}")
        elif len(matches) > 1:
            order.errors.append(
                f"customer_name {order.customer_name!r} matches {len(matches)} customers; "
                "send customer_id instead"
            )
        else:
            by_name = matches[0]
    if by_id is not None and by_name is not None and int(by_id["id"]) != int(by_name["id"]):
        order.errors.append(
            f"customer_id {order.customer_id} and customer_name "
            f"{order.customer_name!r} are different customers"
        )
        return None
    customer = by_id or by_name
    if customer is None:
        return None
    if order.kind == "hire" and customer["status"] != "active":
        order.errors.append(
            f"customer {customer['id']} is {customer['status']} and cannot take new hires"
        )
    if order.kind == "quote" and customer["status"] == "closed":
        order.errors.append(f"customer {customer['id']} is closed and cannot be quoted")
    return int(customer["id"])


def _validate_against_db(conn: sqlite3.Connection, order: ParsedOrder) -> int | None:
    """Add database errors to a syntactically valid order; return customer id."""
    customer_id = _resolve_customer(conn, order)
    if order.site_id is not None:
        site = fetch_one(conn, "SELECT * FROM sites WHERE id = ?", (order.site_id,))
        if site is None:
            order.errors.append(f"site_id {order.site_id} does not exist")
        elif customer_id is not None and int(site["customer_id"]) != customer_id:
            order.errors.append(
                f"site {order.site_id} belongs to customer {site['customer_id']}, "
                f"not customer {customer_id}"
            )
    for line in order.lines:
        component = fetch_one(conn, "SELECT status FROM components WHERE sku = ?", (line.sku,))
        if component is None:
            order.errors.append(f"component {line.sku} does not exist")
        elif component["status"] != "active":
            order.errors.append(f"component {line.sku} is retired and cannot be ordered")
    return customer_id


def _claimed_keys(conn: sqlite3.Connection, keys: list[str]) -> set[str]:
    if not keys:
        return set()
    placeholders = ", ".join("?" for _ in keys)
    rows = fetch_all(
        conn,
        f"SELECT idempotency_key FROM intake_orders"  # noqa: S608 - placeholders only
        f" WHERE idempotency_key IN ({placeholders})"
        f" AND status IN ({', '.join('?' for _ in _CLAIMED)})",
        (*keys, *_CLAIMED),
    )
    return {str(row["idempotency_key"]) for row in rows}


def _classify(
    conn: sqlite3.Connection, orders: list[ParsedOrder]
) -> list[tuple[ParsedOrder, str, int | None]]:
    """Decide each order's stored status: pending, invalid or duplicate."""
    claimed = _claimed_keys(conn, [order.idempotency_key for order in orders if order.valid])
    seen_valid: set[str] = set()
    classified: list[tuple[ParsedOrder, str, int | None]] = []
    for order in orders:
        if not order.valid:
            classified.append((order, "invalid", None))
            continue
        customer_id = _validate_against_db(conn, order)
        if not order.valid:
            classified.append((order, "invalid", customer_id))
            continue
        if order.idempotency_key in claimed or order.idempotency_key in seen_valid:
            classified.append((order, "duplicate", customer_id))
            continue
        seen_valid.add(order.idempotency_key)
        classified.append((order, "pending", customer_id))
    return classified


def _order_summary(order: ParsedOrder, status: str, customer_id: int | None) -> Row:
    return {
        "row_number": order.row_number,
        "idempotency_key": order.idempotency_key,
        "kind": order.kind,
        "status": status,
        "customer_id": customer_id,
        "customer_name": order.customer_name,
        "errors": list(order.errors),
        "line_count": len(order.lines),
    }


def import_intake(
    db: Database,
    *,
    actor: str,
    source_name: str,
    format: str,
    file_name: str,
    content: str,
    dry_run: bool = False,
) -> Row:
    """Receive one order file; record it unless ``dry_run``.

    The report's ``exit_code`` is 1 when any order is invalid or a
    duplicate -- a partial answer the sender must act on -- and 0
    when every order landed pending.
    """
    actor = require_actor(actor)
    source = require_text(source_name, field="source name")
    name = require_text(file_name, field="file name")
    orders = parse_orders(content, format)
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    if dry_run:
        with db.read() as conn:
            classified = _classify(conn, orders)
        summaries = [_order_summary(order, status, cid) for order, status, cid in classified]
        return {
            "dry_run": True,
            "source_name": source,
            "format": format.strip().lower(),
            "file_name": name,
            "file_sha256": digest,
            "order_count": len(orders),
            "valid_count": sum(1 for _, status, _ in classified if status == "pending"),
            "invalid_count": sum(1 for _, status, _ in classified if status == "invalid"),
            "duplicate_count": sum(1 for _, status, _ in classified if status == "duplicate"),
            "orders": summaries,
            "exit_code": 1 if any(status != "pending" for _, status, _ in classified) else 0,
        }
    with db.transaction() as conn:
        classified = _classify(conn, orders)
        counts = {
            status: sum(1 for _, item_status, _ in classified if item_status == status)
            for status in ("pending", "invalid", "duplicate")
        }
        cursor = conn.execute(
            "INSERT INTO intake_batches (reference, source_name, format, file_name,"
            " file_sha256, order_count, valid_count, invalid_count, duplicate_count,"
            " created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                source,
                format.strip().lower(),
                name,
                digest,
                len(orders),
                counts["pending"],
                counts["invalid"],
                counts["duplicate"],
                actor,
                db.now_iso(),
            ),
        )
        batch_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "intake_batches", batch_id, "INB")
        stored_summaries: list[Row] = []
        for order, status, customer_id in classified:
            order_cursor = conn.execute(
                "INSERT INTO intake_orders (batch_id, row_number, idempotency_key, kind,"
                " customer_id, customer_name, site_id, start_date, end_date, valid_until,"
                " deposit_cents, notes, status, errors_json, payload_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    batch_id,
                    order.row_number,
                    order.idempotency_key,
                    order.kind,
                    customer_id,
                    order.customer_name,
                    order.site_id,
                    order.start_date.isoformat() if order.start_date else None,
                    order.end_date.isoformat() if order.end_date else None,
                    order.valid_until.isoformat() if order.valid_until else None,
                    order.deposit_cents,
                    order.notes,
                    status,
                    json.dumps(order.errors),
                    json.dumps(order.payload, sort_keys=True),
                    db.now_iso(),
                ),
            )
            order_id = int(order_cursor.lastrowid or 0)
            for line in order.lines:
                conn.execute(
                    "INSERT INTO intake_order_lines"
                    " (order_id, sku, quantity, weekly_rate_cents) VALUES (?, ?, ?, ?)",
                    (order_id, line.sku, line.quantity, line.weekly_rate_cents),
                )
            summary = _order_summary(order, status, customer_id)
            summary["id"] = order_id
            stored_summaries.append(summary)
        db.audit(
            conn,
            actor=actor,
            action="intake.import",
            entity_type="intake_batch",
            entity_id=batch_id,
            detail={
                "reference": reference,
                "source_name": source,
                "format": format.strip().lower(),
                "file_sha256": digest,
                **counts,
            },
        )
        batch = fetch_one(conn, "SELECT * FROM intake_batches WHERE id = ?", (batch_id,))
    assert batch is not None
    return {
        **batch,
        "dry_run": False,
        "orders": stored_summaries,
        "exit_code": 1 if counts["invalid"] or counts["duplicate"] else 0,
    }


def list_batches(db: Database, *, source_name: str | None = None) -> list[Row]:
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT * FROM intake_batches WHERE (? IS NULL OR source_name = ?) ORDER BY id",
            (source_name, source_name),
        )


def _batch_row(conn: sqlite3.Connection, batch_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM intake_batches WHERE id = ?", (batch_id,))
    if row is None:
        raise NotFoundError(
            f"intake batch {batch_id} does not exist", code="intake_batch_not_found"
        )
    return row


def _order_row(conn: sqlite3.Connection, order_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT o.*, b.reference AS batch_reference, b.source_name,"
        " c.name AS resolved_customer_name, h.reference AS hire_reference,"
        " q.reference AS quote_reference FROM intake_orders o"
        " JOIN intake_batches b ON b.id = o.batch_id"
        " LEFT JOIN customers c ON c.id = o.customer_id"
        " LEFT JOIN hires h ON h.id = o.hire_id"
        " LEFT JOIN quotes q ON q.id = o.quote_id WHERE o.id = ?",
        (order_id,),
    )
    if row is None:
        raise NotFoundError(
            f"intake order {order_id} does not exist", code="intake_order_not_found"
        )
    row["errors"] = json.loads(str(row.pop("errors_json")))
    row["lines"] = fetch_all(
        conn,
        "SELECT sku, quantity, weekly_rate_cents FROM intake_order_lines"
        " WHERE order_id = ? ORDER BY id",
        (order_id,),
    )
    return row


def get_batch(db: Database, batch_id: int) -> Row:
    with db.read() as conn:
        batch = _batch_row(conn, batch_id)
        orders = fetch_all(
            conn,
            "SELECT id FROM intake_orders WHERE batch_id = ? ORDER BY row_number, id",
            (batch_id,),
        )
        batch["orders"] = [_order_row(conn, int(row["id"])) for row in orders]
        return batch


def get_order(db: Database, order_id: int) -> Row:
    with db.read() as conn:
        return _order_row(conn, order_id)


def list_orders(
    db: Database, *, status: str | None = None, batch_id: int | None = None
) -> list[Row]:
    if status is not None:
        status = require_choice(status, ORDER_STATUSES, field="intake status")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT o.id, o.batch_id, b.reference AS batch_reference, o.row_number,"
            " o.idempotency_key, o.kind, o.customer_id, o.customer_name, o.status,"
            " o.start_date, o.end_date, o.hire_id, o.quote_id, o.created_at"
            " FROM intake_orders o JOIN intake_batches b ON b.id = o.batch_id"
            " WHERE (? IS NULL OR o.status = ?) AND (? IS NULL OR o.batch_id = ?)"
            " ORDER BY o.id",
            (status, status, batch_id, batch_id),
        )
    return rows


def require_pending_order(conn: sqlite3.Connection, order_id: int) -> Row:
    """The order row, refusing anything not pending (accept/reject guard)."""
    row = _order_row(conn, order_id)
    if row["status"] != "pending":
        raise ValidationError(
            f"intake order {order_id} is {row['status']}; only pending orders can be decided",
            code="intake_order_not_pending",
        )
    return row
