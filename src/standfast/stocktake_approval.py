"""Stocktake variance reporting and approval.

Approval is the moment a count becomes truth, so it is one
transaction with every guard re-checked inside it:

* the stocktake is in review, fully counted, with no recount pending;
* the approver is none of the counters and not the submitter
  (segregation of duties: the person who counted the shelf does not
  sign off their own variance);
* the located quantities still match the snapshot expectation -- if
  stock moved during the count, the count is stale and approval
  refuses rather than erasing the movement;
* the resulting stock pools stay coherent: owned stock never falls
  below damaged + lost + committed, and no location is filled past
  its capacity.

Adjustments then set each location quantity to the final counted
quantity and move the component pools by the aggregate variance:
serviceable variance moves owned stock, damaged variance moves both
owned and damaged. Every adjusted component gets its own audit row.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict

from standfast.errors import ConflictError, StateError
from standfast.stocktake import stocktake_line_rows, stocktake_row
from standfast.store import Database, Row, fetch_one
from standfast.validate import require_actor


def _variance_lines(lines: list[Row]) -> list[Row]:
    result: list[Row] = []
    for line in lines:
        variance = line["final_variance"]
        result.append(
            {
                "line_id": line["id"],
                "sku": line["sku"],
                "component_name": line["component_name"],
                "location_id": line["location_id"],
                "location_code": line["location_code"],
                "yard_name": line["yard_name"],
                "condition_pool": line["condition_pool"],
                "expected_quantity": line["expected_quantity"],
                "counted_quantity": line["counted_quantity"],
                "counted_by": line["counted_by"],
                "recount_quantity": line["recount_quantity"],
                "recount_by": line["recount_by"],
                "final_quantity": line["final_quantity"],
                "variance_quantity": variance,
                "replacement_cost_cents": line["replacement_cost_cents"],
                "variance_value_cents": (
                    int(variance) * int(line["replacement_cost_cents"])
                    if variance is not None
                    else None
                ),
            }
        )
    return result


def _totals(lines: list[Row]) -> Row:
    counted = [line for line in lines if line["variance_quantity"] is not None]
    shrinkage = [line for line in counted if int(line["variance_quantity"]) < 0]
    surplus = [line for line in counted if int(line["variance_quantity"]) > 0]
    return {
        "line_count": len(lines),
        "counted_lines": len(counted),
        "uncounted_lines": len(lines) - len(counted),
        "net_variance_units": sum(int(line["variance_quantity"]) for line in counted),
        "shrinkage_units": -sum(int(line["variance_quantity"]) for line in shrinkage),
        "surplus_units": sum(int(line["variance_quantity"]) for line in surplus),
        "shrinkage_value_cents": sum(int(line["variance_value_cents"]) for line in shrinkage),
        "surplus_value_cents": sum(int(line["variance_value_cents"]) for line in surplus),
        "net_variance_value_cents": sum(int(line["variance_value_cents"]) for line in counted),
        "absolute_variance_value_cents": sum(
            abs(int(line["variance_value_cents"])) for line in counted
        ),
    }


def variance_report(db: Database, stocktake_id: int) -> Row:
    """Every line's variance valued at its snapshotted replacement cost."""
    with db.read() as conn:
        stocktake = stocktake_row(conn, stocktake_id)
        lines = _variance_lines(stocktake_line_rows(conn, stocktake_id))
    by_pool: dict[str, Row] = {}
    for pool in ("serviceable", "damaged"):
        by_pool[pool] = _totals([line for line in lines if line["condition_pool"] == pool])
    return {
        "stocktake_id": stocktake["id"],
        "reference": stocktake["reference"],
        "status": stocktake["status"],
        "lines": lines,
        "totals": _totals(lines),
        "by_pool": by_pool,
    }


