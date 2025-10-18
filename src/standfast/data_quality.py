"""Data-quality rules and stored runs.

Rules are opt-in data: nothing is checked until a yard creates
rules or installs the standard catalogue, mirroring how
certification requirements work. A run evaluates every enabled
rule in one transaction and stores the violations it found, so
the trend across runs is evidence rather than a recomputation
that quietly changes when data is fixed. A run with violations
is a successful run -- the violations are the answer, and the
CLI exit code reflects the worst severity found.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date

from standfast.data_quality_checks import CHECKS, run_check
from standfast.errors import ConflictError, NotFoundError, ValidationError
from standfast.references import assign_reference
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_text,
)

SEVERITIES = ("info", "warning", "error", "critical")
_CODE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

# The standard catalogue: (code, name, check_kind, severity, threshold)
STANDARD_RULES: tuple[tuple[str, str, str, str, int | None], ...] = (
    ("customer-email", "Customers have an email", "customer_missing_email", "warning", None),
    ("site-address", "Sites have an address", "site_missing_address", "warning", None),
    (
        "component-replacement-cost",
        "Components have a replacement cost",
        "component_zero_replacement_cost",
        "error",
        None,
    ),
    (
        "component-weight",
        "Components have a recorded weight",
        "component_missing_weight",
        "warning",
        None,
    ),
    (
        "crew-rate",
        "Crew members have an hourly rate",
        "crew_member_missing_rate",
        "error",
        None,
    ),
    ("supplier-email", "Suppliers have an email", "supplier_missing_email", "info", None),
    (
        "vehicle-payload",
        "Vehicles have a recorded payload",
        "vehicle_missing_payload",
        "warning",
        None,
    ),
    ("stale-draft-hire", "Draft hires are not stale", "stale_draft_hire", "info", 30),
    ("hire-site", "Live hires name a site", "hire_without_site", "error", None),
)


def rule_row(conn: sqlite3.Connection, rule_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM data_quality_rules WHERE id = ?", (rule_id,))
    if row is None:
        raise NotFoundError(
            f"data quality rule {rule_id} does not exist", code="data_quality_rule_not_found"
        )
    row["check_description"] = CHECKS[str(row["check_kind"])].description
    row["entity_kind"] = CHECKS[str(row["check_kind"])].entity_kind
    return row


def create_rule(
    db: Database,
    *,
    actor: str,
    code: str,
    name: str,
    check_kind: str,
    severity: str = "warning",
    threshold_days: int | None = None,
    description: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_code = code.strip().lower()
    if not _CODE_PATTERN.match(clean_code):
        raise ValidationError(
            f"rule code must be lowercase letters, digits, - or _: {code!r}",
            code="data_quality_code_invalid",
        )
    clean_name = require_text(name, field="rule name")
    clean_kind = require_choice(check_kind, tuple(CHECKS), field="check kind")
    clean_severity = require_choice(severity, SEVERITIES, field="severity")
    spec = CHECKS[clean_kind]
    if spec.needs_threshold and threshold_days is None:
        raise ValidationError(
            f"check {clean_kind} needs threshold_days", code="data_quality_threshold_required"
        )
    if not spec.needs_threshold and threshold_days is not None:
        raise ValidationError(
            f"check {clean_kind} takes no threshold_days",
            code="data_quality_threshold_not_applicable",
        )
    if threshold_days is not None and threshold_days < 0:
        raise ValidationError(
            f"threshold_days must not be negative: {threshold_days}",
            code="data_quality_threshold_invalid",
        )
    with db.transaction() as conn:
        if (
            fetch_one(conn, "SELECT id FROM data_quality_rules WHERE code = ?", (clean_code,))
            is not None
        ):
            raise ConflictError(
                f"data quality rule code {clean_code!r} already exists",
                code="data_quality_code_exists",
            )
        cursor = conn.execute(
            "INSERT INTO data_quality_rules (reference, code, name, check_kind, severity,"
            " threshold_days, description, created_by, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_code,
                clean_name,
                clean_kind,
                clean_severity,
                threshold_days,
                optional_text(description, field="description"),
                actor,
                db.now_iso(),
            ),
        )
        rule_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "data_quality_rules", rule_id, "DQR")
        db.audit(
            conn,
            actor,
            "data_quality.rule_create",
            "data_quality_rule",
            rule_id,
            {"reference": reference, "code": clean_code, "check_kind": clean_kind},
        )
        return rule_row(conn, rule_id)


def install_standard_rules(db: Database, *, actor: str) -> Row:
    """Install the standard catalogue; existing codes are kept as-is."""
    actor = require_actor(actor)
    created: list[str] = []
    existing: list[str] = []
    with db.read() as conn:
        codes = {str(r["code"]) for r in fetch_all(conn, "SELECT code FROM data_quality_rules")}
    for code, name, kind, severity, threshold in STANDARD_RULES:
        if code in codes:
            existing.append(code)
            continue
        create_rule(
            db,
            actor=actor,
            code=code,
            name=name,
            check_kind=kind,
            severity=severity,
            threshold_days=threshold,
        )
        created.append(code)
    return {"created": created, "already_present": existing}


def list_rules(
    db: Database, *, enabled: bool | None = None, check_kind: str | None = None
) -> list[Row]:
    clean_kind = choice_or_none(check_kind, tuple(CHECKS), field="check kind")
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT * FROM data_quality_rules"
            " WHERE (? IS NULL OR enabled = ?) AND (? IS NULL OR check_kind = ?)"
            " ORDER BY code",
            (
                None if enabled is None else int(enabled),
                None if enabled is None else int(enabled),
                clean_kind,
                clean_kind,
            ),
        )
    for row in rows:
        row["check_description"] = CHECKS[str(row["check_kind"])].description
        row["entity_kind"] = CHECKS[str(row["check_kind"])].entity_kind
    return rows


def set_rule_enabled(db: Database, *, actor: str, rule_id: int, enabled: bool) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        rule = rule_row(conn, rule_id)
        conn.execute(
            "UPDATE data_quality_rules SET enabled = ? WHERE id = ?",
            (int(enabled), rule_id),
        )
        db.audit(
            conn,
            actor,
            "data_quality.rule_enabled",
            "data_quality_rule",
            rule_id,
            {"code": rule["code"], "enabled": enabled},
        )
        return rule_row(conn, rule_id)


def run_rules(db: Database, *, actor: str, run_on: date) -> Row:
    """Evaluate every enabled rule and store the violations found."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        rules = fetch_all(conn, "SELECT * FROM data_quality_rules WHERE enabled = 1 ORDER BY code")
        findings: list[tuple[Row, Row]] = []
        for rule in rules:
            threshold = rule["threshold_days"]
            for hit in run_check(
                conn,
                str(rule["check_kind"]),
                run_on=run_on,
                threshold_days=None if threshold is None else int(threshold),
            ):
                findings.append((rule, hit))
        counts = {severity: 0 for severity in SEVERITIES}
        for rule, _hit in findings:
            counts[str(rule["severity"])] += 1
        cursor = conn.execute(
            "INSERT INTO data_quality_runs (reference, run_on, actor, rules_evaluated,"
            " violation_count, critical_count, error_count, warning_count, info_count,"
            " created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_on.isoformat(),
                actor,
                len(rules),
                len(findings),
                counts["critical"],
                counts["error"],
                counts["warning"],
                counts["info"],
                db.now_iso(),
            ),
        )
        run_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "data_quality_runs", run_id, "DQRUN")
        for rule, hit in findings:
            spec = CHECKS[str(rule["check_kind"])]
            conn.execute(
                "INSERT INTO data_quality_violations (run_id, rule_id, entity_kind,"
                " entity_id, entity_reference, severity, detail, observed_value, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    int(rule["id"]),
                    spec.entity_kind,
                    int(hit["entity_id"]),
                    str(hit["entity_reference"]),
                    str(rule["severity"]),
                    f"{rule['name']}: {spec.description}",
                    hit["observed_value"],
                    db.now_iso(),
                ),
            )
        db.audit(
            conn,
            actor,
            "data_quality.run",
            "data_quality_run",
            run_id,
            {
                "reference": reference,
                "run_on": run_on.isoformat(),
                "rules_evaluated": len(rules),
                "violation_count": len(findings),
            },
        )
        return run_row(conn, run_id)


