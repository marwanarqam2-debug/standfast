"""Persisted load checks: inputs and derived figures snapshotted.

Recording a check runs the pure calculator and stores both sides,
so the report document never recomputes a different answer from
changed assumptions. The estimating-aid disclaimer is returned
with every record, not buried in documentation.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal

from standfast.design import DISCLAIMER
from standfast.designs import get_design
from standfast.errors import ValidationError
from standfast.load_calc import ASSUMPTIONS, run_load_check
from standfast.references import assign_reference
from standfast.store import Database, Row, filtered_rows, require_row
from standfast.validate import optional_text, require_actor, require_text

_SELECT = (
    "SELECT l.*, d.reference AS design_reference, d.name AS design_name"
    " FROM load_checks l LEFT JOIN designs d ON d.id = l.design_id"
)
_BOOL_FIELDS = ("bearing_pass", "tie_pass", "overall_pass")


def _present(row: Row) -> Row:
    for field in _BOOL_FIELDS:
        row[field] = bool(row[field])
    row["assumptions"] = ASSUMPTIONS
    row["disclaimer"] = DISCLAIMER
    return row


def load_check_row(conn: sqlite3.Connection, load_check_id: int) -> Row:
    return _present(
        require_row(
            conn,
            _SELECT + " WHERE l.id = ?",
            (load_check_id,),
            f"load check {load_check_id} does not exist",
            code="load_check_not_found",
        )
    )


def record_load_check(
    db: Database,
    *,
    actor: str,
    title: str,
    checked_on: date,
    total_load_kg: str | None = None,
    leg_count: int,
    ground_bearing_kpa: str,
    tie_duty_class: str,
    tie_count: int,
    facade_area_m2: str,
    wind_speed_ms: str,
    solidity_bp: int,
    design_id: int | None = None,
    proposed_spreader_side_mm: int | None = None,
    notes: str | None = None,
) -> Row:
    """Run and record one load check, snapshotting every figure."""
    actor = require_actor(actor)
    clean_title = require_text(title, field="load check title")
    if total_load_kg is None:
        if design_id is None:
            raise ValidationError(
                "total load is required when no design supplies it",
                code="load_check_input_invalid",
            )
        design = get_design(db, design_id)
        result_json = design["result"]
        total_load_kg = format(
            (
                Decimal(str(result_json["total_weight_kg"]))
                + Decimal(str(result_json["imposed_load_kg"]))
            ).normalize(),
            "f",
        )
    result = run_load_check(
        total_load_kg=total_load_kg,
        leg_count=leg_count,
        ground_bearing_kpa=ground_bearing_kpa,
        proposed_spreader_side_mm=proposed_spreader_side_mm,
        tie_duty_class=tie_duty_class,
        tie_count=tie_count,
        facade_area_m2=facade_area_m2,
        wind_speed_ms=wind_speed_ms,
        solidity_bp=solidity_bp,
    )
    with db.transaction() as conn:
        if design_id is not None:
            require_row(
                conn,
                "SELECT id FROM designs WHERE id = ?",
                (design_id,),
                f"design {design_id} does not exist",
                code="design_not_found",
            )
        cursor = conn.execute(
            "INSERT INTO load_checks (reference, title, design_id, total_load_kg,"
            " leg_count, ground_bearing_kpa, proposed_spreader_side_mm,"
            " tie_duty_class, tie_count, facade_area_m2, wind_speed_ms,"
            " solidity_bp, leg_load_kg, leg_load_kn, required_spreader_area_m2,"
            " required_spreader_side_mm, bearing_pressure_kpa, utilisation_bp,"
            " bearing_pass, wind_pressure_pa, wind_force_kn, tie_allowable_kn,"
            " required_ties, tie_pass, overall_pass, checked_by, checked_on,"
            " notes, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
            " ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_title,
                design_id,
                format(Decimal(total_load_kg).normalize(), "f"),
                leg_count,
                format(Decimal(ground_bearing_kpa).normalize(), "f"),
                proposed_spreader_side_mm,
                tie_duty_class,
                tie_count,
                format(Decimal(facade_area_m2).normalize(), "f"),
                format(Decimal(wind_speed_ms).normalize(), "f"),
                solidity_bp,
                result["leg_load_kg"],
                result["leg_load_kn"],
                result["required_spreader_area_m2"],
                result["required_spreader_side_mm"],
                result["bearing_pressure_kpa"],
                result["utilisation_bp"],
                int(bool(result["bearing_pass"])),
                result["wind_pressure_pa"],
                result["wind_force_kn"],
                result["tie_allowable_kn"],
                result["required_ties"],
                int(bool(result["tie_pass"])),
                int(bool(result["overall_pass"])),
                actor,
                checked_on.isoformat(),
                optional_text(notes, field="load check notes"),
                db.now_iso(),
            ),
        )
        load_check_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "load_checks", load_check_id, "LDC")
        db.audit(
            conn,
            actor,
            "load_check.record",
            "load_check",
            load_check_id,
            {
                "reference": reference,
                "overall_pass": bool(result["overall_pass"]),
                "utilisation_bp": result["utilisation_bp"],
                "required_ties": result["required_ties"],
            },
        )
        return load_check_row(conn, load_check_id)


def list_load_checks(
    db: Database, *, design_id: int | None = None, overall_pass: bool | None = None
) -> list[Row]:
    rows = filtered_rows(
        db,
        _SELECT,
        filters={
            "l.design_id = ?": design_id,
            "l.overall_pass = ?": (int(overall_pass) if overall_pass is not None else None),
        },
        suffix=" ORDER BY l.checked_on, l.id",
    )
    return [_present(row) for row in rows]


def get_load_check(db: Database, load_check_id: int) -> Row:
    with db.read() as conn:
        return load_check_row(conn, load_check_id)


def load_check_summary(db: Database, *, as_of: date) -> Row:
    """Pass/fail position over the last 90 days, exact counts.

    Pass rate is basis points half-up, ``None`` when no checks
    were recorded in the window -- never a fake zero or hundred.
    """
    from datetime import timedelta
    from fractions import Fraction

    from standfast.money import round_half_up

    since = (as_of - timedelta(days=89)).isoformat()
    with db.read() as conn:
        row = require_row(
            conn,
            "SELECT COUNT(*) AS checks,"
            " COALESCE(SUM(overall_pass), 0) AS passing,"
            " COALESCE(SUM(bearing_pass), 0) AS bearing_passing,"
            " COALESCE(SUM(tie_pass), 0) AS tie_passing"
            " FROM load_checks WHERE checked_on BETWEEN ? AND ?",
            (since, as_of.isoformat()),
            "load check summary vanished",
            code="load_check_not_found",
        )
    checks = int(row["checks"])
    passing = int(row["passing"])
    return {
        "as_of": as_of.isoformat(),
        "window_days": 90,
        "checks": checks,
        "passing": passing,
        "failing": checks - passing,
        "bearing_passing": int(row["bearing_passing"]),
        "tie_passing": int(row["tie_passing"]),
        "pass_rate_bp": (round_half_up(Fraction(passing * 10000, checks)) if checks else None),
        "disclaimer": DISCLAIMER,
    }
