"""Independent design checks: a second pair of eyes, segregated.

A saved design is computed by its designer; building from it deserves
a check by somebody else. Opening a check snapshots the designer from
the design row and refuses a checker who is that designer -- in the
service and in the schema, so no path around it exists. Findings
carry a closed severity and category vocabulary; a critical finding
can be resolved but never merely accepted, and sign-off is refused
while any critical or major finding stands open. The verdict is
derived from the findings at decision time: fail when a critical
finding is open or the checker says so, pass with comments when
minor findings remain, plain pass otherwise -- the checker states a
summary, the arithmetic states the verdict.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from standfast.designs import design_row
from standfast.errors import ConflictError, StateError, ValidationError
from standfast.references import assign_reference
from standfast.store import (
    Database,
    Row,
    fetch_all,
    filtered_rows,
    require_row,
    status_counts,
    transition_row,
)
from standfast.validate import (
    choice_or_none,
    optional_text,
    require_actor,
    require_choice,
    require_status,
    require_text,
)

DESIGN_CHECK_STATUSES = ("open", "signed_off", "rejected", "cancelled")
FINDING_SEVERITIES = ("info", "minor", "major", "critical")
FINDING_CATEGORIES = (
    "geometry",
    "loads",
    "ties",
    "access",
    "materials",
    "documentation",
)
FINDING_STATUSES = ("open", "resolved", "accepted")
VERDICTS = ("pass", "pass_with_comments", "fail")

_SELECT = (
    "SELECT dc.*, d.reference AS design_reference, d.name AS design_name,"
    " d.kind AS design_kind, d.status AS design_status,"
    " d.revision AS design_revision FROM design_checks dc"
    " JOIN designs d ON d.id = dc.design_id"
)


def design_check_row(conn: sqlite3.Connection, check_id: int) -> Row:
    return require_row(
        conn,
        _SELECT + " WHERE dc.id = ?",
        (check_id,),
        f"design check {check_id} does not exist",
        code="design_check_not_found",
    )


def _findings(conn: sqlite3.Connection, check_id: int) -> list[Row]:
    return fetch_all(
        conn,
        "SELECT * FROM design_check_findings WHERE design_check_id = ?"
        " ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'major' THEN 1"
        " WHEN 'minor' THEN 2 ELSE 3 END, id",
        (check_id,),
    )


def _decorate(conn: sqlite3.Connection, row: Row) -> Row:
    findings = _findings(conn, int(row["id"]))
    row["findings"] = findings
    row["open_findings"] = sum(1 for f in findings if f["status"] == "open")
    row["open_critical"] = sum(
        1 for f in findings if f["status"] == "open" and f["severity"] == "critical"
    )
    row["open_major"] = sum(
        1 for f in findings if f["status"] == "open" and f["severity"] == "major"
    )
    return row


def open_design_check(
    db: Database,
    *,
    actor: str,
    design_id: int,
    checker: str,
    requested_on: date | None = None,
    notes: str | None = None,
) -> Row:
    """Open an independent check; checker must not be the designer."""
    actor = require_actor(actor)
    clean_checker = require_text(checker, field="checker")
    with db.transaction() as conn:
        design = design_row(conn, design_id)
        if design["status"] == "superseded":
            raise StateError(
                f"design {design['reference']} is superseded; check the current revision",
                code="design_check_superseded",
            )
        designer = str(design["created_by"])
        if clean_checker.casefold() == designer.casefold():
            raise ValidationError(
                f"checker {clean_checker!r} designed {design['reference']}; "
                "an independent check needs a different person",
                code="design_check_not_independent",
            )
        existing = fetch_all(
            conn,
            "SELECT id FROM design_checks WHERE design_id = ? AND status = 'open'",
            (design_id,),
        )
        if existing:
            raise ConflictError(
                f"design {design['reference']} already has open check {existing[0]['id']}",
                code="design_check_open_exists",
            )
        cursor = conn.execute(
            "INSERT INTO design_checks (reference, design_id, designer, checker,"
            " requested_by, requested_on, notes, created_at)"
            " VALUES ('pending', ?, ?, ?, ?, ?, ?, ?)",
            (
                design_id,
                designer,
                clean_checker,
                actor,
                (requested_on or date.today()).isoformat(),
                optional_text(notes, field="notes"),
                db.now_iso(),
            ),
        )
        check_id = int(cursor.lastrowid or 0)
        reference = assign_reference(conn, "design_checks", check_id, "DCHK")
        db.audit(
            conn,
            actor,
            "design_check.open",
            "design_check",
            check_id,
            {"reference": reference, "design": design["reference"], "checker": clean_checker},
        )
        return _decorate(conn, design_check_row(conn, check_id))


def get_design_check(db: Database, check_id: int) -> Row:
    with db.read() as conn:
        return _decorate(conn, design_check_row(conn, check_id))


def list_design_checks(
    db: Database,
    *,
    status: str | None = None,
    design_id: int | None = None,
    checker: str | None = None,
) -> list[Row]:
    rows = filtered_rows(
        db,
        _SELECT,
        filters={
            "dc.status = ?": choice_or_none(
                status, DESIGN_CHECK_STATUSES, field="design check status"
            ),
            "dc.design_id = ?": design_id,
            "dc.checker = ?": optional_text(checker, field="checker"),
        },
        suffix=" ORDER BY dc.id DESC",
    )
    with db.read() as conn:
        return [_decorate(conn, row) for row in rows]


def add_design_finding(
    db: Database,
    *,
    actor: str,
    check_id: int,
    severity: str,
    category: str,
    description: str,
) -> Row:
    """Only the named checker raises findings on their check."""
    actor = require_actor(actor)
    clean_severity = require_choice(severity, FINDING_SEVERITIES, field="finding severity")
    clean_category = require_choice(category, FINDING_CATEGORIES, field="finding category")
    with db.transaction() as conn:
        check = design_check_row(conn, check_id)
        require_status(
            check,
            ("open",),
            label="design check",
            tail="; findings attach to an open check",
            code="design_check_closed",
        )
        if actor.casefold() != str(check["checker"]).casefold():
            raise ValidationError(
                f"only checker {check['checker']!r} raises findings on this check",
                code="design_check_finding_actor",
            )
        cursor = conn.execute(
            "INSERT INTO design_check_findings (design_check_id, severity,"
            " category, description, raised_by, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                check_id,
                clean_severity,
                clean_category,
                require_text(description, field="description", max_length=2000),
                actor,
                db.now_iso(),
            ),
        )
        finding_id = int(cursor.lastrowid or 0)
        db.audit(
            conn,
            actor,
            "design_check.finding",
            "design_check",
            check_id,
            {"finding_id": finding_id, "severity": clean_severity, "category": clean_category},
        )
        return _finding_row(conn, finding_id)


def _finding_row(conn: sqlite3.Connection, finding_id: int) -> Row:
    return require_row(
        conn,
        "SELECT * FROM design_check_findings WHERE id = ?",
        (finding_id,),
        f"design finding {finding_id} does not exist",
        code="design_finding_not_found",
    )


def resolve_design_finding(
    db: Database,
    *,
    actor: str,
    finding_id: int,
    resolution: str,
    accept: bool = False,
    resolved_on: date | None = None,
) -> Row:
    """Resolve, or accept a non-critical finding with stated grounds."""
    actor = require_actor(actor)

    def guard(conn: sqlite3.Connection, row: Row) -> None:
        check = design_check_row(conn, int(row["design_check_id"]))
        require_status(
            check,
            ("open",),
            label="design check",
            tail="; findings settle while the check is open",
            code="design_check_closed",
        )
        if accept and row["severity"] == "critical":
            raise ValidationError(
                "a critical finding cannot be accepted; resolve it or fail the check",
                code="design_finding_critical_accept",
            )
        if actor.casefold() == str(row["raised_by"]).casefold() and not accept:
            raise ValidationError(
                "the checker cannot resolve their own finding; "
                "the designer answers it, the checker accepts or not",
                code="design_finding_resolve_segregated",
            )

    return transition_row(
        db,
        actor,
        "design_check_findings",
        finding_id,
        _finding_row,
        ("open",),
        {
            "status": "accepted" if accept else "resolved",
            "resolved_by": actor,
            "resolved_on": (resolved_on or date.today()).isoformat(),
            "resolution": require_text(resolution, field="resolution", max_length=2000),
        },
        action="design_check.finding_accept" if accept else "design_check.finding_resolve",
        entity_type="design_check_finding",
        code="design_finding_transition_invalid",
        label="design finding",
        tail=" and cannot be settled",
        guard=guard,
    )


def decide_design_check(
    db: Database,
    *,
    actor: str,
    check_id: int,
    summary: str,
    fail: bool = False,
    decided_on: date | None = None,
) -> Row:
    """Sign off or reject; verdict derived from open findings."""
    actor = require_actor(actor)
    clean_summary = require_text(summary, field="summary", max_length=2000)
    with db.transaction() as conn:
        check = design_check_row(conn, check_id)
        require_status(
            check,
            ("open",),
            label="design check",
            tail=" and cannot be decided",
            code="design_check_transition_invalid",
        )
        if actor.casefold() != str(check["checker"]).casefold():
            raise ValidationError(
                f"only checker {check['checker']!r} decides this check",
                code="design_check_decide_actor",
            )
        findings = _findings(conn, check_id)
        open_critical = [
            f for f in findings if f["status"] == "open" and f["severity"] == "critical"
        ]
        open_major = [f for f in findings if f["status"] == "open" and f["severity"] == "major"]
        open_minor = [
            f for f in findings if f["status"] == "open" and f["severity"] in ("minor", "info")
        ]
        if fail or open_critical:
            verdict, status = "fail", "rejected"
        elif open_major:
            raise StateError(
                f"{len(open_major)} major finding(s) still open; "
                "resolve or accept them before sign-off",
                code="design_check_major_open",
            )
        elif open_minor:
            verdict, status = "pass_with_comments", "signed_off"
        else:
            verdict, status = "pass", "signed_off"
        conn.execute(
            "UPDATE design_checks SET status = ?, verdict = ?, summary = ?,"
            " decided_on = ? WHERE id = ?",
            (
                status,
                verdict,
                clean_summary,
                (decided_on or date.today()).isoformat(),
                check_id,
            ),
        )
        db.audit(
            conn,
            actor,
            "design_check.decide",
            "design_check",
            check_id,
            {"verdict": verdict, "status": status, "open_critical": len(open_critical)},
        )
        return _decorate(conn, design_check_row(conn, check_id))


def cancel_design_check(db: Database, *, actor: str, check_id: int, reason: str) -> Row:
    transition_row(
        db,
        actor,
        "design_checks",
        check_id,
        design_check_row,
        ("open",),
        {"status": "cancelled", "cancel_reason": require_text(reason, field="reason")},
        action="design_check.cancel",
        entity_type="design_check",
        code="design_check_transition_invalid",
        label="design check",
        tail=" and cannot be cancelled",
    )
    return get_design_check(db, check_id)


def design_check_summary(db: Database, *, as_of: date | None = None) -> Row:
    when = as_of or date.today()
    with db.read() as conn:
        counts = status_counts(conn, "design_checks", DESIGN_CHECK_STATUSES)
        open_critical = fetch_all(
            conn,
            "SELECT COUNT(*) AS n FROM design_check_findings f"
            " JOIN design_checks dc ON dc.id = f.design_check_id"
            " WHERE dc.status = 'open' AND f.status = 'open'"
            " AND f.severity = 'critical'",
        )[0]["n"]
        stale_open = fetch_all(
            conn,
            "SELECT COUNT(*) AS n FROM design_checks"
            " WHERE status = 'open' AND requested_on <= date(?, '-14 days')",
            (when.isoformat(),),
        )[0]["n"]
        unchecked_final = fetch_all(
            conn,
            "SELECT COUNT(*) AS n FROM designs d WHERE d.status = 'final'"
            " AND NOT EXISTS (SELECT 1 FROM design_checks dc"
            "   WHERE dc.design_id = d.id AND dc.status = 'signed_off')",
        )[0]["n"]
    return {
        "as_of": when.isoformat(),
        "checks": counts,
        "open_critical_findings": int(open_critical),
        "open_over_14_days": int(stale_open),
        "final_designs_without_signoff": int(unchecked_final),
    }
