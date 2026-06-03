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
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from standfast.errors import ConflictError, ValidationError
from standfast.store import Database, Row, fetch_all, filtered_rows, require_row
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_date_range,
    require_status,
    require_text,
)

_STEP_TABLES = frozenset({"erection_steps", "dismantle_steps"})
RESOLVED = ("completed", "skipped")

#: field -> (table, label, error code); closed per plan kind.
LinkSpec = dict[str, tuple[str, str, str]]


def require_link(links: LinkSpec, conn: sqlite3.Connection, field: str, value: int | None) -> None:
    """An optional plan link must name an existing row."""
    if value is None:
        return
    table, label, code = links[field]
    require_row(
        conn,
        f"SELECT id FROM {table} WHERE id = ?",  # noqa: S608
        (value,),
        f"{label} {value} does not exist",
        code=code,
    )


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


# -- Shared lifecycle ---------------------------------------------------
# Erection and dismantle plans differ in tables, error-code prefix
# and two hooks (hold-point sign-off, recovery recording); the
# transitions themselves -- guards, updates, audit, re-read -- are
# one implementation parameterised by PlanKind.

PlanRow = Callable[[sqlite3.Connection, int], Row]
StepRow = Callable[[sqlite3.Connection, int], Row]
# (extra SET clause with ? placeholders, params, audit extras)
CompleteHook = Callable[[sqlite3.Connection, Row, Row, str], tuple[str, tuple[Any, ...], Row]]


@dataclass(frozen=True)
class PlanKind:
    """One plan kind's tables, code prefix and row readers."""

    name: str  # "erection" / "dismantle": audit + error-code prefix
    plan_table: str
    step_table: str
    plan_row: Callable[..., Row]

    def step_row(self, conn: sqlite3.Connection, step_id: int) -> Row:
        return fetch_step(
            conn, self.step_table, step_id, label=self.name, code=self.code("step_not_found")
        )

    @property
    def entity(self) -> str:
        return f"{self.name}_plan"

    def code(self, suffix: str) -> str:
        return f"{self.name}_{suffix}"


def _active_plan(kind: PlanKind, conn: sqlite3.Connection, plan_id: int, *, as_of: date) -> Row:
    plan = kind.plan_row(conn, plan_id, as_of=as_of)
    require_status(
        plan,
        ("active",),
        f"plan {plan['reference']} is {plan['status']}, not active",
        code=kind.code("plan_not_active"),
    )
    return plan


def activate_plan(
    kind: PlanKind,
    db: Database,
    *,
    actor: str,
    plan_id: int,
    as_of: date | None = None,
    extra_check: Callable[[Row], None] | None = None,
) -> Row:
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = kind.plan_row(conn, plan_id, as_of=effective)
        require_status(
            plan,
            ("draft",),
            f"plan {plan['reference']} is {plan['status']}, not draft",
            code=kind.code("plan_not_draft"),
        )
        require_exact_weights(
            plan,
            no_steps_code=kind.code("plan_no_steps"),
            weights_code=kind.code("weights_not_10000"),
        )
        if extra_check is not None:
            extra_check(plan)
        conn.execute(
            f"UPDATE {kind.plan_table} SET status = 'active', actual_start = ?"  # noqa: S608
            " WHERE id = ?",
            (effective.isoformat(), plan_id),
        )
        db.audit(
            conn,
            actor,
            f"{kind.name}.plan_activate",
            kind.entity,
            plan_id,
            {"steps": plan["step_count"]},
        )
        return kind.plan_row(conn, plan_id, as_of=effective)


def start_step(
    kind: PlanKind, db: Database, *, actor: str, step_id: int, as_of: date | None = None
) -> Row:
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        step = kind.step_row(conn, step_id)
        plan = _active_plan(kind, conn, int(step["plan_id"]), as_of=effective)
        require_status(
            step,
            ("pending",),
            f"step {step['sequence']} is {step['status']}, not pending",
            code=kind.code("step_not_pending"),
        )
        require_sequence_clear(plan, step, code=kind.code("step_blocked"))
        conn.execute(
            f"UPDATE {kind.step_table} SET status = 'in_progress', actual_start = ?"  # noqa: S608
            " WHERE id = ?",
            (effective.isoformat(), step_id),
        )
        db.audit(
            conn,
            actor,
            f"{kind.name}.step_start",
            kind.entity,
            int(step["plan_id"]),
            {"step_id": step_id, "sequence": step["sequence"]},
        )
        return kind.step_row(conn, step_id)


