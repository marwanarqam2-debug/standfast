"""Sequenced plan steps, shared by erection and dismantle plans.

Both plan kinds sequence weighted steps that must resolve in
order, with progress as exact basis-point arithmetic. The rules
-- decoration (weights, progress, overdue), sequence blockers,
unresolved naming -- live here once; each plan kind keeps its
own tables, kinds and hold-point/recovery rules. Table names
come from the closed allowlist below, never from input.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.errors import ConflictError
from standfast.store import Row, fetch_all, require_row

_STEP_TABLES = frozenset({"erection_steps", "dismantle_steps"})
RESOLVED = ("completed", "skipped")


def fetch_steps(conn: sqlite3.Connection, table: str, plan_id: int) -> list[Row]:
    if table not in _STEP_TABLES:
        raise AssertionError(f"plan step table not allowlisted: {table}")
    return fetch_all(
        conn,
        f"SELECT * FROM {table} WHERE plan_id = ? ORDER BY sequence, id",  # noqa: S608
        (plan_id,),
    )


def fetch_step(conn: sqlite3.Connection, table: str, step_id: int, *, label: str, code: str) -> Row:
    if table not in _STEP_TABLES:
        raise AssertionError(f"plan step table not allowlisted: {table}")
    return require_row(
        conn,
        f"SELECT * FROM {table} WHERE id = ?",  # noqa: S608
        (step_id,),
        f"{label} step {step_id} does not exist",
        code=code,
    )


def decorate_plan(row: Row, steps: list[Row], *, as_of: date) -> Row:
    """Weights, exact progress and overdue count onto a plan row."""
    row["steps"] = steps
    row["step_count"] = len(steps)
    row["total_weight_bp"] = sum(int(step["weight_bp"]) for step in steps)
    row["progress_bp"] = sum(
        int(step["weight_bp"]) for step in steps if step["status"] == "completed"
    )
    row["resolved_bp"] = sum(int(step["weight_bp"]) for step in steps if step["status"] in RESOLVED)
    row["overdue_steps"] = sum(
        1
        for step in steps
        if step["status"] in ("pending", "in_progress")
        and date.fromisoformat(str(step["planned_end"])) < as_of
    )
    return row


def require_exact_weights(plan: Row, *, no_steps_code: str, weights_code: str) -> None:
    """Activation gate: steps exist and weights sum to exactly 10000bp."""
    if not plan["steps"]:
        raise ConflictError(f"plan {plan['reference']} has no steps", code=no_steps_code)
    if plan["total_weight_bp"] != 10_000:
        raise ConflictError(
            f"plan {plan['reference']} step weights sum to"
            f" {plan['total_weight_bp']}bp, not 10000bp; progress must be exact",
            code=weights_code,
        )


def require_sequence_clear(plan: Row, step: Row, *, code: str) -> None:
    """A step starts only when every earlier step is resolved."""
    blockers = [
        earlier
        for earlier in plan["steps"]
        if int(earlier["sequence"]) < int(step["sequence"]) and earlier["status"] not in RESOLVED
    ]
    if blockers:
        names = ", ".join(
            f"{blocker['sequence']}. {blocker['title']} ({blocker['status']})"
            for blocker in blockers
        )
        raise ConflictError(f"earlier steps are unresolved: {names}", code=code)


def require_all_resolved(plan: Row, *, code: str) -> None:
    unresolved = [step for step in plan["steps"] if step["status"] not in RESOLVED]
    if unresolved:
        names = ", ".join(f"{step['sequence']}. {step['title']}" for step in unresolved)
        raise ConflictError(f"unresolved steps remain: {names}", code=code)
