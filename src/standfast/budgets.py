"""Budgets: a named run of months, lines per category, yard shares.

A budget starts as a draft you can edit freely. Activating freezes
the shape (lines and allocations stop changing) so variance reports
compare actuals against the plan that was actually approved, not
one quietly edited to match. Closing ends the period; a closed
budget is history and stays readable.

Categories are closed and each belongs to exactly one kind --
revenue or cost -- decided here, once. ``other_revenue`` and
``other_cost`` have no operational actuals feed; they exist so a
plan can carry them, and variance reports say so rather than
pretending a zero actual is a measurement.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date

from standfast.errors import ConflictError, NotFoundError, StateError, ValidationError
from standfast.money import require_non_negative_cents
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one, require_row
from standfast.validate import optional_text, require_actor, require_choice, require_text

REVENUE_CATEGORIES = ("hire_revenue", "transport_revenue", "other_revenue")
COST_CATEGORIES = (
    "labour",
    "fuel",
    "repairs",
    "cross_hire",
    "subcontractors",
    "purchases",
    "other_cost",
)
BUDGET_CATEGORIES = REVENUE_CATEGORIES + COST_CATEGORIES
BUDGET_STATUSES = ("draft", "active", "closed")

_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def category_kind(category: str) -> str:
    """``revenue`` or ``cost`` for a budget category."""
    require_choice(category, BUDGET_CATEGORIES, field="budget category")
    return "revenue" if category in REVENUE_CATEGORIES else "cost"


def parse_month(text: str, *, field: str = "month") -> str:
    """Validate a ``YYYY-MM`` month, returned unchanged."""
    if not _MONTH.match(text or ""):
        raise ValidationError(f"{field} must be YYYY-MM, got {text!r}", code="month_invalid")
    return text


def month_add(month: str, offset: int) -> str:
    """The month ``offset`` months after ``month`` (negative allowed)."""
    parse_month(month)
    year, mon = int(month[:4]), int(month[5:7])
    total = year * 12 + (mon - 1) + offset
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def budget_months(start_month: str, months: int) -> list[str]:
    return [month_add(start_month, offset) for offset in range(months)]


def month_of(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _budget_row(conn: sqlite3.Connection, budget_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM budgets WHERE id = ?",
        (budget_id,),
        f"budget {budget_id} does not exist",
        code="budget_not_found",
    )


def _require_draft(row: Row, action: str) -> None:
    if row["status"] != "draft":
        raise StateError(
            f"budget {row['reference']} is {row['status']}; {action} needs a draft",
            code="budget_not_draft",
        )


def create_budget(
    db: Database,
    *,
    actor: str,
    name: str,
    start_month: str,
    months: int = 12,
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_name = require_text(name, field="budget name")
    parse_month(start_month, field="start month")
    if not 1 <= months <= 36:
        raise ValidationError("months must be between 1 and 36", code="budget_months_invalid")
    with db.transaction() as conn:
        duplicate = fetch_one(
            conn,
            "SELECT id FROM budgets WHERE name = ? AND status != 'closed'",
            (clean_name,),
        )
        if duplicate is not None:
            raise ConflictError(
                f"an open budget named {clean_name!r} already exists as budget {duplicate['id']}",
                code="budget_duplicate",
            )
        cursor = conn.execute(
            "INSERT INTO budgets (reference, name, start_month, months, notes,"
            " created_by, created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                start_month,
                months,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        budget_id = int(cursor.lastrowid or 0)
        assign_reference(conn, "budgets", budget_id, "BUD")
        db.audit(
            conn,
            actor=actor,
            action="budget.create",
            entity_type="budget",
            entity_id=budget_id,
            detail={"name": clean_name, "start_month": start_month, "months": months},
        )
        return _budget_row(conn, budget_id)


def get_budget(db: Database, budget_id: int) -> Row:
    with db.read() as conn:
        row = _budget_row(conn, budget_id)
        row["months_list"] = budget_months(str(row["start_month"]), int(row["months"]))
        row["lines"] = fetch_all(
            conn,
            "SELECT * FROM budget_lines WHERE budget_id = ? ORDER BY month, category",
            (budget_id,),
        )
        for line in row["lines"]:
            line["kind"] = category_kind(str(line["category"]))
        row["allocations"] = fetch_all(
            conn,
            "SELECT a.yard_id, y.name AS yard_name, a.allocation_bp"
            " FROM budget_allocations a JOIN yards y ON y.id = a.yard_id"
            " WHERE a.budget_id = ? ORDER BY y.name",
            (budget_id,),
        )
        row["total_revenue_cents"] = sum(
            int(line["amount_cents"]) for line in row["lines"] if line["kind"] == "revenue"
        )
        row["total_cost_cents"] = sum(
            int(line["amount_cents"]) for line in row["lines"] if line["kind"] == "cost"
        )
        return row


def list_budgets(db: Database, *, status: str | None = None) -> list[Row]:
    if status is not None:
        require_choice(status, BUDGET_STATUSES, field="budget status")
    sql = (
        "SELECT b.*, COALESCE(SUM(l.amount_cents), 0) AS lines_total_cents,"
        " COUNT(l.id) AS line_count FROM budgets b"
        " LEFT JOIN budget_lines l ON l.budget_id = b.id"
    )
    params: tuple[object, ...] = ()
    if status is not None:
        sql += " WHERE b.status = ?"
        params = (status,)
    sql += " GROUP BY b.id ORDER BY b.start_month, b.id"
    with db.read() as conn:
        return fetch_all(conn, sql, params)


def set_budget_line(
    db: Database,
    *,
    actor: str,
    budget_id: int,
    category: str,
    month: str,
    amount_cents: int,
    notes: str | None = None,
) -> Row:
    """Set one category/month amount on a draft budget (upsert)."""
    actor = require_actor(actor)
    category_kind(category)
    parse_month(month)
    require_non_negative_cents(amount_cents, field="budget amount")
    with db.transaction() as conn:
        budget = _budget_row(conn, budget_id)
        _require_draft(budget, "setting lines")
        allowed = budget_months(str(budget["start_month"]), int(budget["months"]))
        if month not in allowed:
            raise ValidationError(
                f"month {month} is outside budget {budget['reference']}"
                f" ({allowed[0]} to {allowed[-1]})",
                code="budget_month_outside",
            )
        conn.execute(
            "INSERT INTO budget_lines (budget_id, category, month, amount_cents,"
            " notes, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (budget_id, category, month)"
            " DO UPDATE SET amount_cents = excluded.amount_cents, notes = excluded.notes",
            (
                budget_id,
                category,
                month,
                amount_cents,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="budget.line_set",
            entity_type="budget",
            entity_id=budget_id,
            detail={"category": category, "month": month, "amount_cents": amount_cents},
        )
        row = fetch_one(
            conn,
            "SELECT * FROM budget_lines WHERE budget_id = ? AND category = ? AND month = ?",
            (budget_id, category, month),
        )
        assert row is not None
        row["kind"] = category_kind(category)
        return row


def spread_annual_line(
    db: Database,
    *,
    actor: str,
    budget_id: int,
    category: str,
    total_cents: int,
) -> list[Row]:
    """Spread a total evenly across the budget's months, exact cents.

    The remainder lands on the earliest months one cent at a time, so
    the lines always sum to the total asked for.
    """
    actor = require_actor(actor)
    category_kind(category)
    require_non_negative_cents(total_cents, field="budget total")
    with db.read() as conn:
        budget = _budget_row(conn, budget_id)
    months = budget_months(str(budget["start_month"]), int(budget["months"]))
    base, remainder = divmod(total_cents, len(months))
    rows = []
    for index, month in enumerate(months):
        rows.append(
            set_budget_line(
                db,
                actor=actor,
                budget_id=budget_id,
                category=category,
                month=month,
                amount_cents=base + (1 if index < remainder else 0),
            )
        )
    return rows


def set_allocation(
    db: Database,
    *,
    actor: str,
    budget_id: int,
    yard_id: int,
    allocation_bp: int,
) -> Row:
    """Set one yard's cost-centre share; shares may not exceed 100%."""
    actor = require_actor(actor)
    if not 0 <= allocation_bp <= 10000:
        raise ValidationError(
            "allocation must be between 0 and 10000 basis points", code="allocation_invalid"
        )
    with db.transaction() as conn:
        budget = _budget_row(conn, budget_id)
        _require_draft(budget, "setting allocations")
        yard = fetch_one(conn, "SELECT id, name FROM yards WHERE id = ?", (yard_id,))
        if yard is None:
            raise NotFoundError(f"yard {yard_id} does not exist", code="yard_not_found")
        others = fetch_one(
            conn,
            "SELECT COALESCE(SUM(allocation_bp), 0) AS total FROM budget_allocations"
            " WHERE budget_id = ? AND yard_id != ?",
            (budget_id, yard_id),
        )
        assert others is not None
        if int(others["total"]) + allocation_bp > 10000:
            raise ConflictError(
                f"allocations would total {int(others['total']) + allocation_bp}bp,"
                " over 10000bp (100%)",
                code="allocation_over_100",
            )
        if allocation_bp == 0:
            conn.execute(
                "DELETE FROM budget_allocations WHERE budget_id = ? AND yard_id = ?",
                (budget_id, yard_id),
            )
        else:
            conn.execute(
                "INSERT INTO budget_allocations (budget_id, yard_id, allocation_bp)"
                " VALUES (?, ?, ?) ON CONFLICT (budget_id, yard_id)"
                " DO UPDATE SET allocation_bp = excluded.allocation_bp",
                (budget_id, yard_id, allocation_bp),
            )
        db.audit(
            conn,
            actor=actor,
            action="budget.allocation_set",
            entity_type="budget",
            entity_id=budget_id,
            detail={"yard_id": yard_id, "allocation_bp": allocation_bp},
        )
        return {
            "budget_id": budget_id,
            "yard_id": yard_id,
            "yard_name": yard["name"],
            "allocation_bp": allocation_bp,
        }


