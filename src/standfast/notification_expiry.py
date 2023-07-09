"""Expiry reminders: framework contracts and insurance policies.

Split from :mod:`standfast.notification_generators` at the expiry
seam: both generators queue staged 90/30/7-day warnings under
dedupe keys, contracts to the customer, policies internally.
"""

from __future__ import annotations

from datetime import date, timedelta

from standfast.notification_generators import (
    _customer_map,
    _queue_for_customer,
    _result,
    _tally,
)
from standfast.notifications import queue_notification
from standfast.settings import company_profile
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor

CONTRACT_REMINDER_STAGES_DAYS = (90, 30, 7)
POLICY_REMINDER_STAGES_DAYS = (90, 30, 7)
TENDER_REMINDER_STAGES_DAYS = (14, 7, 1)


def _stages_due(days_remaining: int, stages: tuple[int, ...]) -> list[int]:
    """Stages already reached: a record inside the last stage queues
    every stage it missed, each as a distinct record."""
    return [stage for stage in stages if days_remaining <= stage]


def run_contract_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue framework-contract expiry reminders at 90/30/7 days out.

    One notification per contract per stage (dedupe key), honouring
    opt-outs and missing recipients with counted skips, exactly like
    dunning. A contract already inside the 7-day stage queues every
    stage it missed, each as a distinct record.
    """
    actor = require_actor(actor)
    company = str(company_profile(db)["name"])
    result = _result()
    result["as_of"] = as_of.isoformat()
    horizon = (as_of + timedelta(days=max(CONTRACT_REMINDER_STAGES_DAYS))).isoformat()
    with db.transaction() as conn:
        contracts = fetch_all(
            conn,
            "SELECT c.*, cu.name AS customer_name FROM contracts c"
            " JOIN customers cu ON cu.id = c.customer_id"
            " WHERE c.status = 'active' AND c.ends_on >= ? AND c.ends_on <= ?"
            " ORDER BY c.ends_on, c.id",
            (as_of.isoformat(), horizon),
        )
        customers = _customer_map(conn, {int(row["customer_id"]) for row in contracts})
        for contract in contracts:
            days_remaining = (date.fromisoformat(str(contract["ends_on"])) - as_of).days
            for stage in _stages_due(days_remaining, CONTRACT_REMINDER_STAGES_DAYS):
                _queue_for_customer(
                    conn,
                    db,
                    actor=actor,
                    customer=customers[int(contract["customer_id"])],
                    template_code="contract_expiring",
                    variables={
                        "customer_name": contract["customer_name"],
                        "contract_reference": contract["reference"],
                        "contract_title": contract["title"],
                        "ends_on": contract["ends_on"],
                        "company_name": company,
                    },
                    dedupe_key=f"contract:{contract['id']}:expiring:{stage}",
                    entity_type="contract",
                    entity_id=int(contract["id"]),
                    due_on=str(contract["ends_on"]),
                    result=result,
                )
    return result


def run_policy_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal policy-expiry reminders at 90/30/7 days out,
    plus one lapsed reminder per kind left without cover.

    Recipient is the company email setting; without one, reminders
    are counted as skipped, never queued to nowhere. A policy that
    was renewed (a successor of the same kind in force) does not
    queue a lapsed reminder.
    """
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    horizon = (as_of + timedelta(days=max(POLICY_REMINDER_STAGES_DAYS))).isoformat()
    with db.transaction() as conn:
        policies = fetch_all(
            conn,
            "SELECT * FROM insurance_policies WHERE status = 'active'"
            " AND valid_to >= ? AND valid_to <= ? ORDER BY valid_to, id",
            (as_of.isoformat(), horizon),
        )
        lapsed = fetch_all(
            conn,
            "SELECT p.* FROM insurance_policies p WHERE p.status = 'active'"
            " AND p.valid_to < ? AND NOT EXISTS ("
            "  SELECT 1 FROM insurance_policies q WHERE q.kind = p.kind"
            "  AND q.status = 'active' AND q.valid_from <= ? AND q.valid_to >= ?)"
            " ORDER BY p.valid_to, p.id",
            (as_of.isoformat(), as_of.isoformat(), as_of.isoformat()),
        )
        # One lapsed reminder per kind: the most recently expired policy.
        latest_lapsed: dict[str, Row] = {}
        for policy in lapsed:
            latest_lapsed[str(policy["kind"])] = policy
        if recipient is None:
            result["skipped_no_recipient"] += len(policies) + len(latest_lapsed)
            return result
        for policy in policies:
            days_remaining = (date.fromisoformat(str(policy["valid_to"])) - as_of).days
            for stage in _stages_due(days_remaining, POLICY_REMINDER_STAGES_DAYS):
                queued = queue_notification(
                    conn,
                    db,
                    actor=actor,
                    template_code="policy_expiring",
                    customer_id=None,
                    recipient=recipient,
                    channel="email",
                    variables={
                        "policy_reference": policy["reference"],
                        "policy_kind": policy["kind"],
                        "insurer": policy["insurer"],
                        "valid_to": policy["valid_to"],
                        "company_name": company,
                    },
                    dedupe_key=f"policy:{policy['id']}:expiring:{stage}",
                    entity_type="insurance_policy",
                    entity_id=int(policy["id"]),
                    due_on=str(policy["valid_to"]),
                )
                _tally(result, queued)
        for policy in latest_lapsed.values():
            queued = queue_notification(
                conn,
                db,
                actor=actor,
                template_code="policy_expiring",
                customer_id=None,
                recipient=recipient,
                channel="email",
                variables={
                    "policy_reference": policy["reference"],
                    "policy_kind": policy["kind"],
                    "insurer": policy["insurer"],
                    "valid_to": policy["valid_to"],
                    "company_name": company,
                },
                dedupe_key=f"policy:{policy['id']}:lapsed",
                entity_type="insurance_policy",
                entity_id=int(policy["id"]),
                due_on=str(policy["valid_to"]),
            )
            _tally(result, queued)
    return result


