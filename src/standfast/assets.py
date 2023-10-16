"""Fixed asset register: capitalisation, monthly run, disposal.

Book value is always cost less posted depreciation entries -- the
schedule is a plan, entries are the record. The monthly run posts
the schedule amount for every in-service asset whose schedule covers
the period and has no entry yet, so re-running a month is a no-op
that reports what it skipped. Disposal freezes the asset: gain/loss
is proceeds less book value at disposal, and no further entries post.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.dates import add_month_starts, month_label, parse_period
from standfast.depreciation import schedule
from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    optional_text,
    require_actor,
    require_choice,
    require_positive_int,
    require_sku,
    require_text,
)

ASSET_KINDS = ("vehicle", "equipment", "component_batch", "other")
ASSET_METHODS = ("straight_line", "reducing_balance")


def _asset_row(conn: sqlite3.Connection, asset_id: int) -> Row:
    row = fetch_one(
        conn,
        "SELECT a.*, v.registration AS vehicle_registration, c.sku AS component_sku,"
        " COALESCE((SELECT SUM(e.amount_cents) FROM depreciation_entries e"
        "   WHERE e.asset_id = a.id), 0) AS accumulated_cents"
        " FROM assets a LEFT JOIN vehicles v ON v.id = a.vehicle_id"
        " LEFT JOIN components c ON c.id = a.component_id WHERE a.id = ?",
        (asset_id,),
    )
    if row is None:
        raise NotFoundError(f"asset {asset_id} does not exist", code="asset_not_found")
    row["accumulated_cents"] = int(row["accumulated_cents"])
    row["book_value_cents"] = int(row["cost_cents"]) - row["accumulated_cents"]
    return row


def create_asset(
    db: Database,
    *,
    actor: str,
    kind: str,
    name: str,
    acquired_on: date,
    cost_cents: int,
    life_months: int,
    residual_cents: int = 0,
    method: str = "straight_line",
    reducing_balance_bp: int | None = None,
    vehicle_id: int | None = None,
    component_sku: str | None = None,
    quantity: int = 1,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_kind = require_choice(kind, ASSET_KINDS, field="asset kind")
    clean_method = require_choice(method, ASSET_METHODS, field="depreciation method")
    clean_name = require_text(name, field="asset name")
    require_non_negative_cents(cost_cents, field="cost")
    require_non_negative_cents(residual_cents, field="residual")
    if residual_cents > cost_cents:
        raise ValidationError("residual cannot exceed cost", code="asset_residual_invalid")
    require_positive_int(life_months, field="life months")
    require_positive_int(quantity, field="quantity")
    if clean_method == "reducing_balance":
        if reducing_balance_bp is None or not 1 <= reducing_balance_bp <= 10_000:
            raise ValidationError(
                "reducing balance needs a rate of 1-10000 basis points per year",
                code="asset_rate_invalid",
            )
    elif reducing_balance_bp is not None:
        raise ValidationError(
            "straight line takes no reducing-balance rate", code="asset_rate_invalid"
        )
    if clean_kind == "vehicle" and vehicle_id is None:
        raise ValidationError("a vehicle asset needs --vehicle-id", code="asset_link_required")
    if clean_kind == "component_batch" and component_sku is None:
        raise ValidationError(
            "a component batch asset needs --component-sku", code="asset_link_required"
        )
    with db.transaction() as conn:
        component_id: int | None = None
        if vehicle_id is not None:
            vehicle = fetch_one(conn, "SELECT id FROM vehicles WHERE id = ?", (vehicle_id,))
            if vehicle is None:
                raise NotFoundError(
                    f"vehicle {vehicle_id} does not exist", code="vehicle_not_found"
                )
        if component_sku is not None:
            clean_sku = require_sku(component_sku)
            component = fetch_one(conn, "SELECT id FROM components WHERE sku = ?", (clean_sku,))
            if component is None:
                raise NotFoundError(
                    f"component {clean_sku} does not exist", code="component_not_found"
                )
            component_id = int(component["id"])
        cursor = conn.execute(
            "INSERT INTO assets (reference, kind, name, vehicle_id, component_id, quantity,"
            " acquired_on, cost_cents, residual_cents, life_months, method,"
            " reducing_balance_bp, notes, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_kind,
                clean_name,
                vehicle_id,
                component_id,
                quantity,
                acquired_on.isoformat(),
                cost_cents,
                residual_cents,
                life_months,
                clean_method,
                reducing_balance_bp,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        asset_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "assets", asset_id, "FA")
        db.audit(
            conn,
            actor=actor,
            action="asset.create",
            entity_type="asset",
            entity_id=asset_id,
            detail={"reference": reference, "kind": clean_kind, "cost_cents": cost_cents},
        )
        return _asset_row(conn, asset_id)


def get_asset(db: Database, asset_id: int) -> Row:
    with db.read() as conn:
        row = _asset_row(conn, asset_id)
        row["entries"] = fetch_all(
            conn,
            "SELECT * FROM depreciation_entries WHERE asset_id = ? ORDER BY period_month",
            (asset_id,),
        )
        row["schedule"] = schedule(
            acquired_on=date.fromisoformat(str(row["acquired_on"])),
            cost_cents=int(row["cost_cents"]),
            residual_cents=int(row["residual_cents"]),
            life_months=int(row["life_months"]),
            method=str(row["method"]),
            reducing_balance_bp=(
                int(row["reducing_balance_bp"]) if row["reducing_balance_bp"] is not None else None
            ),
        )
        return row


def list_assets(db: Database, *, status: str | None = None, kind: str | None = None) -> list[Row]:
    if status is not None and status not in ("in_service", "disposed"):
        raise ValidationError("status must be in_service or disposed", code="status_invalid")
    if kind is not None:
        require_choice(kind, ASSET_KINDS, field="asset kind")
    with db.read() as conn:
        ids = fetch_all(
            conn,
            "SELECT id FROM assets WHERE (? IS NULL OR status = ?)"
            " AND (? IS NULL OR kind = ?) ORDER BY id",
            (status, status, kind, kind),
        )
        return [_asset_row(conn, int(row["id"])) for row in ids]


def run_depreciation(db: Database, *, actor: str, period: str) -> Row:
    """Post one month's depreciation for every eligible asset.

    Idempotent: assets already posted for the period are skipped and
    counted, never double-posted. Assets whose schedule does not
    cover the period, and disposed assets, are skipped with reasons
    counted separately.
    """
    actor = require_actor(actor)
    period_start = parse_period(period)
    label = month_label(period_start)
    created: list[Row] = []
    skipped_posted = skipped_outside = skipped_disposed = 0
    with db.transaction() as conn:
        assets = fetch_all(conn, "SELECT * FROM assets ORDER BY id")
        for asset in assets:
            if asset["status"] == "disposed":
                skipped_disposed += 1
                continue
            plan = schedule(
                acquired_on=date.fromisoformat(str(asset["acquired_on"])),
                cost_cents=int(asset["cost_cents"]),
                residual_cents=int(asset["residual_cents"]),
                life_months=int(asset["life_months"]),
                method=str(asset["method"]),
                reducing_balance_bp=(
                    int(asset["reducing_balance_bp"])
                    if asset["reducing_balance_bp"] is not None
                    else None
                ),
            )
            due = next((row for row in plan if row["period_month"] == label), None)
            if due is None:
                skipped_outside += 1
                continue
            existing = fetch_one(
                conn,
                "SELECT id FROM depreciation_entries WHERE asset_id = ? AND period_month = ?",
                (asset["id"], label),
            )
            if existing is not None:
                skipped_posted += 1
                continue
            conn.execute(
                "INSERT INTO depreciation_entries (asset_id, period_month, amount_cents,"
                " book_value_cents, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    asset["id"],
                    label,
                    due["amount_cents"],
                    due["book_value_cents"],
                    actor,
                    db.now_iso(),
                ),
            )
            created.append(
                {
                    "asset_id": int(asset["id"]),
                    "reference": asset["reference"],
                    "period_month": label,
                    "amount_cents": int(due["amount_cents"]),
                    "book_value_cents": int(due["book_value_cents"]),
                }
            )
        total = sum(int(row["amount_cents"]) for row in created)
        db.audit(
            conn,
            actor=actor,
            action="asset.depreciation_run",
            entity_type="asset",
            entity_id=None,
            detail={"period_month": label, "posted": len(created), "total_cents": total},
        )
    return {
        "period_month": label,
        "posted_count": len(created),
        "posted_total_cents": total,
        "skipped_already_posted": skipped_posted,
        "skipped_outside_schedule": skipped_outside,
        "skipped_disposed": skipped_disposed,
        "entries": created,
    }


def dispose_asset(
    db: Database,
    *,
    actor: str,
    asset_id: int,
    disposed_on: date,
    proceeds_cents: int,
    reason: str,
) -> Row:
    actor = require_actor(actor)
    require_non_negative_cents(proceeds_cents, field="disposal proceeds")
    clean_reason = require_text(reason, field="disposal reason")
    with db.transaction() as conn:
        row = _asset_row(conn, asset_id)
        if row["status"] == "disposed":
            raise StateError(
                f"asset {row['reference']} is already disposed",
                code="asset_transition_invalid",
            )
        if disposed_on < date.fromisoformat(str(row["acquired_on"])):
            raise ValidationError(
                f"disposal date {disposed_on.isoformat()} is before acquisition "
                f"{row['acquired_on']}",
                code="asset_disposal_before_acquisition",
            )
        gain_loss = proceeds_cents - int(row["book_value_cents"])
        conn.execute(
            "UPDATE assets SET status = 'disposed', disposed_on = ?,"
            " disposal_proceeds_cents = ?, disposal_gain_loss_cents = ?,"
            " disposal_reason = ?, disposed_by = ? WHERE id = ?",
            (disposed_on.isoformat(), proceeds_cents, gain_loss, clean_reason, actor, asset_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="asset.dispose",
            entity_type="asset",
            entity_id=asset_id,
            detail={
                "reference": row["reference"],
                "proceeds_cents": proceeds_cents,
                "gain_loss_cents": gain_loss,
            },
        )
        return _asset_row(conn, asset_id)


def capitalise_from_receipt(
    db: Database,
    *,
    actor: str,
    receipt_id: int,
    sku: str,
    life_months: int,
    residual_cents: int = 0,
    method: str = "straight_line",
    reducing_balance_bp: int | None = None,
) -> Row:
    """Capitalise a received component batch at its purchase cost.

    Cost is received quantity x the purchase order's snapshotted unit
    price; acquisition date is the receipt date. Capitalising the
    same receipt line twice is refused -- the batch is one asset.
    """
    actor = require_actor(actor)
    clean_sku = require_sku(sku)
    with db.transaction() as conn:
        receipt = fetch_one(conn, "SELECT * FROM goods_receipts WHERE id = ?", (receipt_id,))
        if receipt is None:
            raise NotFoundError(
                f"goods receipt {receipt_id} does not exist", code="goods_receipt_not_found"
            )
        line = fetch_one(
            conn,
            "SELECT grl.quantity, pol.unit_price_cents, c.name AS component_name"
            " FROM goods_receipt_lines grl"
            " JOIN purchase_order_lines pol ON pol.id = grl.purchase_order_line_id"
            " JOIN components c ON c.id = grl.component_id"
            " WHERE grl.goods_receipt_id = ? AND c.sku = ?",
            (receipt_id, clean_sku),
        )
        if line is None:
            raise NotFoundError(
                f"goods receipt {receipt['reference']} has no line for {clean_sku}",
                code="receipt_line_not_found",
            )
        marker = f"Capitalised from {receipt['reference']} {clean_sku}"
        existing = fetch_one(conn, "SELECT reference FROM assets WHERE notes = ?", (marker,))
        if existing is not None:
            raise ConflictError(
                f"receipt line already capitalised as {existing['reference']}",
                code="asset_already_capitalised",
            )
        quantity = int(line["quantity"])
        asset = create_asset(
            db,
            actor=actor,
            kind="component_batch",
            name=f"{quantity} x {line['component_name']}",
            acquired_on=date.fromisoformat(str(receipt["received_on"])),
            cost_cents=quantity * int(line["unit_price_cents"]),
            residual_cents=residual_cents,
            life_months=life_months,
            method=method,
            reducing_balance_bp=reducing_balance_bp,
            component_sku=clean_sku,
            quantity=quantity,
            notes=marker,
        )
        db.audit(
            conn,
            actor=actor,
            action="asset.capitalise_receipt",
            entity_type="asset",
            entity_id=int(asset["id"]),
            detail={"receipt_id": receipt_id, "sku": clean_sku, "quantity": quantity},
        )
        return asset


def run_depreciation_range(db: Database, *, actor: str, from_period: str, to_period: str) -> Row:
    """Catch up depreciation month by month across a period range.

    Each month is its own idempotent run, so re-running the range
    after a partial catch-up posts only what is missing. The range
    is capped at 60 months; a reversed range is refused, never
    silently swapped.
    """
    actor = require_actor(actor)
    start = parse_period(from_period)
    end = parse_period(to_period)
    if end < start:
        raise ValidationError(
            f"period range {from_period} to {to_period} is reversed",
            code="period_range_invalid",
        )
    months = (end.year - start.year) * 12 + (end.month - start.month) + 1
    if months > 60:
        raise ValidationError(
            "depreciation catch-up is capped at 60 months", code="period_range_too_long"
        )
    runs = [
        run_depreciation(db, actor=actor, period=month_label(add_month_starts(start, offset - 1)))
        for offset in range(1, months + 1)
    ]
    return {
        "from_period": from_period,
        "to_period": to_period,
        "months": months,
        "posted": sum(int(run["posted_count"]) for run in runs),
        "total_cents": sum(int(run["posted_total_cents"]) for run in runs),
        "runs": runs,
    }
