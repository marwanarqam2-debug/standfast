"""Customer health: one stated score from four stated components.

Weights are fixed and published here, not tuned per customer:
payment 40%, utilisation 25%, disputes 20%, tenure 15%. Every
component is an exact ``Fraction``; the score is the weighted
sum renormalised over the components that exist. A customer with
no due invoices has no payment component -- ``None``, stated --
rather than a flattering invented one, and the remaining weights
scale up so the score stays on the same 0-10000 basis-point
scale. Bands: strong >= 8000, stable >= 6000, watch >= 4000,
otherwise at_risk.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from fractions import Fraction

from standfast.errors import ConflictError
from standfast.store import Database, Row, fetch_all, require_row
from standfast.validate import require_actor

WEIGHTS_BP = {"payment": 4000, "utilisation": 2500, "disputes": 2000, "tenure": 1500}
BANDS = ("strong", "stable", "watch", "at_risk")
_TENURE_FULL_DAYS = 730
_UTILISATION_FULL_HIRES = 12


def _bp(value: Fraction) -> int:
    """Fraction of one to basis points, half-up, exact."""
    scaled = value * 10000 + Fraction(1, 2)
    return scaled.numerator // scaled.denominator


def band_for(score_bp: int) -> str:
    if score_bp >= 8000:
        return "strong"
    if score_bp >= 6000:
        return "stable"
    if score_bp >= 4000:
        return "watch"
    return "at_risk"


def _payment_component(conn: sqlite3.Connection, customer_id: int, as_of: date) -> Fraction | None:
    """Share of due issued invoices settled in full by their due date."""
    row = conn.execute(
        "SELECT COUNT(*) AS due,"
        " COALESCE(SUM(CASE WHEN settled_cents >= total_cents"
        "   AND settled_on <= due_on THEN 1 ELSE 0 END), 0) AS on_time"
        " FROM ("
        "   SELECT i.total_cents, i.due_on,"
        "     COALESCE((SELECT SUM(amount_cents) FROM payments p"
        "       WHERE p.invoice_id = i.id), 0)"
        "     + COALESCE((SELECT SUM(amount_cents) FROM credit_notes cn"
        "       WHERE cn.invoice_id = i.id), 0) AS settled_cents,"
        "     MAX(COALESCE((SELECT MAX(paid_on) FROM payments p"
        "       WHERE p.invoice_id = i.id), ''),"
        "       COALESCE((SELECT MAX(issued_on) FROM credit_notes cn"
        "       WHERE cn.invoice_id = i.id), '')) AS settled_on"
        "   FROM invoices i"
        "   WHERE i.customer_id = ? AND i.status = 'issued'"
        "     AND i.due_on <= ? AND i.total_cents > 0"
        " )",
        (customer_id, as_of.isoformat()),
    ).fetchone()
    due = int(row["due"])
    if due == 0:
        return None
    return Fraction(int(row["on_time"]), due)


def _disputes_component(conn: sqlite3.Connection, customer_id: int) -> Fraction:
    """Closed share of all disputes; no disputes is a clean record."""
    row = conn.execute(
        "SELECT COUNT(*) AS total,"
        " COALESCE(SUM(CASE WHEN status IN ('open', 'under_review')"
        "   THEN 1 ELSE 0 END), 0) AS open_count"
        " FROM disputes WHERE customer_id = ?",
        (customer_id,),
    ).fetchone()
    total = int(row["total"])
    if total == 0:
        return Fraction(1)
    return Fraction(total - int(row["open_count"]), total)


def _utilisation_component(conn: sqlite3.Connection, customer_id: int, as_of: date) -> Fraction:
    """Hires started in the last year, twelve or more is full."""
    since = (as_of - timedelta(days=364)).isoformat()
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM hires WHERE customer_id = ?"
        " AND status != 'cancelled' AND start_date >= ? AND start_date <= ?",
        (customer_id, since, as_of.isoformat()),
    ).fetchone()
    return min(Fraction(1), Fraction(int(row["n"]), _UTILISATION_FULL_HIRES))


def _tenure_component(customer: Row, as_of: date) -> Fraction:
    created = date.fromisoformat(str(customer["created_at"])[:10])
    days = max(0, (as_of - created).days)
    return min(Fraction(1), Fraction(days, _TENURE_FULL_DAYS))


def customer_health(db: Database, customer_id: int, *, as_of: date | None = None) -> Row:
    """Live health score with every component and weight stated."""
    effective = as_of or date.today()
    with db.read() as conn:
        customer = require_row(
            conn,
            "SELECT * FROM customers WHERE id = ?",
            (customer_id,),
            f"customer {customer_id} does not exist",
            code="customer_not_found",
        )
        components: dict[str, Fraction | None] = {
            "payment": _payment_component(conn, customer_id, effective),
            "utilisation": _utilisation_component(conn, customer_id, effective),
            "disputes": _disputes_component(conn, customer_id),
            "tenure": _tenure_component(customer, effective),
        }
    present_weight = sum(
        WEIGHTS_BP[name] for name, value in components.items() if value is not None
    )
    score = (
        sum(
            (value * WEIGHTS_BP[name] for name, value in components.items() if value is not None),
            Fraction(0),
        )
        / present_weight
    )
    score_bp = _bp(score)
    return {
        "customer_id": customer_id,
        "customer_name": customer["name"],
        "customer_status": customer["status"],
        "as_of": effective.isoformat(),
        "score_bp": score_bp,
        "band": band_for(score_bp),
        "weights_bp": dict(WEIGHTS_BP),
        "components_bp": {
            name: (_bp(value) if value is not None else None) for name, value in components.items()
        },
    }


def health_watchlist(db: Database, *, as_of: date | None = None, below_bp: int = 6000) -> list[Row]:
    """Non-closed customers scoring below the threshold, worst first."""
    effective = as_of or date.today()
    with db.read() as conn:
        ids = [
            int(row["id"])
            for row in fetch_all(
                conn, "SELECT id FROM customers WHERE status != 'closed' ORDER BY id"
            )
        ]
    rows = [customer_health(db, customer_id, as_of=effective) for customer_id in ids]
    return sorted(
        (row for row in rows if int(row["score_bp"]) < below_bp),
        key=lambda row: (int(row["score_bp"]), int(row["customer_id"])),
    )


def snapshot_customer_health(
    db: Database,
    *,
    actor: str,
    customer_id: int,
    as_of: date | None = None,
    replace: bool = False,
) -> Row:
    """Freeze one day's score; same-day repeats need explicit replace."""
    actor = require_actor(actor)
    effective = as_of or date.today()
    health = customer_health(db, customer_id, as_of=effective)
    components = health["components_bp"]
    with db.transaction() as conn:
        existing = conn.execute(
            "SELECT id FROM customer_health_snapshots WHERE customer_id = ? AND as_of = ?",
            (customer_id, effective.isoformat()),
        ).fetchone()
        if existing is not None and not replace:
            raise ConflictError(
                f"customer {customer_id} already has a health snapshot"
                f" for {effective.isoformat()}; pass replace to overwrite it",
                code="health_snapshot_exists",
            )
        if existing is not None:
            conn.execute(
                "DELETE FROM customer_health_snapshots WHERE id = ?", (int(existing["id"]),)
            )
        cursor = conn.execute(
            "INSERT INTO customer_health_snapshots (customer_id, as_of, score_bp, band,"
            " payment_bp, disputes_bp, utilisation_bp, tenure_bp, created_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                customer_id,
                effective.isoformat(),
                int(health["score_bp"]),
                str(health["band"]),
                components["payment"],
                int(components["disputes"]),
                int(components["utilisation"]),
                int(components["tenure"]),
                actor,
                db.now_iso(),
            ),
        )
        snapshot_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "health.snapshot",
            "customer",
            customer_id,
            {
                "as_of": effective.isoformat(),
                "score_bp": int(health["score_bp"]),
                "band": str(health["band"]),
                "replaced": existing is not None,
            },
        )
        return require_row(
            conn,
            "SELECT * FROM customer_health_snapshots WHERE id = ?",
            (snapshot_id,),
            f"health snapshot {snapshot_id} does not exist",
            code="health_snapshot_not_found",
        )