def _current_located(
    conn: sqlite3.Connection, *, component_id: int, location_id: int, pool: str
) -> int:
    row = fetch_one(
        conn,
        "SELECT quantity FROM component_locations"
        " WHERE component_id = ? AND location_id = ? AND condition_pool = ?",
        (component_id, location_id, pool),
    )
    return int(row["quantity"]) if row is not None else 0


def approve_stocktake(db: Database, *, actor: str, stocktake_id: int) -> Row:
    """Approve a reviewed stocktake, applying adjustments atomically."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        stocktake = stocktake_row(conn, stocktake_id)
        if stocktake["status"] != "review":
            raise StateError(
                f"stocktake {stocktake['reference']} is {stocktake['status']}; "
                "only a stocktake in review can be approved",
                code="stocktake_not_in_review",
            )
        lines = stocktake_line_rows(conn, stocktake_id)
        counters = {
            str(line[field])
            for line in lines
            for field in ("counted_by", "recount_by")
            if line[field] is not None
        }
        if actor in counters:
            raise ConflictError(
                f"{actor} counted on stocktake {stocktake['reference']}; "
                "approval needs someone who did not count",
                code="stocktake_approver_counted",
            )
        if actor == stocktake["submitted_by"]:
            raise ConflictError(
                f"{actor} submitted stocktake {stocktake['reference']}; "
                "approval needs a second person",
                code="stocktake_approver_submitted",
            )
        for line in lines:
            if line["final_quantity"] is None:
                raise StateError(
                    f"line {line['id']} ({line['sku']}) is uncounted",
                    code="stocktake_uncounted_lines",
                )
            if line["recount_required"] and line["recount_quantity"] is None:
                raise StateError(
                    f"line {line['id']} ({line['sku']}) still awaits a recount",
                    code="stocktake_recount_pending",
                )
            current = _current_located(
                conn,
                component_id=int(line["component_id"]),
                location_id=int(line["location_id"]),
                pool=str(line["condition_pool"]),
            )
            if current != int(line["expected_quantity"]):
                raise ConflictError(
                    f"{line['sku']} at {line['location_code']} ({line['condition_pool']}) "
                    f"moved during the count: snapshot expected "
                    f"{line['expected_quantity']}, location now holds {current}; "
                    "cancel and recount rather than erasing the movement",
                    code="stocktake_stale",
                )
        adjustments = _plan_adjustments(conn, lines)
        _check_location_capacities(conn, lines)
        for line in lines:
            final = int(line["final_quantity"])
            if final == 0:
                conn.execute(
                    "DELETE FROM component_locations WHERE component_id = ?"
                    " AND location_id = ? AND condition_pool = ?",
                    (line["component_id"], line["location_id"], line["condition_pool"]),
                )
            else:
                conn.execute(
                    "INSERT INTO component_locations (component_id, location_id,"
                    " condition_pool, quantity, updated_at) VALUES (?, ?, ?, ?, ?)"
                    " ON CONFLICT (component_id, location_id, condition_pool)"
                    " DO UPDATE SET quantity = excluded.quantity,"
                    " updated_at = excluded.updated_at",
                    (
                        line["component_id"],
                        line["location_id"],
                        line["condition_pool"],
                        final,
                        db.now_iso(),
                    ),
                )
        for adjustment in adjustments:
            conn.execute(
                "UPDATE components SET stock_total = ?, stock_damaged = ? WHERE id = ?",
                (
                    adjustment["new_stock_total"],
                    adjustment["new_stock_damaged"],
                    adjustment["component_id"],
                ),
            )
            if adjustment["serviceable_variance"] or adjustment["damaged_variance"]:
                db.audit(
                    conn,
                    actor=actor,
                    action="stocktake.adjust",
                    entity_type="component",
                    entity_id=int(adjustment["component_id"]),
                    detail={
                        "reference": stocktake["reference"],
                        "sku": adjustment["sku"],
                        "serviceable_variance": adjustment["serviceable_variance"],
                        "damaged_variance": adjustment["damaged_variance"],
                        "stock_total_from": adjustment["stock_total_from"],
                        "stock_total_to": adjustment["new_stock_total"],
                        "stock_damaged_from": adjustment["stock_damaged_from"],
                        "stock_damaged_to": adjustment["new_stock_damaged"],
                    },
                )
        conn.execute(
            "UPDATE stocktakes SET status = 'approved', approved_by = ?, approved_at = ?"
            " WHERE id = ?",
            (actor, db.now_iso(), stocktake_id),
        )
        totals = _totals(_variance_lines(lines))
        db.audit(
            conn,
            actor=actor,
            action="stocktake.approve",
            entity_type="stocktake",
            entity_id=stocktake_id,
            detail={"reference": stocktake["reference"], **totals},
        )
        row = stocktake_row(conn, stocktake_id)
        row["totals"] = totals
        row["adjustments"] = adjustments
        return row


def _plan_adjustments(conn: sqlite3.Connection, lines: list[Row]) -> list[Row]:
    """Aggregate variances per component and check the resulting pools."""
    serviceable: dict[int, int] = defaultdict(int)
    damaged: dict[int, int] = defaultdict(int)
    skus: dict[int, str] = {}
    for line in lines:
        component_id = int(line["component_id"])
        skus[component_id] = str(line["sku"])
        variance = int(line["final_variance"])
        if line["condition_pool"] == "damaged":
            damaged[component_id] += variance
        else:
            serviceable[component_id] += variance
    adjustments: list[Row] = []
    for component_id in sorted(skus, key=lambda cid: skus[cid]):
        availability = fetch_one(
            conn, "SELECT * FROM component_availability WHERE id = ?", (component_id,)
        )
        assert availability is not None
        serviceable_variance = serviceable[component_id]
        damaged_variance = damaged[component_id]
        new_total = int(availability["stock_total"]) + serviceable_variance + damaged_variance
        new_damaged = int(availability["stock_damaged"]) + damaged_variance
        floor = new_damaged + int(availability["stock_lost"]) + int(availability["committed"])
        if new_damaged < 0 or new_total < floor:
            raise ConflictError(
                f"approving would take {skus[component_id]} to stock_total {new_total} "
                f"with damaged {new_damaged}, below damaged + lost "
                f"{availability['stock_lost']} + committed {availability['committed']}",
                code="stock_below_commitments",
            )
        adjustments.append(
            {
                "component_id": component_id,
                "sku": skus[component_id],
                "serviceable_variance": serviceable_variance,
                "damaged_variance": damaged_variance,
                "stock_total_from": int(availability["stock_total"]),
                "new_stock_total": new_total,
                "stock_damaged_from": int(availability["stock_damaged"]),
                "new_stock_damaged": new_damaged,
            }
        )
    return adjustments


def _check_location_capacities(conn: sqlite3.Connection, lines: list[Row]) -> None:
    expected_by_location: dict[int, int] = defaultdict(int)
    final_by_location: dict[int, int] = defaultdict(int)
    codes: dict[int, str] = {}
    for line in lines:
        location_id = int(line["location_id"])
        codes[location_id] = str(line["location_code"])
        expected_by_location[location_id] += int(line["expected_quantity"])
        final_by_location[location_id] += int(line["final_quantity"])
    for location_id, final in final_by_location.items():
        location = fetch_one(conn, "SELECT * FROM yard_locations WHERE id = ?", (location_id,))
        assert location is not None
        capacity = int(location["capacity_units"])
        if not capacity:
            continue
        stored = fetch_one(
            conn,
            "SELECT COALESCE(SUM(quantity), 0) AS units FROM component_locations"
            " WHERE location_id = ?",
            (location_id,),
        )
        current_units = int(stored["units"]) if stored is not None else 0
        resulting = current_units - expected_by_location[location_id] + final
        if resulting > capacity:
            raise ConflictError(
                f"approving would put {resulting} unit(s) in {codes[location_id]}, "
                f"past its capacity of {capacity}",
                code="location_capacity_exceeded",
            )