def run_tender_reminders(db: Database, *, actor: str, as_of: date) -> Row:
    """Queue internal tender-deadline reminders at 14/7/1 days out.

    Open (draft/submitted) tenders only; an open tender already past
    its deadline queues one overdue reminder instead of the stages it
    missed. Recipient is the company email setting; without one,
    reminders are counted as skipped, never queued to nowhere.
    Record only -- nothing is sent.
    """
    actor = require_actor(actor)
    profile = company_profile(db)
    company = str(profile["name"])
    recipient = str(profile["email"] or "") or None
    result = _result()
    result["as_of"] = as_of.isoformat()
    horizon = (as_of + timedelta(days=max(TENDER_REMINDER_STAGES_DAYS))).isoformat()
    with db.transaction() as conn:
        tenders = fetch_all(
            conn,
            "SELECT t.*, c.name AS customer_name FROM tenders t"
            " JOIN customers c ON c.id = t.customer_id"
            " WHERE t.status IN ('draft', 'submitted') AND t.deadline_date <= ?"
            " ORDER BY t.deadline_date, t.id",
            (horizon,),
        )
        if recipient is None:
            result["skipped_no_recipient"] += len(tenders)
            return result
        for tender in tenders:
            days_remaining = (date.fromisoformat(str(tender["deadline_date"])) - as_of).days
            stages: list[str] = (
                ["overdue"]
                if days_remaining < 0
                else [
                    str(stage) for stage in _stages_due(days_remaining, TENDER_REMINDER_STAGES_DAYS)
                ]
            )
            for stage in stages:
                queued = queue_notification(
                    conn,
                    db,
                    actor=actor,
                    template_code="tender_deadline",
                    customer_id=None,
                    recipient=recipient,
                    channel="email",
                    variables={
                        "tender_reference": tender["reference"],
                        "tender_title": tender["title"],
                        "customer_name": tender["customer_name"],
                        "status": tender["status"],
                        "deadline_date": tender["deadline_date"],
                        "company_name": company,
                    },
                    dedupe_key=f"tender:{tender['id']}:deadline:{stage}",
                    entity_type="tender",
                    entity_id=int(tender["id"]),
                    due_on=str(tender["deadline_date"]),
                )
                _tally(result, queued)
    return result
