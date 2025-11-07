"""Governance documents: approval chains, data-quality runs, rosters."""

from __future__ import annotations

from datetime import date

from standfast.approvals import get_chain
from standfast.data_quality import get_run
from standfast.documents.core import new_document, table_section
from standfast.money import format_money
from standfast.roster import get_period
from standfast.store import Database, Row


def approval_document(db: Database, chain_id: int, *, issued_on: date | None = None) -> Row:
    chain = get_chain(db, chain_id)
    meta = [
        ("Chain", str(chain["reference"])),
        ("Subject", f"{chain['subject_kind']} {chain['subject_reference']}"),
        ("Status", str(chain["status"])),
        ("Requested", f"{chain['requested_on']} by {chain['requested_by']}"),
        ("Expires", str(chain["expires_on"])),
    ]
    if chain["amount_cents"] is not None:
        meta.append(("Amount", format_money(int(chain["amount_cents"]))))
    if chain["amount_bp"] is not None:
        meta.append(("Amount (basis points)", str(chain["amount_bp"])))
    if chain["applied_by"]:
        meta.append(("Applied", f"{chain['applied_on']} by {chain['applied_by']}"))
    step_rows = [
        [
            str(step["step_number"]),
            str(step["required_role"] or step["named_approver"]),
            str(step["status"]),
            str(step["decided_by"] or ""),
            str(step["decided_on"] or ""),
            str(step["delegated_from"] or ""),
            str(step["decision_notes"] or ""),
        ]
        for step in chain["steps"]
    ]
    return new_document(
        db,
        kind="approval",
        title=f"Approval {chain['reference']}: {chain['title']}",
        reference=str(chain["reference"]),
        party_name=str(chain["requested_by"]),
        issued_on=issued_on,
        meta=meta,
        sections=[
            table_section(
                "Steps",
                ["Step", "Approver", "Status", "Decided by", "On", "Delegated from", "Notes"],
                step_rows,
            )
        ],
        notes=[
            "Steps are decided strictly in order; the requester never"
            " decides and no actor decides two steps."
        ],
    )


def data_quality_document(db: Database, run_id: int, *, issued_on: date | None = None) -> Row:
    run = get_run(db, run_id)
    meta = [
        ("Run", str(run["reference"])),
        ("Run on", f"{run['run_on']} by {run['actor']}"),
        ("Rules evaluated", str(run["rules_evaluated"])),
        ("Violations", str(run["violation_count"])),
        ("Critical", str(run["critical_count"])),
        ("Error", str(run["error_count"])),
        ("Warning", str(run["warning_count"])),
        ("Info", str(run["info_count"])),
    ]
    violation_rows = [
        [
            str(item["severity"]),
            str(item["rule_code"]),
            f"{item['entity_kind']} {item['entity_reference']}",
            str(item["detail"]),
            str(item["observed_value"] or ""),
        ]
        for item in run["violations"]
    ]
    return new_document(
        db,
        kind="data_quality",
        title=f"Data quality run {run['reference']}",
        reference=str(run["reference"]),
        party_name=str(run["actor"]),
        issued_on=issued_on,
        meta=meta,
        sections=[
            table_section(
                "Violations",
                ["Severity", "Rule", "Entity", "Detail", "Observed"],
                violation_rows,
            )
        ],
        notes=[
            "Violations are stored snapshots from the run; fixing a"
            " record does not rewrite this report."
        ],
    )


def roster_document(db: Database, period_id: int, *, issued_on: date | None = None) -> Row:
    period = get_period(db, period_id)
    meta = [
        ("Period", str(period["reference"])),
        ("Name", str(period["name"])),
        ("Dates", f"{period['starts_on']} to {period['ends_on']}"),
        ("Status", str(period["status"])),
        ("Created by", str(period["created_by"])),
    ]
    if period["published_by"]:
        meta.append(("Published", f"{period['published_on']} by {period['published_by']}"))
    assignment_rows = [
        [
            str(item["work_date"]),
            str(item["member_name"]),
            str(item["kind"]),
            str(item["pattern_code"] or ""),
            str(item["working_minutes"]),
        ]
        for item in period["assignments"]
    ]
    return new_document(
        db,
        kind="roster",
        title=f"Roster {period['reference']}: {period['name']}",
        reference=str(period["reference"]),
        party_name=str(period["created_by"]),
        issued_on=issued_on,
        meta=meta,
        sections=[
            table_section(
                "Assignments",
                ["Date", "Member", "Kind", "Pattern", "Working minutes"],
                assignment_rows,
            )
        ],
        notes=[
            "A published roster was rest-rule checked and segregated"
            " from its creator at publish time."
        ],
    )