def run_row(conn: sqlite3.Connection, run_id: int) -> Row:
    row = fetch_one(conn, "SELECT * FROM data_quality_runs WHERE id = ?", (run_id,))
    if row is None:
        raise NotFoundError(
            f"data quality run {run_id} does not exist", code="data_quality_run_not_found"
        )
    row["violations"] = fetch_all(
        conn,
        "SELECT v.*, r.code AS rule_code, r.name AS rule_name"
        " FROM data_quality_violations v JOIN data_quality_rules r ON r.id = v.rule_id"
        " WHERE v.run_id = ?"
        " ORDER BY CASE v.severity WHEN 'critical' THEN 0 WHEN 'error' THEN 1"
        " WHEN 'warning' THEN 2 ELSE 3 END, v.entity_kind, v.entity_id",
        (run_id,),
    )
    return row


def get_run(db: Database, run_id: int) -> Row:
    with db.read() as conn:
        return run_row(conn, run_id)


def list_runs(db: Database, *, limit: int = 20) -> list[Row]:
    if limit < 1:
        raise ValidationError(f"limit must be positive: {limit}", code="limit_invalid")
    with db.read() as conn:
        return fetch_all(
            conn,
            "SELECT * FROM data_quality_runs ORDER BY run_on DESC, id DESC LIMIT ?",
            (limit,),
        )
