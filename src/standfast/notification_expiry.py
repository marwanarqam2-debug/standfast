"""Expiry reminders: framework contracts, insurance, tenders.

Split from :mod:`standfast.notification_generators` at the expiry
seam. All three generators queue staged warnings under dedupe keys
-- contracts to the customer, policies and tenders internally -- so
they share one staged-reminder engine and differ only in their spec:
which rows are due, which template they fill, and which stages
apply. A record already inside the last stage queues every stage it
missed, each as a distinct record.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from standfast.notification_generators import (
    _customer_map,
    _queue_for_customer,
    _queue_internal,
    _result,
)
from standfast.settings import company_profile
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor

CONTRACT_REMINDER_STAGES_DAYS = (90, 30, 7)
POLICY_REMINDER_STAGES_DAYS = (90, 30, 7)
TENDER_REMINDER_STAGES_DAYS = (14, 7, 1)


@dataclass(frozen=True)
class _ExpirySpec:
    template_code: str
    entity_type: str
    stages: tuple[int, ...]
    date_field: str
    dedupe_prefix: str
    query: str
    params: Callable[[date, str], tuple[Any, ...]]
    variables: Callable[[Row], dict[str, Any]]
    # Past the date: "none" queues nothing extra, "lapsed"/"overdue"
    # queue one extra stage under that name.
    past_stage: str = "none"
    past_query: str | None = None
    # Collapse past rows to one per key (latest policy per kind).
    past_collapse_key: str | None = None


def _stages_due(days_remaining: int, stages: tuple[int, ...]) -> list[int]:
    return [stage for stage in stages if days_remaining <= stage]


_CONTRACT = _ExpirySpec(
    "contract_expiring",
    "contract",
    CONTRACT_REMINDER_STAGES_DAYS,
    "ends_on",
    "contract:{id}:expiring:{stage}",
    "SELECT c.*, cu.name AS customer_name FROM contracts c"
    " JOIN customers cu ON cu.id = c.customer_id"
    " WHERE c.status = 'active' AND c.ends_on >= ? AND c.ends_on <= ?"
    " ORDER BY c.ends_on, c.id",
    lambda as_of, horizon: (as_of.isoformat(), horizon),
    lambda row: {
        "customer_name": row["customer_name"],
        "contract_reference": row["reference"],
        "contract_title": row["title"],
        "ends_on": row["ends_on"],
    },
)

_POLICY = _ExpirySpec(
    "policy_expiring",
    "insurance_policy",
    POLICY_REMINDER_STAGES_DAYS,
    "valid_to",
    "policy:{id}:expiring:{stage}",
    "SELECT * FROM insurance_policies WHERE status = 'active'"
    " AND valid_to >= ? AND valid_to <= ? ORDER BY valid_to, id",
    lambda as_of, horizon: (as_of.isoformat(), horizon),
    lambda row: {
        "policy_reference": row["reference"],
        "policy_kind": row["kind"],
        "insurer": row["insurer"],
        "valid_to": row["valid_to"],
    },
    past_stage="lapsed",
    # A renewed policy (successor of the same kind in force) does
    # not queue a lapsed reminder.
    past_query=(
        "SELECT p.* FROM insurance_policies p WHERE p.status = 'active'"
        " AND p.valid_to < ? AND NOT EXISTS ("
        "  SELECT 1 FROM insurance_policies q WHERE q.kind = p.kind"
        "  AND q.status = 'active' AND q.valid_from <= ? AND q.valid_to >= ?)"
        " ORDER BY p.valid_to, p.id"
    ),
    past_collapse_key="kind",
)

_TENDER = _ExpirySpec(
    "tender_deadline",
    "tender",
    TENDER_REMINDER_STAGES_DAYS,
    "deadline_date",
    "tender:{id}:deadline:{stage}",
    "SELECT t.*, c.name AS customer_name FROM tenders t"
    " JOIN customers c ON c.id = t.customer_id"
    " WHERE t.status IN ('draft', 'submitted') AND t.deadline_date <= ?"
    " ORDER BY t.deadline_date, t.id",
    lambda as_of, horizon: (horizon,),
    lambda row: {
        "tender_reference": row["reference"],
        "tender_title": row["title"],
        "customer_name": row["customer_name"],
        "status": row["status"],
        "deadline_date": row["deadline_date"],
    },
    # An open tender already past its deadline queues one overdue
    # reminder instead of the stages it missed; the main query
    # already returns those rows, so there is no past query.
    past_stage="overdue",
)


def _past_rows(conn: sqlite3.Connection, spec: _ExpirySpec, as_of: date) -> list[Row]:
    if spec.past_query is None:
        return []
    rows = fetch_all(
        conn, spec.past_query, (as_of.isoformat(), as_of.isoformat(), as_of.isoformat())
    )
    if spec.past_collapse_key is None:
        return rows
    latest: dict[str, Row] = {}
    for row in rows:
        latest[str(row[spec.past_collapse_key])] = row
    return list(latest.values())


def _run_internal(db: Database, *, actor: str, as_of: date, spec: _ExpirySpec) -> Row:
    """Staged reminders to the company email; counted skips without one."""
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    horizon = (as_of + timedelta(days=max(spec.stages))).isoformat()
    with db.transaction() as conn:
        rows = fetch_all(conn, spec.query, spec.params(as_of, horizon))
        past = _past_rows(conn, spec, as_of)
        if recipient is None:
            result["skipped_no_recipient"] += len(rows) + len(past)
            return result
        for row in rows:
            days_remaining = (date.fromisoformat(str(row[spec.date_field])) - as_of).days
            if days_remaining < 0 and spec.past_stage == "overdue":
                stages: list[str] = ["overdue"]
            else:
                stages = [str(stage) for stage in _stages_due(days_remaining, spec.stages)]
            for stage in stages:
                _queue_internal(
                    conn,
                    db,
                    actor=actor,
                    recipient=recipient,
                    template_code=spec.template_code,
                    variables={**spec.variables(row), "company_name": company},
                    dedupe_key=spec.dedupe_prefix.format(id=row["id"], stage=stage),
                    entity_type=spec.entity_type,
                    entity_id=int(row["id"]),
                    due_on=str(row[spec.date_field]),
                    result=result,
                )
        for row in past:
            _queue_internal(
                conn,
                db,
                actor=actor,
                recipient=recipient,
                template_code=spec.template_code,
                variables={**spec.variables(row), "company_name": company},
                dedupe_key=spec.dedupe_prefix.format(id=row["id"], stage=spec.past_stage).replace(
                    ":expiring:", ":"
                ),
                entity_type=spec.entity_type,
                entity_id=int(row["id"]),
                due_on=str(row[spec.date_field]),
                result=result,
            )
    return result


def run_contract_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue framework-contract expiry reminders at 90/30/7 days out,
    to each customer, honouring opt-outs and missing recipients."""
    actor = require_actor(actor)
    company = str(company_profile(db)["name"])
    result = _result()
    result["as_of"] = as_of.isoformat()
    spec = _CONTRACT
    horizon = (as_of + timedelta(days=max(spec.stages))).isoformat()
    with db.transaction() as conn:
        contracts = fetch_all(conn, spec.query, spec.params(as_of, horizon))
        customers = _customer_map(conn, {int(row["customer_id"]) for row in contracts})
        for contract in contracts:
            days_remaining = (date.fromisoformat(str(contract["ends_on"])) - as_of).days
            for stage in _stages_due(days_remaining, spec.stages):
                _queue_for_customer(
                    conn,
                    db,
                    actor=actor,
                    customer=customers[int(contract["customer_id"])],
                    template_code=spec.template_code,
                    variables={**spec.variables(contract), "company_name": company},
                    dedupe_key=spec.dedupe_prefix.format(id=contract["id"], stage=stage),
                    entity_type=spec.entity_type,
                    entity_id=int(contract["id"]),
                    due_on=str(contract["ends_on"]),
                    result=result,
                )
    return result


def run_policy_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal policy-expiry reminders at 90/30/7 days out,
    plus one lapsed reminder per kind left without cover."""
    return _run_internal(db, actor=require_actor(actor), as_of=as_of, spec=_POLICY)


def run_tender_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal tender-deadline reminders at 14/7/1 days out;
    open tenders past deadline queue one overdue reminder."""
    return _run_internal(db, actor=require_actor(actor), as_of=as_of, spec=_TENDER)