def _transition(db: Database, *, actor: str, budget_id: int, target: str) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        budget = _budget_row(conn, budget_id)
        current = str(budget["status"])
        allowed = {"active": "draft", "closed": "active"}
        if allowed.get(target) != current:
            raise StateError(
                f"budget {budget['reference']} is {current}; cannot become {target}",
                code="budget_transition",
            )
        if target == "active":
            lines = fetch_one(
                conn, "SELECT COUNT(*) AS n FROM budget_lines WHERE budget_id = ?", (budget_id,)
            )
            assert lines is not None
            if int(lines["n"]) == 0:
                raise StateError("a budget with no lines cannot be activated", code="budget_empty")
            conn.execute(
                "UPDATE budgets SET status = 'active', activated_by = ?, activated_at = ?"
                " WHERE id = ?",
                (actor, db.now_iso(), budget_id),
            )
        else:
            conn.execute(
                "UPDATE budgets SET status = 'closed', closed_by = ?, closed_at = ? WHERE id = ?",
                (actor, db.now_iso(), budget_id),
            )
        db.audit(
            conn,
            actor=actor,
            action=f"budget.{target}",
            entity_type="budget",
            entity_id=budget_id,
            detail={"from": current},
        )
        return _budget_row(conn, budget_id)


def activate_budget(db: Database, *, actor: str, budget_id: int) -> Row:
    return _transition(db, actor=actor, budget_id=budget_id, target="active")


def close_budget(db: Database, *, actor: str, budget_id: int) -> Row:
    return _transition(db, actor=actor, budget_id=budget_id, target="closed")
