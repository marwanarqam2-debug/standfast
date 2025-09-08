"""Waiver claims and the waiver income report.

Claim arithmetic is exact and stated in full: excess first (up
to the damage), then offset up to the per-claim cap and whatever
aggregate remains, then the customer pays the rest. The income
report nets premiums (active and cancelled alike -- cancelled
premiums were still charged until cancellation is refunded
outside this system, and the report says so) against offsets.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction

from standfast.errors import StateError
from standfast.money import round_half_up
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, require_row
from standfast.validate import require_actor, require_positive_int, require_status, require_text
from standfast.waivers import waiver_row


def claim_split(
    *,
    damage_cents: int,
    excess_cents: int,
    cap_cents: int | None,
    aggregate_remaining_cents: int | None,
) -> tuple[int, int, int]:
    """(excess applied, offset, customer pays) for one claim, exact."""
    excess_applied = min(excess_cents, damage_cents)
    coverable = damage_cents - excess_applied
    offset = coverable
    if cap_cents is not None:
        offset = min(offset, cap_cents)
    if aggregate_remaining_cents is not None:
        offset = min(offset, max(aggregate_remaining_cents, 0))
    return excess_applied, offset, damage_cents - excess_applied - offset


def record_claim(
    db: Database,
    *,
    actor: str,
    waiver_id: int,
    claim_on: date,
    damage_cents: int,
    description: str,
) -> Row:
    """Record a damage claim against active cover, split exactly."""
    actor = require_actor(actor)
    require_positive_int(damage_cents, field="damage")
    clean_description = require_text(description, field="claim description")
    with db.transaction() as conn:
        waiver = waiver_row(conn, waiver_id)
        require_status(
            waiver,
            ("active",),
            f"waiver {waiver['reference']} is {waiver['status']}; claims need active cover",
            code="waiver_transition_invalid",
        )
        if claim_on.isoformat() < str(waiver["attached_on"]):
            raise StateError(
                "claim predates the waiver attachment",
                code="waiver_claim_dates_invalid",
            )
        prior_offset = int(
            conn.execute(
                "SELECT COALESCE(SUM(offset_cents), 0) FROM waiver_claims WHERE hire_waiver_id = ?",
                (waiver_id,),
            ).fetchone()[0]
        )
        aggregate = waiver["aggregate_cap_cents"]
        remaining = int(aggregate) - prior_offset if aggregate is not None else None
        excess_applied, offset, customer_pays = claim_split(
            damage_cents=damage_cents,
            excess_cents=int(waiver["excess_cents"]),
            cap_cents=waiver["cap_cents"],
            aggregate_remaining_cents=remaining,
        )
        cursor = conn.execute(
            "INSERT INTO waiver_claims (reference, hire_waiver_id, claim_on,"
            " damage_cents, excess_applied_cents, offset_cents,"
            " customer_pays_cents, description, recorded_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                waiver_id,
                claim_on.isoformat(),
                damage_cents,
                excess_applied,
                offset,
                customer_pays,
                clean_description,
                actor,
                db.now_iso(),
            ),
        )
        claim_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "waiver_claims", claim_id, "WCL")
        db.audit(
            conn,
            actor,
            "waiver.claim",
            "hire_waiver",
            waiver_id,
            {
                "claim_reference": reference,
                "damage_cents": damage_cents,
                "offset_cents": offset,
                "customer_pays_cents": customer_pays,
            },
        )
        return require_row(
            conn,
            "SELECT c.*, w.reference AS waiver_reference FROM waiver_claims c"
            " JOIN hire_waivers w ON w.id = c.hire_waiver_id WHERE c.id = ?",
            (claim_id,),
            "waiver claim vanished",
            code="waiver_claim_not_found",
        )


def waiver_income_report(
    db: Database, *, date_from: date | None = None, date_to: date | None = None
) -> Row:
    """Premiums, offsets and net by product over an optional period.

    Premiums count by attach date, offsets by claim date; a
    period therefore shows cash-basis movement, stated plainly.
    Loss ratio is offsets over premiums in basis points, ``None``
    when no premium was written -- never a fake zero.
    """
    with db.read() as conn:
        products = fetch_all(conn, "SELECT * FROM waiver_products ORDER BY code")
        premiums = fetch_all(
            conn,
            "SELECT product_id, COUNT(*) AS waivers,"
            " COALESCE(SUM(premium_cents), 0) AS premium_cents,"
            " COALESCE(SUM(hire_value_cents), 0) AS hire_value_cents"
            " FROM hire_waivers"
            " WHERE (? IS NULL OR attached_on >= ?) AND (? IS NULL OR attached_on <= ?)"
            " GROUP BY product_id",
            (
                date_from.isoformat() if date_from else None,
                date_from.isoformat() if date_from else None,
                date_to.isoformat() if date_to else None,
                date_to.isoformat() if date_to else None,
            ),
        )
        offsets = fetch_all(
            conn,
            "SELECT w.product_id, COUNT(*) AS claims,"
            " COALESCE(SUM(c.damage_cents), 0) AS damage_cents,"
            " COALESCE(SUM(c.offset_cents), 0) AS offset_cents,"
            " COALESCE(SUM(c.customer_pays_cents), 0) AS customer_pays_cents"
            " FROM waiver_claims c JOIN hire_waivers w ON w.id = c.hire_waiver_id"
            " WHERE (? IS NULL OR c.claim_on >= ?) AND (? IS NULL OR c.claim_on <= ?)"
            " GROUP BY w.product_id",
            (
                date_from.isoformat() if date_from else None,
                date_from.isoformat() if date_from else None,
                date_to.isoformat() if date_to else None,
                date_to.isoformat() if date_to else None,
            ),
        )
    premium_by_product = {int(row["product_id"]): row for row in premiums}
    offset_by_product = {int(row["product_id"]): row for row in offsets}
    rows: list[Row] = []
    totals = {"premium_cents": 0, "offset_cents": 0, "damage_cents": 0}
    for product in products:
        premium_row = premium_by_product.get(int(product["id"]), {})
        offset_row = offset_by_product.get(int(product["id"]), {})
        premium = int(premium_row.get("premium_cents", 0))
        offset = int(offset_row.get("offset_cents", 0))
        totals["premium_cents"] += premium
        totals["offset_cents"] += offset
        totals["damage_cents"] += int(offset_row.get("damage_cents", 0))
        rows.append(
            {
                "product_id": int(product["id"]),
                "code": product["code"],
                "name": product["name"],
                "waivers": int(premium_row.get("waivers", 0)),
                "hire_value_cents": int(premium_row.get("hire_value_cents", 0)),
                "premium_cents": premium,
                "claims": int(offset_row.get("claims", 0)),
                "damage_cents": int(offset_row.get("damage_cents", 0)),
                "offset_cents": offset,
                "customer_pays_cents": int(offset_row.get("customer_pays_cents", 0)),
                "net_cents": premium - offset,
                "loss_ratio_bp": (
                    round_half_up(Fraction(offset * 10000, premium)) if premium else None
                ),
            }
        )
    return {
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "basis": "premiums by attach date, offsets by claim date (cash basis)",
        "products": rows,
        "totals": {
            **totals,
            "net_cents": totals["premium_cents"] - totals["offset_cents"],
            "loss_ratio_bp": (
                round_half_up(Fraction(totals["offset_cents"] * 10000, totals["premium_cents"]))
                if totals["premium_cents"]
                else None
            ),
        },
    }


def waiver_exposure_report(db: Database) -> Row:
    """Remaining aggregate cover on active waivers, by customer.

    Uncapped waivers are counted separately and their remaining
    cover is ``None`` in aggregate -- summing capped remainder
    with uncapped cover would state a finite number for an
    open-ended exposure.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.id AS customer_id, c.name AS customer_name,"
            " COUNT(*) AS active_waivers,"
            " SUM(CASE WHEN w.aggregate_cap_cents IS NULL THEN 1 ELSE 0 END)"
            "   AS uncapped_waivers,"
            " COALESCE(SUM(w.aggregate_cap_cents), 0) AS aggregate_cap_cents,"
            " COALESCE(SUM((SELECT COALESCE(SUM(cl.offset_cents), 0)"
            "   FROM waiver_claims cl WHERE cl.hire_waiver_id = w.id)), 0)"
            "   AS offset_cents"
            " FROM hire_waivers w JOIN hires h ON h.id = w.hire_id"
            " JOIN customers c ON c.id = h.customer_id"
            " WHERE w.status = 'active' GROUP BY c.id ORDER BY c.name",
        )
    customers: list[Row] = []
    for row in rows:
        capped_remaining = int(row["aggregate_cap_cents"]) - int(row["offset_cents"])
        customers.append(
            {
                "customer_id": int(row["customer_id"]),
                "customer_name": row["customer_name"],
                "active_waivers": int(row["active_waivers"]),
                "uncapped_waivers": int(row["uncapped_waivers"]),
                "capped_remaining_cents": capped_remaining,
                "remaining_cents": (None if int(row["uncapped_waivers"]) else capped_remaining),
            }
        )
    return {"customers": customers}
