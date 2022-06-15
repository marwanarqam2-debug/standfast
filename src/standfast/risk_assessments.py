"""Risk assessments and method statements (RAMS).

An assessment names its hazards as rows, each scored on a 5x5 matrix
-- likelihood 1 (rare) to 5 (almost certain) times severity 1
(negligible) to 5 (catastrophic) -- before controls and residually
after them. Bands: 1-4 ``low``, 5-9 ``medium``, 10-15 ``high``,
16-25 ``extreme``. Residual score may not exceed the initial score:
controls that make things worse are a data error, not a judgement
call. The assessment's residual risk score is its worst hazard's
residual, derived on every hazard change.

Lifecycle: ``draft -> approved -> superseded``. Hazards are editable
only in draft. Approval is segregated -- the approver must not be
the assessor -- and an assessment whose residual risk is still
``extreme`` cannot be approved at all; the work is re-planned, not
signed off. Approving a successor supersedes its predecessor in the
same transaction.

A job flagged ``rams_required`` cannot start without an approved
assessment referencing the job or its hire, assessed on or before
the job date and not past its review due date. Unflagged jobs --
including every pre-migration booking -- start as before.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date

from standfast.errors import NotFoundError, StateError, ValidationError
from standfast.permits import check_safety_context
from standfast.store import Database, Row, fetch_all, fetch_one
from standfast.validate import optional_text, require_actor, require_text

RAMS_STATUSES = ("draft", "approved", "superseded")
EXTREME_SCORE = 16

RAMS_SELECT = (
    "SELECT r.*, h.reference AS hire_reference, s.name AS site_name,"
    " j.reference AS job_reference FROM risk_assessments r"
    " LEFT JOIN hires h ON h.id = r.hire_id"
    " LEFT JOIN sites s ON s.id = r.site_id"
    " LEFT JOIN jobs j ON j.id = r.job_id"
)


@dataclass(frozen=True)
class Hazard:
    """One hazard row: what could happen, how bad, and the controls."""

    hazard: str
    likelihood: int
    severity: int
    controls: str
    residual_likelihood: int
    residual_severity: int
    who_at_risk: str | None = None


def risk_band(score: int) -> str:
    if score < 1 or score > 25:
        raise ValidationError(f"risk score must be 1-25: {score}", code="risk_score_invalid")
    if score <= 4:
        return "low"
    if score <= 9:
        return "medium"
    if score <= 15:
        return "high"
    return "extreme"


def _check_hazard(hazard: Hazard) -> tuple[str, str]:
    clean_hazard = require_text(hazard.hazard, field="hazard")
    clean_controls = require_text(hazard.controls, field="controls")
    for field, value in (
        ("likelihood", hazard.likelihood),
        ("severity", hazard.severity),
        ("residual likelihood", hazard.residual_likelihood),
        ("residual severity", hazard.residual_severity),
    ):
        if value < 1 or value > 5:
            raise ValidationError(f"{field} must be 1-5: {value}", code="risk_factor_invalid")
    if hazard.residual_likelihood * hazard.residual_severity > (
        hazard.likelihood * hazard.severity
    ):
        raise ValidationError(
            f"residual score {hazard.residual_likelihood * hazard.residual_severity} "
            f"exceeds initial score {hazard.likelihood * hazard.severity} "
            f"for hazard {clean_hazard!r}; controls must not make it worse",
            code="risk_residual_exceeds_initial",
        )
    return clean_hazard, clean_controls


def _insert_hazard(
    conn: sqlite3.Connection, db: Database, assessment_id: int, hazard: Hazard
) -> int:
    clean_hazard, clean_controls = _check_hazard(hazard)
    cursor = conn.execute(
        "INSERT INTO risk_assessment_hazards (risk_assessment_id, hazard, who_at_risk,"
        " likelihood, severity, initial_score, controls, residual_likelihood,"
        " residual_severity, residual_score, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            assessment_id,
            clean_hazard,
            optional_text(hazard.who_at_risk, field="who at risk", max_length=200),
            hazard.likelihood,
            hazard.severity,
            hazard.likelihood * hazard.severity,
            clean_controls,
            hazard.residual_likelihood,
            hazard.residual_severity,
            hazard.residual_likelihood * hazard.residual_severity,
            db.now_iso(),
        ),
    )
    return int(cursor.lastrowid or 0)


def _refresh_residual(conn: sqlite3.Connection, assessment_id: int) -> None:
    row = fetch_one(
        conn,
        "SELECT COALESCE(MAX(residual_score), 0) AS worst"
        " FROM risk_assessment_hazards WHERE risk_assessment_id = ?",
        (assessment_id,),
    )
    worst = int(row["worst"]) if row else 0
    conn.execute(
        "UPDATE risk_assessments SET residual_risk_score = ? WHERE id = ?",
        (worst, assessment_id),
    )


def assessment_row(conn: sqlite3.Connection, assessment_id: int) -> Row:
    row = fetch_one(conn, RAMS_SELECT + " WHERE r.id = ?", (assessment_id,))
    if row is None:
        raise NotFoundError(
            f"risk assessment {assessment_id} does not exist",
            code="risk_assessment_not_found",
        )
    hazards = fetch_all(
        conn,
        "SELECT * FROM risk_assessment_hazards WHERE risk_assessment_id = ? ORDER BY id",
        (assessment_id,),
    )
    for hazard in hazards:
        hazard["initial_band"] = risk_band(int(hazard["initial_score"]))
        hazard["residual_band"] = risk_band(int(hazard["residual_score"]))
    row["hazards"] = hazards
    row["hazard_count"] = len(hazards)
    score = int(row["residual_risk_score"])
    row["residual_band"] = risk_band(score) if score else None
    return row


def create_risk_assessment(
    db: Database,
    *,
    actor: str,
    title: str,
    assessor: str,
    assessed_on: date,
    hire_id: int | None = None,
    site_id: int | None = None,
    job_id: int | None = None,
    review_due_on: date | None = None,
    supersedes_id: int | None = None,
    hazards: tuple[Hazard, ...] = (),
    notes: str | None = None,
) -> Row:
    actor = require_actor(actor)
    clean_title = require_text(title, field="assessment title")
    clean_assessor = require_text(assessor, field="assessor", max_length=100)
    if review_due_on is not None and review_due_on < assessed_on:
        raise ValidationError(
            f"review due {review_due_on.isoformat()} is before assessment "
            f"{assessed_on.isoformat()}",
            code="rams_review_before_assessment",
        )
    for hazard in hazards:
        _check_hazard(hazard)
    with db.transaction() as conn:
        check_safety_context(conn, hire_id=hire_id, site_id=site_id, job_id=job_id)
        if supersedes_id is not None:
            predecessor = assessment_row(conn, supersedes_id)
            if predecessor["status"] != "approved":
                raise StateError(
                    f"risk assessment {predecessor['reference']} is "
                    f"{predecessor['status']}; only an approved assessment "
                    "can be superseded",
                    code="rams_supersede_invalid",
                )
        cursor = conn.execute(
            "INSERT INTO risk_assessments (reference, title, hire_id, site_id, job_id,"
            " assessor, assessed_on, review_due_on, supersedes_id, notes, created_by,"
            " created_at) VALUES ('pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_title,
                hire_id,
                site_id,
                job_id,
                clean_assessor,
                assessed_on.isoformat(),
                review_due_on.isoformat() if review_due_on else None,
                supersedes_id,
                optional_text(notes, field="notes"),
                actor,
                db.now_iso(),
            ),
        )
        assessment_id = int(cursor.lastrowid or 0)
        reference = f"RAMS-{assessment_id:06d}"
        conn.execute(
            "UPDATE risk_assessments SET reference = ? WHERE id = ?",
            (reference, assessment_id),
        )
        for hazard in hazards:
            _insert_hazard(conn, db, assessment_id, hazard)
        _refresh_residual(conn, assessment_id)
        db.audit(
            conn,
            actor=actor,
            action="risk_assessment.create",
            entity_type="risk_assessment",
            entity_id=assessment_id,
            detail={
                "reference": reference,
                "title": clean_title,
                "assessor": clean_assessor,
                "hazards": len(hazards),
                "supersedes_id": supersedes_id,
            },
        )
        return assessment_row(conn, assessment_id)


def _require_draft(row: Row) -> None:
    if row["status"] != "draft":
        raise StateError(
            f"risk assessment {row['reference']} is {row['status']}; hazards "
            "are editable only in draft",
            code="rams_not_draft",
        )


def add_hazard(db: Database, *, actor: str, assessment_id: int, hazard: Hazard) -> Row:
    actor = require_actor(actor)
    _check_hazard(hazard)
    with db.transaction() as conn:
        row = assessment_row(conn, assessment_id)
        _require_draft(row)
        hazard_id = _insert_hazard(conn, db, assessment_id, hazard)
        _refresh_residual(conn, assessment_id)
        db.audit(
            conn,
            actor=actor,
            action="risk_assessment.hazard_add",
            entity_type="risk_assessment",
            entity_id=assessment_id,
            detail={"reference": row["reference"], "hazard_id": hazard_id},
        )
        return assessment_row(conn, assessment_id)


def remove_hazard(db: Database, *, actor: str, assessment_id: int, hazard_id: int) -> Row:
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = assessment_row(conn, assessment_id)
        _require_draft(row)
        cursor = conn.execute(
            "DELETE FROM risk_assessment_hazards WHERE id = ? AND risk_assessment_id = ?",
            (hazard_id, assessment_id),
        )
        if cursor.rowcount == 0:
            raise NotFoundError(
                f"hazard {hazard_id} does not exist on {row['reference']}",
                code="rams_hazard_not_found",
            )
        _refresh_residual(conn, assessment_id)
        db.audit(
            conn,
            actor=actor,
            action="risk_assessment.hazard_remove",
            entity_type="risk_assessment",
            entity_id=assessment_id,
            detail={"reference": row["reference"], "hazard_id": hazard_id},
        )
        return assessment_row(conn, assessment_id)


def get_risk_assessment(db: Database, assessment_id: int) -> Row:
    with db.read() as conn:
        return assessment_row(conn, assessment_id)


def list_risk_assessments(
    db: Database,
    *,
    hire_id: int | None = None,
    site_id: int | None = None,
    job_id: int | None = None,
    status: str | None = None,
) -> list[Row]:
    if status is not None and status not in RAMS_STATUSES:
        raise ValidationError(
            f"status must be draft, approved or superseded: {status!r}",
            code="rams_status_invalid",
        )
    with db.read() as conn:
        rows = fetch_all(
            conn,
            RAMS_SELECT + " WHERE (? IS NULL OR r.hire_id = ?)"
            " AND (? IS NULL OR r.site_id = ?)"
            " AND (? IS NULL OR r.job_id = ?)"
            " AND (? IS NULL OR r.status = ?)"
            " ORDER BY r.assessed_on, r.id",
            (hire_id, hire_id, site_id, site_id, job_id, job_id, status, status),
        )
        return [assessment_row(conn, int(row["id"])) for row in rows]


def approve_risk_assessment(
    db: Database, *, actor: str, assessment_id: int, approved_on: date | None = None
) -> Row:
    """Approve a draft: segregated from the assessor, never extreme.

    Approving a successor supersedes its predecessor atomically.
    """
    actor = require_actor(actor)
    when = approved_on or date.today()
    with db.transaction() as conn:
        row = assessment_row(conn, assessment_id)
        if row["status"] != "draft":
            raise StateError(
                f"risk assessment {row['reference']} is {row['status']}; only "
                "drafts can be approved",
                code="rams_transition_invalid",
            )
        if actor == row["assessor"]:
            raise StateError(
                f"{actor} assessed {row['reference']} and cannot approve their own assessment",
                code="rams_approver_is_assessor",
            )
        if row["hazard_count"] == 0:
            raise StateError(
                f"risk assessment {row['reference']} has no hazards; an "
                "assessment of nothing approves nothing",
                code="rams_no_hazards",
            )
        if int(row["residual_risk_score"]) >= EXTREME_SCORE:
            raise StateError(
                f"risk assessment {row['reference']} still has extreme "
                f"residual risk ({row['residual_risk_score']}); re-plan the "
                "work instead of signing it off",
                code="rams_residual_extreme",
            )
        if when < date.fromisoformat(str(row["assessed_on"])):
            raise ValidationError(
                f"approval {when.isoformat()} is before assessment {row['assessed_on']}",
                code="rams_approval_before_assessment",
            )
        conn.execute(
            "UPDATE risk_assessments SET status = 'approved', approved_by = ?,"
            " approved_on = ? WHERE id = ?",
            (actor, when.isoformat(), assessment_id),
        )
        if row["supersedes_id"] is not None:
            conn.execute(
                "UPDATE risk_assessments SET status = 'superseded',"
                " superseded_by_id = ? WHERE id = ? AND status = 'approved'",
                (assessment_id, row["supersedes_id"]),
            )
        db.audit(
            conn,
            actor=actor,
            action="risk_assessment.approve",
            entity_type="risk_assessment",
            entity_id=assessment_id,
            detail={
                "reference": row["reference"],
                "assessor": row["assessor"],
                "residual_risk_score": row["residual_risk_score"],
                "supersedes_id": row["supersedes_id"],
            },
        )
        return assessment_row(conn, assessment_id)


def record_rams_review(
    db: Database,
    *,
    actor: str,
    assessment_id: int,
    reviewed_on: date,
    review_due_on: date | None = None,
) -> Row:
    """Record a review of an approved assessment, resetting its due date."""
    actor = require_actor(actor)
    with db.transaction() as conn:
        row = assessment_row(conn, assessment_id)
        if row["status"] != "approved":
            raise StateError(
                f"risk assessment {row['reference']} is {row['status']}; only "
                "approved assessments are reviewed",
                code="rams_transition_invalid",
            )
        if reviewed_on < date.fromisoformat(str(row["assessed_on"])):
            raise ValidationError(
                f"review {reviewed_on.isoformat()} is before assessment {row['assessed_on']}",
                code="rams_review_before_assessment",
            )
        if review_due_on is not None and review_due_on < reviewed_on:
            raise ValidationError(
                f"next review due {review_due_on.isoformat()} is before this "
                f"review {reviewed_on.isoformat()}",
                code="rams_review_before_assessment",
            )
        conn.execute(
            "UPDATE risk_assessments SET reviewed_on = ?, review_due_on = ? WHERE id = ?",
            (
                reviewed_on.isoformat(),
                review_due_on.isoformat() if review_due_on else row["review_due_on"],
                assessment_id,
            ),
        )
        db.audit(
            conn,
            actor=actor,
            action="risk_assessment.review",
            entity_type="risk_assessment",
            entity_id=assessment_id,
            detail={
                "reference": row["reference"],
                "reviewed_on": reviewed_on.isoformat(),
                "review_due_on": review_due_on.isoformat() if review_due_on else None,
            },
        )
        return assessment_row(conn, assessment_id)


def check_job_rams(conn: sqlite3.Connection, job: Row) -> None:
    """Refuse starting a RAMS-required job without approved cover.

    Cover is an approved assessment referencing the job or its hire,
    assessed on or before the scheduled date and not past its review
    due date. The refusal names what was found instead.
    """
    if not job["rams_required"]:
        return
    on_date = str(job["scheduled_date"])
    candidates = fetch_all(
        conn,
        "SELECT * FROM risk_assessments WHERE job_id = ?"
        " OR (? IS NOT NULL AND hire_id = ?) ORDER BY id",
        (job["id"], job["hire_id"], job["hire_id"]),
    )
    for assessment in candidates:
        if (
            assessment["status"] == "approved"
            and str(assessment["assessed_on"]) <= on_date
            and (assessment["review_due_on"] is None or str(assessment["review_due_on"]) >= on_date)
        ):
            return
    if not candidates:
        detail = "no risk assessment references the job or its hire"
    else:
        detail = "; ".join(
            f"{assessment['reference']} is "
            + (
                "past its review due date"
                if assessment["status"] == "approved"
                and assessment["review_due_on"] is not None
                and str(assessment["review_due_on"]) < on_date
                else str(assessment["status"])
            )
            for assessment in candidates
        )
    raise StateError(
        f"job {job['reference']} requires an approved risk assessment covering {on_date}: {detail}",
        code="job_rams_required",
    )
