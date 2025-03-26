"""Audit analytics: who changed what, and what looks wrong.

The audit trail is the one record every mutation writes, so it can
answer questions the operational tables cannot: which actors are
active, which entities churn, whether a segregated pair of actions
(create/approve, lock/unlock) was ever performed by the same actor
on the same record, and which actors, customers and components
have gone dormant.

Segregation pairs name the two actions a workflow keeps apart.
Where the service enforces the split, a finding means data that
predates the rule or bypassed the service; where it does not, a
finding is a review prompt, not proof of wrongdoing. The report
says which is which instead of implying every pair is a violation.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.store import Database, Row, fetch_all, fetch_required
from standfast.validate import require_date_range, require_positive_int

# (entity_type, first_action, second_action, enforced_by_service)
SEGREGATION_PAIRS: tuple[tuple[str, str, str, bool], ...] = (
    ("stocktake", "stocktake.submit", "stocktake.approve", True),
    ("risk_assessment", "risk_assessment.create", "risk_assessment.approve", True),
    ("subcontractor_invoice", "sub_invoice.receive", "sub_invoice.approve", True),
    ("pay_run", "payroll.pay_run_create", "payroll.pay_run_approve", True),
    ("journal_period", "journal.period_lock", "journal.period_unlock", True),
    ("permit", "permit.create", "permit.approve", False),
    ("dispute", "dispute.open", "dispute.resolved_credit", True),
    ("dispute", "dispute.open", "dispute.resolved_writeoff", True),
    ("dispute", "dispute.open", "dispute.rejected", True),
)


# _range assembles only closed clause text; every value is bound.
def _range(since: date | None, until: date | None) -> tuple[str, tuple[str, ...]]:
    if since is not None and until is not None:
        require_date_range(since, until, start_field="since", end_field="until")
    clauses: list[str] = []
    params: list[str] = []
    if since is not None:
        clauses.append("substr(created_at, 1, 10) >= ?")
        params.append(since.isoformat())
    if until is not None:
        clauses.append("substr(created_at, 1, 10) <= ?")
        params.append(until.isoformat())
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, tuple(params)


def actor_activity(
    db: Database, *, since: date | None = None, until: date | None = None
) -> list[Row]:
    """Mutations per actor with share of the whole, busiest first."""
    where, params = _range(since, until)
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT actor, COUNT(*) AS mutations,"  # noqa: S608
            " COUNT(DISTINCT action) AS distinct_actions,"
            " COUNT(DISTINCT entity_type) AS distinct_entities,"
            " MIN(created_at) AS first_seen, MAX(created_at) AS last_seen"
            f" FROM audit_log{where} GROUP BY actor"
            " ORDER BY mutations DESC, actor",
            params,
        )
    total = sum(int(row["mutations"]) for row in rows)
    for row in rows:
        row["share_bp"] = (
            (2 * int(row["mutations"]) * 10_000 + total) // (2 * total) if total else None
        )
    return rows


def entity_heatmap(db: Database, *, since: date | None = None, until: date | None = None) -> Row:
    """Mutations per entity type per day, with per-entity totals."""
    where, params = _range(since, until)
    with db.read() as conn:
        cells = fetch_all(
            conn,
            "SELECT entity_type, substr(created_at, 1, 10) AS day,"  # noqa: S608
            " COUNT(*) AS mutations"
            f" FROM audit_log{where} GROUP BY entity_type, day"
            " ORDER BY entity_type, day",
            params,
        )
        totals = fetch_all(
            conn,
            "SELECT entity_type, COUNT(*) AS mutations,"  # noqa: S608
            " COUNT(DISTINCT actor) AS actors"
            f" FROM audit_log{where} GROUP BY entity_type"
            " ORDER BY mutations DESC, entity_type",
            params,
        )
    return {"cells": cells, "totals": totals}


def _entity_key(alias: str) -> str:
    """Record identity in the audit trail for one table alias.

    Records are keyed by entity_id, except journal periods, which
    are keyed by the period month carried in the detail JSON.
    """
    return (
        f"COALESCE(CAST({alias}.entity_id AS TEXT), json_extract({alias}.detail, '$.period_month'))"
    )


def segregation_report(db: Database) -> list[Row]:
    """Same actor on both sides of a segregated pair, same record."""
    findings: list[Row] = []
    with db.read() as conn:
        for entity_type, first, second, enforced in SEGREGATION_PAIRS:
            rows = fetch_all(
                conn,
                "SELECT a.actor AS actor, a.entity_id AS entity_id,"  # noqa: S608
                f" {_entity_key('a')} AS entity_key,"
                " MIN(a.created_at) AS first_at, MIN(b.created_at) AS second_at"
                " FROM audit_log a JOIN audit_log b"
                "  ON b.entity_type = a.entity_type AND b.actor = a.actor"
                f"  AND {_entity_key('b')} = {_entity_key('a')}"
                " WHERE a.entity_type = ? AND a.action = ? AND b.action = ?"
                " GROUP BY a.actor, entity_key ORDER BY entity_key, a.actor",
                (entity_type, first, second),
            )
            for row in rows:
                findings.append(
                    {
                        "entity_type": entity_type,
                        "entity_id": row["entity_id"],
                        "entity_key": row["entity_key"],
                        "actor": row["actor"],
                        "first_action": first,
                        "second_action": second,
                        "first_at": row["first_at"],
                        "second_at": row["second_at"],
                        "enforced_by_service": enforced,
                        "reading": (
                            "service enforces this split; investigate"
                            if enforced
                            else "review prompt, not proof of wrongdoing"
                        ),
                    }
                )
    return findings


def dormant_report(db: Database, *, as_of: date, days: int = 90) -> Row:
    """Actors, customers and components with no recent activity.

    An actor is dormant when their last mutation predates the
    cutoff. A customer is dormant when they existed before the
    cutoff and no hire started and no invoice was issued for them
    since. A component is dormant when it is active, existed
    before the cutoff, and no hire line for it started since.
    Definitions are stated because "dormant" means nothing without
    them.
    """
    require_positive_int(days, field="dormant days")
    cutoff = (as_of - timedelta(days=days)).isoformat()
    with db.read() as conn:
        actors = fetch_all(
            conn,
            "SELECT actor, MAX(created_at) AS last_seen, COUNT(*) AS mutations"
            " FROM audit_log GROUP BY actor"
            " HAVING substr(MAX(created_at), 1, 10) < ?"
            " ORDER BY last_seen, actor",
            (cutoff,),
        )
        customers = fetch_all(
            conn,
            "SELECT c.id, c.name, substr(c.created_at, 1, 10) AS created_on"
            " FROM customers c WHERE substr(c.created_at, 1, 10) < ?"
            " AND NOT EXISTS (SELECT 1 FROM hires h WHERE h.customer_id = c.id"
            "  AND h.start_date >= ?)"
            " AND NOT EXISTS (SELECT 1 FROM invoices i WHERE i.customer_id = c.id"
            "  AND i.issued_on >= ?)"
            " ORDER BY c.name, c.id",
            (cutoff, cutoff, cutoff),
        )
        components = fetch_all(
            conn,
            "SELECT c.id, c.sku, c.name, substr(c.created_at, 1, 10) AS created_on"
            " FROM components c WHERE c.status = 'active'"
            " AND substr(c.created_at, 1, 10) < ?"
            " AND NOT EXISTS (SELECT 1 FROM hire_lines hl"
            "  JOIN hires h ON h.id = hl.hire_id"
            "  WHERE hl.component_id = c.id AND h.start_date >= ?)"
            " ORDER BY c.sku",
            (cutoff, cutoff),
        )
    return {
        "as_of": as_of.isoformat(),
        "dormant_days": days,
        "cutoff": cutoff,
        "actors": actors,
        "customers": customers,
        "components": components,
    }


def audit_summary(db: Database, *, as_of: date) -> Row:
    """Headline audit numbers for the metrics snapshot and CLI."""
    with db.read() as conn:
        totals = fetch_required(
            conn,
            "SELECT COUNT(*) AS mutations, COUNT(DISTINCT actor) AS actors,"
            " COUNT(DISTINCT action) AS actions,"
            " COUNT(DISTINCT entity_type) AS entity_types,"
            " MAX(created_at) AS last_mutation_at FROM audit_log",
        )
    dormant = dormant_report(db, as_of=as_of)
    return {
        **totals,
        "segregation_findings": len(segregation_report(db)),
        "dormant_actors_90d": len(dormant["actors"]),
    }
