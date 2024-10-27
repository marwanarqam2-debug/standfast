"""Checklist trend reports: where failures concentrate."""

from __future__ import annotations

from datetime import date

from standfast.store import Database, Row, fetch_all


def _rate_bp(failures: int, answered: int) -> int | None:
    if answered == 0:
        return None
    return round(failures * 10000 / answered)


def trend_by_item(db: Database, *, since: date | None = None) -> Row:
    """Failure rate per template item over completed checklists."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT t.code AS template_code, i.sequence, i.prompt, i.severity,"
            " COUNT(r.id) AS answered,"
            " SUM(CASE WHEN r.outcome = 'fail' THEN 1 ELSE 0 END) AS failures,"
            " SUM(CASE WHEN r.outcome = 'na' THEN 1 ELSE 0 END) AS not_applicable"
            " FROM checklist_results r"
            " JOIN checklist_inspections ci ON ci.id = r.checklist_inspection_id"
            " JOIN checklist_items i ON i.id = r.item_id"
            " JOIN checklist_templates t ON t.id = ci.template_id"
            " WHERE ci.status = 'completed'"
            " AND (? IS NULL OR ci.completed_on >= ?)"
            " GROUP BY t.code, i.sequence, i.prompt, i.severity"
            " ORDER BY failures DESC, t.code, i.sequence",
            (since.isoformat() if since else None, since.isoformat() if since else None),
        )
    for row in rows:
        applicable = int(row["answered"]) - int(row["not_applicable"])
        row["applicable"] = applicable
        row["failure_rate_bp"] = _rate_bp(int(row["failures"]), applicable)
    return {"since": since.isoformat() if since else None, "items": rows}


def trend_by_customer(db: Database, *, since: date | None = None) -> Row:
    """Completed checklist results grouped by customer."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT c.id AS customer_id, c.name AS customer_name,"
            " COUNT(*) AS completed,"
            " SUM(CASE WHEN ci.result = 'pass' THEN 1 ELSE 0 END) AS passes,"
            " SUM(CASE WHEN ci.result = 'advisory' THEN 1 ELSE 0 END) AS advisories,"
            " SUM(CASE WHEN ci.result = 'fail' THEN 1 ELSE 0 END) AS failures"
            " FROM checklist_inspections ci"
            " JOIN hires h ON h.id = ci.hire_id"
            " JOIN customers c ON c.id = h.customer_id"
            " WHERE ci.status = 'completed'"
            " AND (? IS NULL OR ci.completed_on >= ?)"
            " GROUP BY c.id, c.name ORDER BY failures DESC, c.name",
            (since.isoformat() if since else None, since.isoformat() if since else None),
        )
    for row in rows:
        row["failure_rate_bp"] = _rate_bp(int(row["failures"]), int(row["completed"]))
    return {"since": since.isoformat() if since else None, "customers": rows}


def trend_by_site(db: Database, *, since: date | None = None) -> Row:
    """Completed checklist results grouped by site (hire's site)."""
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT s.id AS site_id, s.name AS site_name,"
            " COUNT(*) AS completed,"
            " SUM(CASE WHEN ci.result = 'fail' THEN 1 ELSE 0 END) AS failures,"
            " SUM(CASE WHEN ci.result = 'advisory' THEN 1 ELSE 0 END) AS advisories"
            " FROM checklist_inspections ci"
            " JOIN hires h ON h.id = ci.hire_id"
            " LEFT JOIN sites s ON s.id = h.site_id"
            " WHERE ci.status = 'completed'"
            " AND (? IS NULL OR ci.completed_on >= ?)"
            " GROUP BY s.id, s.name ORDER BY failures DESC, s.name",
            (since.isoformat() if since else None, since.isoformat() if since else None),
        )
    for row in rows:
        if row["site_name"] is None:
            row["site_name"] = "(no site)"
        row["failure_rate_bp"] = _rate_bp(int(row["failures"]), int(row["completed"]))
    return {"since": since.isoformat() if since else None, "sites": rows}
