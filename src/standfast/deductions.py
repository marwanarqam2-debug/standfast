"""Configured payroll deduction rules.

A rule is yard-configured data: a percentage of gross in basis
points (rounded half-up, exact) or a flat cent amount, optionally
capped per pay line. Standfast ships no tax tables and claims no
jurisdiction's rules -- the yard configures what it deducts and
the payslip labels it as configured. Rules snapshot onto pay-run
lines at creation, so editing a rule never reprices a run.
"""

from __future__ import annotations

import re
import sqlite3
from fractions import Fraction

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.money import round_half_up
from standfast.store import Database, Row, fetch_all, require_row
from standfast.validate import require_actor, require_choice, require_text

DEDUCTION_KINDS = ("bp", "flat")
DEDUCTION_STATUSES = ("active", "archived")

_CODE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,31}$")


def deduction_amount(rule: Row, gross_cents: int) -> int:
    """Exact deduction for one line: bp half-up or flat, then cap."""
    if rule["kind"] == "bp":
        amount = round_half_up(Fraction(gross_cents * int(rule["rate_bp"]), 10_000))
    else:
        amount = int(rule["flat_cents"])
    if rule["cap_cents"] is not None:
        amount = min(amount, int(rule["cap_cents"]))
    return amount


def rule_row(conn: sqlite3.Connection, rule_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM deduction_rules WHERE id = ?",
        (rule_id,),
        f"deduction rule {rule_id} does not exist",
        code="deduction_rule_not_found",
    )


def add_deduction_rule(
    db: Database,
    *,
    actor: str,
    code: str,
    name: str,
    kind: str,
    rate_bp: int | None = None,
    flat_cents: int | None = None,
    cap_cents: int | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_code = code.strip().upper()
    if not _CODE.match(clean_code):
        raise ValidationError(
            f"deduction code must be 1-32 characters of A-Z, 0-9, dot, dash"
            f" or underscore: {code!r}",
            code="deduction_code_invalid",
        )
    clean_name = require_text(name, field="deduction name")
    clean_kind = require_choice(kind, DEDUCTION_KINDS, field="deduction kind")
    if clean_kind == "bp":
        if rate_bp is None or not 0 <= rate_bp <= 10_000:
            raise ValidationError(
                "a bp deduction needs rate_bp between 0 and 10000",
                code="deduction_rate_invalid",
            )
        if flat_cents is not None:
            raise ValidationError(
                "a bp deduction takes no flat_cents", code="deduction_flat_invalid"
            )
    else:
        if flat_cents is None or flat_cents < 0:
            raise ValidationError(
                "a flat deduction needs flat_cents >= 0",
                code="deduction_flat_invalid",
            )
        if rate_bp is not None:
            raise ValidationError(
                "a flat deduction takes no rate_bp", code="deduction_rate_invalid"
            )
    if cap_cents is not None and cap_cents < 0:
        raise ValidationError("cap_cents cannot be negative", code="deduction_cap_invalid")
    with db.transaction() as conn:
        clash = conn.execute(
            "SELECT id FROM deduction_rules WHERE code = ?", (clean_code,)
        ).fetchone()
        if clash is not None:
            raise ConflictError(
                f"deduction code {clean_code} already exists",
                code="deduction_code_taken",
            )
        cursor = conn.execute(
            "INSERT INTO deduction_rules (code, name, kind, rate_bp, flat_cents,"
            " cap_cents, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_code,
                clean_name,
                clean_kind,
                rate_bp,
                flat_cents,
                cap_cents,
                actor,
                db.now_iso(),
            ),
        )
        rule_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor=actor,
            action="payroll.deduction_rule_add",
            entity_type="deduction_rule",
            entity_id=rule_id,
            detail={"code": clean_code, "kind": clean_kind},
        )
        return rule_row(conn, rule_id)


def list_deduction_rules(db: Database, *, status: str | None = None) -> list[Row]:
    clauses: list[str] = []
    params: list[object] = []
    if status is not None:
        clauses.append("status = ?")
        params.append(require_choice(status, DEDUCTION_STATUSES, field="deduction status"))
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with db.read() as conn:
        return fetch_all(
            conn,
            f"SELECT * FROM deduction_rules{where} ORDER BY code, id",  # noqa: S608
            tuple(params),
        )


def archive_deduction_rule(db: Database, *, actor: str, rule_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = rule_row(conn, rule_id)
        if row["status"] == "archived":
            raise StateError(
                f"deduction rule {row['code']} is already archived",
                code="deduction_rule_archived",
            )
        conn.execute(
            "UPDATE deduction_rules SET status = 'archived', archived_by = ?,"
            " archived_at = ? WHERE id = ?",
            (actor, db.now_iso(), rule_id),
        )
        db.audit(
            conn,
            actor=actor,
            action="payroll.deduction_rule_archive",
            entity_type="deduction_rule",
            entity_id=rule_id,
            detail={"code": row["code"]},
        )
        return rule_row(conn, rule_id)
