"""Bulk rate adjustment and margin reporting.

A bulk adjustment moves every rate on a price list (or every
standard catalogue rate) by a signed basis-point change, rounded
half up per rate to whole cents -- the same rounding as discounts,
so +500 bp then -500 bp is documented as *not* an exact inverse.
Dry-run returns the identical preview without writing; a real run
records one history row per changed rate with the reason.
"""

from __future__ import annotations

from standfast.errors import ConflictError, ValidationError
from standfast.pricing import _price_list_row, _record_history
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor, require_text


def adjusted_rate(rate_cents: int, change_basis_points: int) -> int:
    """``rate`` moved by signed ``change`` bp, half up, never below 0."""
    if not -10_000 <= change_basis_points <= 100_000:
        raise ValidationError(
            f"change must be -10000..100000 basis points: {change_basis_points}",
            code="rate_change_invalid",
        )
    return (rate_cents * (10_000 + change_basis_points) + 5_000) // 10_000


def bulk_adjust_rates(
    db: Database,
    *,
    actor: str,
    change_basis_points: int,
    price_list_id: int | None = None,
    reason: str = "bulk adjustment",
    dry_run: bool = False,
) -> Row:
    """Adjust a price list's rates, or standard rates if no list given."""
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="reason")
    adjusted_rate(0, change_basis_points)  # validate range before any write
    with db.transaction() as conn:
        if price_list_id is not None:
            price_list = _price_list_row(conn, price_list_id)
            if price_list["status"] == "archived":
                raise ConflictError(
                    f"price list {price_list['name']!r} is archived; its rates are frozen",
                    code="price_list_archived",
                )
            rows = fetch_all(
                conn,
                "SELECT i.component_id, i.weekly_rate_cents AS rate, c.sku"
                " FROM price_list_items i JOIN components c ON c.id = i.component_id"
                " WHERE i.price_list_id = ? ORDER BY c.sku",
                (price_list_id,),
            )
        else:
            rows = fetch_all(
                conn,
                "SELECT id AS component_id, weekly_hire_rate_cents AS rate, sku"
                " FROM components WHERE status = 'active' ORDER BY sku",
            )
        changes: list[Row] = []
        for row in rows:
            old = int(row["rate"])
            new = adjusted_rate(old, change_basis_points)
            changes.append({"sku": row["sku"], "old_rate_cents": old, "new_rate_cents": new})
            if dry_run or new == old:
                continue
            if price_list_id is not None:
                conn.execute(
                    "UPDATE price_list_items SET weekly_rate_cents = ?, updated_by = ?,"
                    " updated_at = ? WHERE price_list_id = ? AND component_id = ?",
                    (new, actor, db.now_iso(), price_list_id, row["component_id"]),
                )
            else:
                conn.execute(
                    "UPDATE components SET weekly_hire_rate_cents = ? WHERE id = ?",
                    (new, row["component_id"]),
                )
            _record_history(
                conn,
                db,
                actor=actor,
                price_list_id=price_list_id,
                component_id=int(row["component_id"]),
                old_rate_cents=old,
                new_rate_cents=new,
                reason=clean_reason,
            )
        if not dry_run:
            db.audit(
                conn,
                actor=actor,
                action="pricing.bulk_adjust",
                entity_type="price_list" if price_list_id is not None else "component",
                entity_id=price_list_id,
                detail={
                    "change_basis_points": change_basis_points,
                    "reason": clean_reason,
                    "changed": sum(
                        1 for c in changes if c["old_rate_cents"] != c["new_rate_cents"]
                    ),
                },
            )
        return {
            "price_list_id": price_list_id,
            "change_basis_points": change_basis_points,
            "dry_run": dry_run,
            "changes": changes,
            "changed_count": sum(1 for c in changes if c["old_rate_cents"] != c["new_rate_cents"]),
        }


def margin_report(db: Database, *, price_list_id: int | None = None) -> Row:
    """Weekly rate against replacement cost: payback weeks per component.

    ``payback_weeks`` is replacement cost divided by weekly rate,
    rounded up -- how many hire-weeks until the rate has repaid the
    unit. A zero rate has no payback (``None``), never infinity.
    Rates come from the given price list where present, else the
    standard catalogue rate, and the source is named per row.
    """
    with db.read() as conn:
        if price_list_id is not None:
            _price_list_row(conn, price_list_id)
        rows = fetch_all(
            conn,
            "SELECT c.sku, c.name, c.category, c.replacement_cost_cents,"
            " c.weekly_hire_rate_cents AS standard_rate_cents,"
            " i.weekly_rate_cents AS list_rate_cents"
            " FROM components c"
            " LEFT JOIN price_list_items i"
            "   ON i.component_id = c.id AND i.price_list_id = ?"
            " WHERE c.status = 'active' ORDER BY c.sku",
            (price_list_id,),
        )
    components: list[Row] = []
    for row in rows:
        rate = (
            int(row["list_rate_cents"])
            if row["list_rate_cents"] is not None
            else int(row["standard_rate_cents"])
        )
        replacement = int(row["replacement_cost_cents"])
        components.append(
            {
                "sku": row["sku"],
                "name": row["name"],
                "category": row["category"],
                "weekly_rate_cents": rate,
                "rate_source": "price_list" if row["list_rate_cents"] is not None else "standard",
                "replacement_cost_cents": replacement,
                "payback_weeks": -(-replacement // rate) if rate > 0 else None,
                "annual_rate_cents": rate * 52,
            }
        )
    return {"price_list_id": price_list_id, "components": components}


def customer_tier_report(db: Database) -> Row:
    """Customers grouped by pricing tier, with discount/list coverage."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT COALESCE(pricing_tier, 'standard') AS tier, COUNT(*) AS customers,"
            " COALESCE(SUM(CASE WHEN discount_basis_points > 0 THEN 1 ELSE 0 END), 0)"
            "   AS discounted,"
            " COALESCE(SUM(CASE WHEN price_list_id IS NOT NULL THEN 1 ELSE 0 END), 0)"
            "   AS on_price_list,"
            " COALESCE(AVG(discount_basis_points), 0) AS avg_discount_bp"
            " FROM customers WHERE status != 'closed'"
            " GROUP BY COALESCE(pricing_tier, 'standard') ORDER BY tier",
        )
    return {
        "tiers": [
            {
                "tier": row["tier"],
                "customers": int(row["customers"]),
                "discounted": int(row["discounted"]),
                "on_price_list": int(row["on_price_list"]),
                "average_discount_basis_points": round(float(row["avg_discount_bp"])),
            }
            for row in rows
        ]
    }
