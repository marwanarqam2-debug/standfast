"""The delivery note data: what the driver carries and the customer signs.

One structured note per delivery -- lines, quantities planned, loaded
and delivered, weights, the charge breakdown and proof of delivery.
Rendering lives in :mod:`standfast.documents.operations`; this module
is the data, derived from the delivery record every time so it can
never disagree with what was planned, loaded or signed for.
"""

from __future__ import annotations

from standfast.deliveries import delivery_row
from standfast.store import Database, Row


def _kg(grams: int) -> str:
    """Whole grams as kilograms to three decimals, e.g. ``"800.000"``."""
    kg, remainder = divmod(grams, 1000)
    return f"{kg}.{remainder:03d}"


def delivery_note(db: Database, delivery_id: int) -> Row:
    """The delivery note as structured data."""
    with db.read() as conn:
        delivery = delivery_row(conn, delivery_id)
    lines = [
        {
            "sku": line["sku"],
            "component_name": line["component_name"],
            "quantity": line["quantity"],
            "loaded_quantity": line["loaded_quantity"],
            "delivered_quantity": line["delivered_quantity"],
            "unit_weight_grams": line["weight_grams"],
            "line_weight_grams": line["line_weight_grams"],
            "line_weight_kg": _kg(int(line["line_weight_grams"])),
            "unit_volume_litres": line["volume_litres"],
            "line_volume_litres": line["line_volume_litres"],
            "condition_notes": line["condition_notes"],
        }
        for line in delivery["lines"]
    ]
    return {
        "reference": delivery["reference"],
        "kind": delivery["kind"],
        "status": delivery["status"],
        "scheduled_date": delivery["scheduled_date"],
        "window_start": delivery["window_start"],
        "window_end": delivery["window_end"],
        "hire_reference": delivery["hire_reference"],
        "customer_name": delivery["customer_name"],
        "site_name": delivery["site_name"],
        "from_yard_name": delivery["from_yard_name"],
        "to_yard_name": delivery["to_yard_name"],
        "vehicle_registration": delivery["vehicle_registration"],
        "driver_name": delivery["driver_name"],
        "distance_km": delivery["distance_km"],
        "lines": lines,
        "total_quantity": delivery["total_quantity"],
        "total_loaded_quantity": delivery["total_loaded_quantity"],
        "total_delivered_quantity": delivery["total_delivered_quantity"],
        "total_weight_grams": delivery["total_weight_grams"],
        "total_weight_kg": _kg(int(delivery["total_weight_grams"])),
        "total_volume_litres": delivery["total_volume_litres"],
        "loaded_volume_litres": delivery["loaded_volume_litres"],
        "charge": {
            "base_cents": delivery["base_rate_cents"],
            "distance_cents": delivery["distance_charge_cents"],
            "waiting_cents": delivery["waiting_charge_cents"],
            "waiting_minutes": delivery["waiting_minutes"],
            "total_cents": delivery["charge_cents"],
        },
        "proof": {
            "received_by": delivery["received_by"],
            "delivered_at": delivery["delivered_at"],
        },
        "notes": delivery["notes"],
    }