def snapshot_all_health(
    db: Database, *, actor: str, as_of: date | None = None, replace: bool = False
) -> Row:
    """Snapshot every non-closed customer; existing days are counted."""
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.read() as conn:
        ids = [
            int(row["id"])
            for row in fetch_all(
                conn, "SELECT id FROM customers WHERE status != 'closed' ORDER BY id"
            )
        ]
    created = 0
    skipped = 0
    for customer_id in ids:
        try:
            snapshot_customer_health(
                db, actor=actor, customer_id=customer_id, as_of=effective, replace=replace
            )
            created += 1
        except ConflictError:
            skipped += 1
    return {"as_of": effective.isoformat(), "created": created, "skipped_existing": skipped}


def health_trend(db: Database, customer_id: int) -> list[Row]:
    """Stored snapshots oldest first with exact score deltas."""
    with db.read() as conn:
        require_row(
            conn,
            "SELECT id FROM customers WHERE id = ?",
            (customer_id,),
            f"customer {customer_id} does not exist",
            code="customer_not_found",
        )
        rows = fetch_all(
            conn,
            "SELECT * FROM customer_health_snapshots WHERE customer_id = ? ORDER BY as_of, id",
            (customer_id,),
        )
    previous: int | None = None
    for row in rows:
        row["score_delta_bp"] = None if previous is None else int(row["score_bp"]) - previous
        previous = int(row["score_bp"])
    return rows
