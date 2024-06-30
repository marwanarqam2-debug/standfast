"""Delivery lifecycle: load, dispatch, prove, fail.

    planned -> loaded -> in_transit -> delivered
      |          |           |
      |          +-> planned (unload)
      +----------+-----------+-> failed
      +-> cancelled

Loading is where payload stops being advice: an overloaded vehicle,
or one whose payload was never recorded, is refused with the exact
excess. Dispatch needs a driver. Completion records proof of delivery
(who received it, when, how much of each line) and can settle waiting
time into the charge; a collection can record the hire return in the
same transaction, so the trip and the return never disagree.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from standfast.deliveries import delivery_row
from standfast.delivery_conflicts import check_delivery_conflicts
from standfast.delivery_driver import check_driver
from standfast.delivery_load import assess_load
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.hire_returns import return_items
from standfast.jobs import check_crew_vehicle
from standfast.store import Database, Row, fetch_one
from standfast.transport_charges import Tariff, calculate_charge
from standfast.validate import optional_text, require_actor, require_sku, require_text

DELIVERY_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "planned": ("loaded", "failed", "cancelled"),
    "loaded": ("planned", "in_transit", "failed"),
    "in_transit": ("delivered", "failed"),
    "delivered": (),
    "failed": (),
    "cancelled": (),
}


def check_delivery_transition(delivery: Row, target: str) -> None:
    if target not in DELIVERY_TRANSITIONS[str(delivery["status"])]:
        raise StateError(
            f"delivery {delivery['reference']} is {delivery['status']} and cannot become {target}",
            code="delivery_transition_invalid",
        )


def _requested_quantities(
    delivery: Row,
    requested: Sequence[tuple[str, int]] | None,
    *,
    default_key: str,
    cap_key: str,
    field: str,
) -> dict[str, int]:
    """Resolve per-SKU quantities against delivery lines.

    ``None`` means the default for every line (full planned quantity
    when loading, full loaded quantity when completing). An explicit
    list names exactly what moved; unlisted lines move zero.
    """
    lines = {str(line["sku"]): line for line in delivery["lines"]}
    if requested is None:
        return {sku: int(line[default_key]) for sku, line in lines.items()}
    resolved: dict[str, int] = {}
    for raw_sku, quantity in requested:
        sku = require_sku(raw_sku)
        if sku in resolved:
            raise ValidationError(
                f"{field} line for {sku} is repeated", code="delivery_line_duplicate"
            )
        line = lines.get(sku)
        if line is None:
            raise ValidationError(
                f"delivery {delivery['reference']} has no line for {sku}",
                code="delivery_line_not_on_delivery",
            )
        if quantity < 0:
            raise ValidationError(f"{field} quantity must not be negative", code="int_negative")
        if quantity > int(line[cap_key]):
            raise ConflictError(
                f"{field} quantity {quantity} for {sku} exceeds the "
                f"{line[cap_key]} unit(s) on delivery {delivery['reference']}",
                code="delivery_quantity_exceeds_line",
            )
        resolved[sku] = quantity
    return {sku: resolved.get(sku, 0) for sku in lines}


def load_delivery(
    db: Database,
    *,
    actor: str,
    delivery_id: int,
    loaded_lines: Sequence[tuple[str, int]] | None = None,
    vehicle_id: int | None = None,
    driver_member_id: int | None = None,
) -> Row:
    """Load a planned delivery onto its vehicle.

    Vehicle and driver may be assigned or changed at load time, with
    the same usability and conflict checks as planning. The loaded
    weight -- not the planned weight, so a part-load of a big plan is
    fine -- must fit the vehicle's recorded payload exactly; overload
    is refused with the excess in grams.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        delivery = delivery_row(conn, delivery_id)
        check_delivery_transition(delivery, "loaded")
        chosen_vehicle = vehicle_id if vehicle_id is not None else delivery["vehicle_id"]
        chosen_driver = (
            driver_member_id if driver_member_id is not None else delivery["driver_member_id"]
        )
        if chosen_vehicle is None:
            raise ConflictError(
                f"delivery {delivery['reference']} has no vehicle to load onto",
                code="delivery_vehicle_required",
            )
        check_crew_vehicle(
            conn,
            None,
            int(chosen_vehicle),
            date.fromisoformat(str(delivery["scheduled_date"])),
        )
        check_driver(
            conn,
            int(chosen_driver) if chosen_driver is not None else None,
            vehicle_id=int(chosen_vehicle),
            on_date=date.fromisoformat(str(delivery["scheduled_date"])),
        )
        check_delivery_conflicts(
            conn,
            scheduled_date=date.fromisoformat(str(delivery["scheduled_date"])),
            window_start=str(delivery["window_start"]),
            window_end=str(delivery["window_end"]),
            vehicle_id=int(chosen_vehicle),
            driver_member_id=int(chosen_driver) if chosen_driver is not None else None,
            exclude_delivery_id=delivery_id,
            linked_job_id=int(delivery["job_id"]) if delivery["job_id"] is not None else None,
        )
        quantities = _requested_quantities(
            delivery,
            loaded_lines,
            default_key="quantity",
            cap_key="quantity",
            field="loaded",
        )
        if sum(quantities.values()) == 0:
            raise ValidationError(
                "loading must put at least one unit on the vehicle",
                code="delivery_load_empty",
            )
        vehicle = fetch_one(conn, "SELECT * FROM vehicles WHERE id = ?", (chosen_vehicle,))
        assert vehicle is not None
        loaded_view = [
            {**line, "loaded_quantity": quantities[str(line["sku"])]} for line in delivery["lines"]
        ]
        assessment = assess_load(
            loaded_view,
            payload_kg=int(vehicle["payload_kg"]),
            volume_litres=int(vehicle["volume_litres"]),
            quantity_key="loaded_quantity",
        )
        if not assessment["payload_recorded"]:
            raise ConflictError(
                f"vehicle {vehicle['registration']} has no recorded payload; "
                "record one before loading",
                code="vehicle_payload_unknown",
            )
        if assessment["weight_fits"] is False:
            raise ConflictError(
                f"loaded weight {assessment['total_weight_grams']} g exceeds "
                f"vehicle {vehicle['registration']} payload "
                f"{assessment['payload_grams']} g by {assessment['excess_grams']} g",
                code="delivery_overloaded",
            )
        if assessment["volume_fits"] is False:
            raise ConflictError(
                f"loaded volume {assessment['total_volume_litres']} litres exceeds "
                f"vehicle {vehicle['registration']} volume "
                f"{assessment['vehicle_volume_litres']} litres by "
                f"{assessment['excess_litres']} litres",
                code="delivery_volume_exceeded",
            )
        for line in delivery["lines"]:
            conn.execute(
                "UPDATE delivery_lines SET loaded_quantity = ? WHERE id = ?",
                (quantities[str(line["sku"])], line["id"]),
            )
        conn.execute(
            "UPDATE deliveries SET status = 'loaded', vehicle_id = ?,"
            " driver_member_id = ?, loaded_at = ? WHERE id = ?",
            (chosen_vehicle, chosen_driver, db.now_iso(), delivery_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="delivery.load",
            entity_type="delivery",
            entity_id=delivery_id,
            detail={
                "reference": delivery["reference"],
                "vehicle_id": int(chosen_vehicle),
                "driver_member_id": int(chosen_driver) if chosen_driver is not None else None,
                "loaded_quantity": sum(quantities.values()),
                "loaded_weight_grams": assessment["total_weight_grams"],
                "unknown_weight_skus": assessment["unknown_weight_skus"],
                "loaded_volume_litres": assessment["total_volume_litres"],
                "unknown_volume_skus": assessment["unknown_volume_skus"],
            },
        )
        return delivery_row(conn, delivery_id)


def unload_delivery(db: Database, *, actor: str, delivery_id: int) -> Row:
    """Take a loaded delivery back to planned, clearing loaded quantities.

    The vehicle and driver assignment stays; only the physical load
    is undone, so the trip can be re-planned or re-loaded differently.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        delivery = delivery_row(conn, delivery_id)
        check_delivery_transition(delivery, "planned")
        conn.execute(
            "UPDATE delivery_lines SET loaded_quantity = 0 WHERE delivery_id = ?",
            (delivery_id,),
        )
        conn.execute(
            "UPDATE deliveries SET status = 'planned', loaded_at = NULL WHERE id = ?",
            (delivery_id,),
        )
        db.audit(
            conn,
            actor=actor,
            action="delivery.unload",
            entity_type="delivery",
            entity_id=delivery_id,
            detail={"reference": delivery["reference"]},
        )
        return delivery_row(conn, delivery_id)


def dispatch_delivery(
    db: Database, *, actor: str, delivery_id: int, driver_member_id: int | None = None
) -> Row:
    """Send a loaded delivery out: it is now in transit.

    A driver must be named by dispatch time -- loading can happen
    before the driver is assigned, driving cannot. The driver may be
    assigned or changed here, with conflict checks.
    """
    actor = require_actor(actor)
    with db.transaction() as conn:
        delivery = delivery_row(conn, delivery_id)
        check_delivery_transition(delivery, "in_transit")
        chosen_driver = (
            driver_member_id if driver_member_id is not None else delivery["driver_member_id"]
        )
        if chosen_driver is None:
            raise ConflictError(
                f"delivery {delivery['reference']} has no driver to dispatch with",
                code="delivery_driver_required",
            )
        check_driver(
            conn,
            int(chosen_driver),
            vehicle_id=int(delivery["vehicle_id"]) if delivery["vehicle_id"] else None,
            on_date=date.fromisoformat(str(delivery["scheduled_date"])),
        )
        check_delivery_conflicts(
            conn,
            scheduled_date=date.fromisoformat(str(delivery["scheduled_date"])),
            window_start=str(delivery["window_start"]),
            window_end=str(delivery["window_end"]),
            vehicle_id=int(delivery["vehicle_id"]) if delivery["vehicle_id"] else None,
            driver_member_id=int(chosen_driver),
            exclude_delivery_id=delivery_id,
            linked_job_id=int(delivery["job_id"]) if delivery["job_id"] is not None else None,
        )
        conn.execute(
            "UPDATE deliveries SET status = 'in_transit', driver_member_id = ?,"
            " dispatched_at = ? WHERE id = ?",
            (chosen_driver, db.now_iso(), delivery_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="delivery.dispatch",
            entity_type="delivery",
            entity_id=delivery_id,
            detail={
                "reference": delivery["reference"],
                "driver_member_id": int(chosen_driver),
            },
        )
        return delivery_row(conn, delivery_id)


def reprice_waiting(delivery: Row, waiting_minutes: int | None) -> Row:
    """Recompute the charge when actual waiting time is known.

    Returns the charge fields to store. The tariff snapshot on the
    delivery is reused, so only the waiting component can move.
    """
    minutes = int(delivery["waiting_minutes"]) if waiting_minutes is None else waiting_minutes
    charge = calculate_charge(
        distance_metres=int(delivery["distance_metres"]),
        waiting_minutes=minutes,
        tariff=Tariff(
            base_cents=int(delivery["base_rate_cents"]),
            per_km_cents=int(delivery["per_km_rate_cents"]),
            waiting_block_cents=int(delivery["waiting_block_cents"]),
        ),
    )
    return {
        "waiting_minutes": minutes,
        "distance_charge_cents": charge.distance_cents,
        "waiting_charge_cents": charge.waiting_cents,
        "charge_cents": charge.total_cents,
    }


def complete_delivery(
    db: Database,
    *,
    actor: str,
    delivery_id: int,
    received_by: str,
    delivered_lines: Sequence[tuple[str, int]] | None = None,
    condition_notes: Sequence[tuple[str, str]] = (),
    waiting_minutes: int | None = None,
    delivered_at: str | None = None,
    record_returns: bool = False,
    damaged_lines: Sequence[tuple[str, int]] = (),
) -> Row:
    """Record proof of delivery and close the trip.

    ``received_by`` names who took the load; delivered quantities
    default to what was loaded and may be less (short delivery,
    refused boards) but never more. Condition notes attach per line.
    Actual waiting time, when given, reprices the waiting component
    of the charge from the snapshotted tariff.

    For a collection, ``record_returns`` also records the hire return
    in the same transaction: delivered quantities come back as
    returned units, except any ``damaged_lines`` quantities, which
    come back damaged. Lost units are not invented here -- they stay
    outstanding on the hire until accounted for. Without the flag the
    collection is proof of transport only and the return is recorded
    separately, so the two are never double-counted by accident.
    """
    actor = require_actor(actor)
    clean_received_by = require_text(received_by, field="received by", max_length=100)
    if delivered_at is not None:
        try:
            datetime.fromisoformat(delivered_at)
        except ValueError:
            raise ValidationError(
                f"delivered at must be an ISO timestamp: {delivered_at!r}",
                code="timestamp_invalid",
            ) from None
    with db.transaction() as conn:
        delivery = delivery_row(conn, delivery_id)
        check_delivery_transition(delivery, "delivered")
        quantities = _requested_quantities(
            delivery,
            delivered_lines,
            default_key="loaded_quantity",
            cap_key="loaded_quantity",
            field="delivered",
        )
        if record_returns and delivery["kind"] != "collection":
            raise ValidationError(
                "only a collection can record hire returns",
                code="delivery_returns_kind_invalid",
            )
        if damaged_lines and not record_returns:
            raise ValidationError(
                "damaged lines only make sense with record_returns",
                code="delivery_returns_kind_invalid",
            )
        damaged_by_sku: dict[str, int] = {}
        for raw_sku, quantity in damaged_lines:
            sku = require_sku(raw_sku)
            if sku in damaged_by_sku:
                raise ValidationError(
                    f"damaged line for {sku} is repeated", code="delivery_line_duplicate"
                )
            if sku not in quantities:
                raise ValidationError(
                    f"delivery {delivery['reference']} has no line for {sku}",
                    code="delivery_line_not_on_delivery",
                )
            if quantity < 0 or quantity > quantities[sku]:
                raise ConflictError(
                    f"damaged quantity {quantity} for {sku} exceeds the "
                    f"{quantities[sku]} unit(s) delivered",
                    code="delivery_quantity_exceeds_line",
                )
            damaged_by_sku[sku] = quantity
        notes_by_sku: dict[str, str | None] = {}
        known_skus = {str(line["sku"]) for line in delivery["lines"]}
        for raw_sku, note in condition_notes:
            sku = require_sku(raw_sku)
            if sku not in known_skus:
                raise ValidationError(
                    f"delivery {delivery['reference']} has no line for {sku}",
                    code="delivery_line_not_on_delivery",
                )
            if sku in notes_by_sku:
                raise ValidationError(
                    f"condition note for {sku} is repeated", code="delivery_line_duplicate"
                )
            notes_by_sku[sku] = optional_text(note, field="condition notes")
        pricing = reprice_waiting(delivery, waiting_minutes)
        for line in delivery["lines"]:
            sku = str(line["sku"])
            if sku in notes_by_sku:
                conn.execute(
                    "UPDATE delivery_lines SET delivered_quantity = ?,"
                    " condition_notes = ? WHERE id = ?",
                    (quantities[sku], notes_by_sku[sku], line["id"]),
                )
            else:
                conn.execute(
                    "UPDATE delivery_lines SET delivered_quantity = ? WHERE id = ?",
                    (quantities[sku], line["id"]),
                )
        conn.execute(
            "UPDATE deliveries SET status = 'delivered', received_by = ?,"
            " delivered_at = ?, waiting_minutes = ?, distance_charge_cents = ?,"
            " waiting_charge_cents = ?, charge_cents = ? WHERE id = ?",
            (
                clean_received_by,
                delivered_at or db.now_iso(),
                pricing["waiting_minutes"],
                pricing["distance_charge_cents"],
                pricing["waiting_charge_cents"],
                pricing["charge_cents"],
                delivery_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="delivery.complete",
            entity_type="delivery",
            entity_id=delivery_id,
            detail={
                "reference": delivery["reference"],
                "received_by": clean_received_by,
                "delivered_quantity": sum(quantities.values()),
                "waiting_minutes": pricing["waiting_minutes"],
                "charge_cents": pricing["charge_cents"],
                "record_returns": record_returns,
            },
        )
        completed = delivery_row(conn, delivery_id)
        if record_returns:
            returns = []
            for sku, quantity in quantities.items():
                damaged = damaged_by_sku.get(sku, 0)
                if quantity == 0:
                    continue
                returns.append(
                    return_items(
                        db,
                        actor=actor,
                        hire_id=int(delivery["hire_id"]),
                        sku=sku,
                        returned=quantity - damaged,
                        damaged=damaged,
                    )
                )
            completed["returns"] = returns
        return completed
