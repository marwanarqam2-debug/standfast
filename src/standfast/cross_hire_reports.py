"""Cross-hire reports: margin against hire revenue, overdue kit.

Margin is only stated where an order is linked to a hire: revenue
is that hire's line for the component over its expected period,
cost is the borrowed units received over the cross-hire period.
Unlinked orders report cost with margin null -- inventing revenue
for them would flatter the number.
"""

from __future__ import annotations

from datetime import date

from standfast.billing import chargeable_weeks
from standfast.cross_hire import list_cross_hire
from standfast.store import Database, Row, fetch_all


def cross_hire_margin_report(db: Database, *, as_of: date) -> list[Row]:
    orders = list_cross_hire(db, as_of=as_of)
    hire_ids = {int(o["hire_id"]) for o in orders if o["hire_id"] is not None}
    revenue: dict[tuple[int, int], int] = {}
    if hire_ids:
        placeholders = ", ".join("?" for _ in hire_ids)
        with db.read() as conn:
            lines = fetch_all(
                conn,
                "SELECT hl.hire_id, hl.component_id, hl.quantity,"  # noqa: S608
                " hl.weekly_rate_cents, h.start_date, h.expected_end_date"
                " FROM hire_lines hl JOIN hires h ON h.id = hl.hire_id"
                f" WHERE hl.hire_id IN ({placeholders})",
                tuple(sorted(hire_ids)),
            )
        for line in lines:
            weeks = chargeable_weeks(
                date.fromisoformat(str(line["start_date"])),
                date.fromisoformat(str(line["expected_end_date"])),
            )
            key = (int(line["hire_id"]), int(line["component_id"]))
            revenue[key] = revenue.get(key, 0) + (
                int(line["quantity"]) * int(line["weekly_rate_cents"]) * weeks
            )
    rows: list[Row] = []
    for order in orders:
        if order["status"] == "cancelled":
            continue
        cost = int(order["period_cost_cents"])
        write_off = int(order["written_off_quantity"]) * int(order["replacement_cost_cents"])
        hire_revenue = (
            revenue.get((int(order["hire_id"]), int(order["component_id"])))
            if order["hire_id"] is not None
            else None
        )
        rows.append(
            {
                "reference": order["reference"],
                "supplier_name": order["supplier_name"],
                "sku": order["sku"],
                "status": order["status"],
                "hire_reference": order["hire_reference"],
                "received_quantity": order["received_quantity"],
                "on_hand_quantity": order["on_hand_quantity"],
                "period_cost_cents": cost,
                "write_off_cents": write_off,
                "hire_revenue_cents": hire_revenue,
                "margin_cents": (
                    hire_revenue - cost - write_off if hire_revenue is not None else None
                ),
                "overdue": order["overdue"],
                "days_overdue": order["days_overdue"],
            }
        )
    return rows


def cross_hire_overdue_report(db: Database, *, as_of: date) -> list[Row]:
    """Borrowed kit still on hand past its agreed return date."""
    return [
        {
            "reference": order["reference"],
            "supplier_name": order["supplier_name"],
            "sku": order["sku"],
            "on_hand_quantity": order["on_hand_quantity"],
            "period_to": order["period_to"],
            "days_overdue": order["days_overdue"],
            "weekly_rate_cents": order["weekly_rate_cents"],
            "overdue_cost_cents": (
                int(order["on_hand_quantity"])
                * int(order["weekly_rate_cents"])
                * chargeable_weeks(date.fromisoformat(str(order["period_to"])), as_of)
            ),
        }
        for order in list_cross_hire(db, as_of=as_of)
        if order["overdue"]
    ]


def cross_hire_exposure_report(db: Database, *, as_of: date) -> list[Row]:
    """What the yard currently owes each lending firm, in units and cents."""
    by_supplier: dict[str, Row] = {}
    for order in list_cross_hire(db, as_of=as_of):
        if order["status"] in ("returned", "cancelled"):
            continue
        entry = by_supplier.setdefault(
            str(order["supplier_name"]),
            {
                "supplier_name": order["supplier_name"],
                "orders": 0,
                "on_hand_quantity": 0,
                "period_cost_cents": 0,
                "write_off_cents": 0,
                "overdue_orders": 0,
            },
        )
        entry["orders"] += 1
        entry["on_hand_quantity"] += int(order["on_hand_quantity"])
        entry["period_cost_cents"] += int(order["period_cost_cents"])
        entry["write_off_cents"] += int(order["written_off_quantity"]) * int(
            order["replacement_cost_cents"]
        )
        entry["overdue_orders"] += 1 if order["overdue"] else 0
    return [by_supplier[name] for name in sorted(by_supplier)]
