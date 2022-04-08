"""The delivery note: what the driver carries and the customer signs.

One structured note per delivery -- lines, quantities planned, loaded
and delivered, weights, the charge breakdown and proof of delivery --
rendered as JSON for systems and plain text for the cab. The note is
derived from the delivery record every time, so it can never disagree
with what was planned, loaded or signed for.
"""

from __future__ import annotations

from standfast.deliveries import delivery_row
from standfast.money import format_money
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


def render_delivery_note(note: Row) -> str:
    """The delivery note as plain text for printing or the cab."""
    title = {
        "delivery": "DELIVERY NOTE",
        "collection": "COLLECTION NOTE",
        "transfer": "TRANSFER NOTE",
    }[str(note["kind"])]
    rows = [
        f"{title} {note['reference']} ({note['status']})",
        f"Date: {note['scheduled_date']} {note['window_start']}-{note['window_end']}",
    ]
    if note["hire_reference"]:
        rows.append(
            f"Hire: {note['hire_reference']}  Customer: {note['customer_name']}"
            + (f"  Site: {note['site_name']}" if note["site_name"] else "")
        )
    if note["from_yard_name"] or note["to_yard_name"]:
        rows.append(f"From: {note['from_yard_name'] or '-'}  To: {note['to_yard_name'] or '-'}")
    rows.append(
        f"Vehicle: {note['vehicle_registration'] or '-'}  "
        f"Driver: {note['driver_name'] or '-'}  Distance: {note['distance_km']} km"
    )
    rows.append("")
    rows.append("SKU            Qty  Loaded  Delivered  Weight kg  Description")
    for line in note["lines"]:
        rows.append(
            f"{line['sku']:<14} {line['quantity']:>4}  {line['loaded_quantity']:>6}  "
            f"{line['delivered_quantity']:>9}  {line['line_weight_kg']:>9}  "
            f"{line['component_name']}"
        )
        if line["condition_notes"]:
            rows.append(f"               condition: {line['condition_notes']}")
    rows.append("")
    rows.append(f"Totals: {note['total_quantity']} units, {note['total_weight_kg']} kg")
    charge = note["charge"]
    rows.append(
        f"Charge: base {format_money(int(charge['base_cents']))} + "
        f"distance {format_money(int(charge['distance_cents']))} + "
        f"waiting {format_money(int(charge['waiting_cents']))} "
        f"({charge['waiting_minutes']} min) = "
        f"{format_money(int(charge['total_cents']))}"
    )
    proof = note["proof"]
    if proof["received_by"]:
        rows.append(f"Received by: {proof['received_by']} at {proof['delivered_at']}")
    if note["notes"]:
        rows.append(f"Notes: {note['notes']}")
    return "\n".join(rows)