def complete_step(
    kind: PlanKind,
    db: Database,
    *,
    actor: str,
    step_id: int,
    as_of: date | None = None,
    delay_reason: str | None = None,
    hook: CompleteHook | None = None,
) -> Row:
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        step = kind.step_row(conn, step_id)
        plan = _active_plan(kind, conn, int(step["plan_id"]), as_of=effective)
        require_status(
            step,
            ("in_progress",),
            f"step {step['sequence']} is {step['status']}, not in progress",
            code=kind.code("step_not_in_progress"),
        )
        extra_sql, extra_params, audit_extra = (
            hook(conn, plan, step, actor) if hook is not None else ("", (), {})
        )
        planned_end = date.fromisoformat(str(step["planned_end"]))
        clean_delay = optional_text(delay_reason, field="delay reason")
        if effective > planned_end and clean_delay is None:
            raise ValidationError(
                f"step {step['sequence']} planned to end {planned_end.isoformat()};"
                " completing late requires a delay_reason",
                code=kind.code("delay_reason_required"),
            )
        conn.execute(
            f"UPDATE {kind.step_table} SET status = 'completed', actual_end = ?,"  # noqa: S608
            f" {extra_sql} delay_reason = ? WHERE id = ?",
            (effective.isoformat(), *extra_params, clean_delay, step_id),
        )
        db.audit(
            conn,
            actor,
            f"{kind.name}.step_complete",
            kind.entity,
            int(step["plan_id"]),
            {
                "step_id": step_id,
                "sequence": step["sequence"],
                **audit_extra,
                "late": effective > planned_end,
            },
        )
        return kind.step_row(conn, step_id)


def skip_step(
    kind: PlanKind,
    db: Database,
    *,
    actor: str,
    step_id: int,
    reason: str,
    as_of: date | None = None,
    guard: Callable[[Row], None] | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="skip reason")
    effective = as_of or date.today()
    with db.transaction() as conn:
        step = kind.step_row(conn, step_id)
        _active_plan(kind, conn, int(step["plan_id"]), as_of=effective)
        require_status(
            step,
            ("pending", "in_progress"),
            f"step {step['sequence']} is {step['status']} and cannot be skipped",
            code=kind.code("step_not_skippable"),
        )
        if guard is not None:
            guard(step)
        conn.execute(
            f"UPDATE {kind.step_table} SET status = 'skipped', skip_reason = ?,"  # noqa: S608
            " actual_end = ? WHERE id = ?",
            (clean_reason, effective.isoformat(), step_id),
        )
        db.audit(
            conn,
            actor,
            f"{kind.name}.step_skip",
            kind.entity,
            int(step["plan_id"]),
            {"step_id": step_id, "reason": clean_reason},
        )
        return kind.step_row(conn, step_id)


def complete_plan(
    kind: PlanKind,
    db: Database,
    *,
    actor: str,
    plan_id: int,
    as_of: date | None = None,
    extra_check: Callable[[Row], None] | None = None,
    audit_extra: Callable[[Row], Row] | None = None,
) -> Row:
    actor = require_actor(actor)
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = _active_plan(kind, conn, plan_id, as_of=effective)
        require_all_resolved(plan, code=kind.code("plan_unresolved"))
        if extra_check is not None:
            extra_check(plan)
        conn.execute(
            f"UPDATE {kind.plan_table} SET status = 'completed', actual_end = ?,"  # noqa: S608
            " completed_by = ?, completed_at = ? WHERE id = ?",
            (effective.isoformat(), actor, db.now_iso(), plan_id),
        )
        db.audit(
            conn,
            actor,
            f"{kind.name}.plan_complete",
            kind.entity,
            plan_id,
            audit_extra(plan) if audit_extra is not None else {"progress_bp": plan["progress_bp"]},
        )
        return kind.plan_row(conn, plan_id, as_of=effective)


def cancel_plan_for(
    kind: PlanKind,
    db: Database,
    *,
    actor: str,
    plan_id: int,
    reason: str,
    as_of: date | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_reason = require_text(reason, field="cancel reason")
    effective = as_of or date.today()
    with db.transaction() as conn:
        plan = kind.plan_row(conn, plan_id, as_of=effective)
        require_status(
            plan,
            ("draft", "active"),
            f"plan {plan['reference']} is {plan['status']} and cannot be cancelled",
            code=kind.code("plan_not_cancellable"),
        )
        conn.execute(
            f"UPDATE {kind.plan_table} SET status = 'cancelled', cancelled_by = ?,"  # noqa: S608
            " cancelled_at = ?, cancel_reason = ? WHERE id = ?",
            (actor, db.now_iso(), clean_reason, plan_id),
        )
        db.audit(
            conn,
            actor,
            f"{kind.name}.plan_cancel",
            kind.entity,
            plan_id,
            {"reason": clean_reason},
        )
        return kind.plan_row(conn, plan_id, as_of=effective)


def validate_step_fields(
    prefix: str,
    *,
    title: str,
    kind: str,
    kinds: tuple[str, ...],
    planned_start: date,
    planned_end: date,
    weight_bp: int,
    sequence: int | None,
) -> tuple[str, str]:
    """Shared step-field validation; returns (clean title, clean kind)."""
    clean_title = require_text(title, field="step title")
    clean_kind = require_choice(kind, kinds, field="step kind")
    require_date_range(
        planned_start, planned_end, start_field="planned start", end_field="planned end"
    )
    if not 1 <= weight_bp <= 10_000:
        raise ValidationError(
            f"weight_bp must be 1-10000: {weight_bp}", code=f"{prefix}_weight_invalid"
        )
    if sequence is not None and sequence <= 0:
        raise ValidationError(
            f"sequence must be positive: {sequence}", code=f"{prefix}_sequence_invalid"
        )
    return clean_title, clean_kind


def choose_sequence(plan: Row, sequence: int | None, *, code: str) -> int:
    """Next free sequence, or the requested one if it is clear."""
    if sequence is None:
        return max((int(step["sequence"]) for step in plan["steps"]), default=0) + 1
    if any(int(step["sequence"]) == sequence for step in plan["steps"]):
        raise ConflictError(
            f"plan {plan['reference']} already has a step at sequence {sequence}",
            code=code,
        )
    return sequence


def list_plans_for(
    kind: PlanKind,
    db: Database,
    *,
    statuses: tuple[str, ...],
    status: str | None = None,
    hire_id: int | None = None,
    as_of: date | None = None,
) -> list[Row]:
    """Plans of one kind, decorated, oldest planned start first."""
    effective = as_of or date.today()
    plans = filtered_rows(
        db,
        f"SELECT id FROM {kind.plan_table}",  # noqa: S608
        filters={
            "status = ?": choice_or_none(status, statuses, field="plan status"),
            "hire_id = ?": hire_id,
        },
        suffix=" ORDER BY planned_start, id",
    )
    with db.read() as conn:
        return [kind.plan_row(conn, int(plan["id"]), as_of=effective) for plan in plans]


def bind_cancel(kind: PlanKind) -> Callable[..., Row]:
    """The kind's cancel_plan with the public signature intact."""

    def cancel_plan(
        db: Database, *, actor: str, plan_id: int, reason: str, as_of: date | None = None
    ) -> Row:
        return cancel_plan_for(kind, db, actor=actor, plan_id=plan_id, reason=reason, as_of=as_of)

    return cancel_plan


def bind_list(kind: PlanKind, statuses: tuple[str, ...]) -> Callable[..., list[Row]]:
    """The kind's list_plans with the public signature intact."""

    def list_plans(
        db: Database,
        *,
        status: str | None = None,
        hire_id: int | None = None,
        as_of: date | None = None,
    ) -> list[Row]:
        return list_plans_for(
            kind, db, statuses=statuses, status=status, hire_id=hire_id, as_of=as_of
        )

    return list_plans


def bind_get(kind: PlanKind) -> Callable[..., Row]:
    """The kind's get_plan with the public signature intact."""

    def get_plan(db: Database, plan_id: int, *, as_of: date | None = None) -> Row:
        with db.read() as conn:
            return kind.plan_row(conn, plan_id, as_of=as_of or date.today())

    return get_plan
