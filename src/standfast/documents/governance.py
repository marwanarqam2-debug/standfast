"""Governance documents: approvals, data quality, rosters, lifecycle,
contract profitability, competency statements, yard audits."""

from __future__ import annotations

from datetime import date

from standfast.approvals import get_chain
from standfast.competency import list_assessments, list_requirements
from standfast.competency_reports import gap_report
from standfast.contract_profitability import contract_profitability, renewal_inputs
from standfast.data_quality import get_run
from standfast.documents.core import meta_pairs, new_document, notes_with, table_section
from standfast.errors import NotFoundError
from standfast.lifecycle import component_lifecycle
from standfast.money import format_money
from standfast.portal_access import get_grant
from standfast.roster import get_period
from standfast.store import Database, Row, fetch_one
from standfast.yard_audits import get_audit


def approval_document(db: Database, chain_id: int, *, issued_on: date | None = None) -> Row:
    chain = get_chain(db, chain_id)
    meta = meta_pairs(
        ("Chain", chain["reference"]),
        ("Subject", f"{chain['subject_kind']} {chain['subject_reference']}"),
        ("Status", chain["status"]),
        ("Requested", f"{chain['requested_on']} by {chain['requested_by']}"),
        ("Expires", chain["expires_on"]),
        (
            "Amount",
            format_money(int(chain["amount_cents"])) if chain["amount_cents"] is not None else None,
        ),
        ("Amount (basis points)", chain["amount_bp"]),
        (
            "Applied",
            f"{chain['applied_on']} by {chain['applied_by']}" if chain["applied_by"] else None,
        ),
    )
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
        notes=notes_with(
            "Steps are decided strictly in order; the requester never"
            " decides and no actor decides two steps."
        ),
    )


def data_quality_document(db: Database, run_id: int, *, issued_on: date | None = None) -> Row:
    run = get_run(db, run_id)
    meta = meta_pairs(
        ("Run", run["reference"]),
        ("Run on", f"{run['run_on']} by {run['actor']}"),
        ("Rules evaluated", run["rules_evaluated"]),
        ("Violations", run["violation_count"]),
        ("Critical", run["critical_count"]),
        ("Error", run["error_count"]),
        ("Warning", run["warning_count"]),
        ("Info", run["info_count"]),
    )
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
        notes=notes_with(
            "Violations are stored snapshots from the run; fixing a"
            " record does not rewrite this report."
        ),
    )


def roster_document(db: Database, period_id: int, *, issued_on: date | None = None) -> Row:
    period = get_period(db, period_id)
    meta = meta_pairs(
        ("Period", period["reference"]),
        ("Name", period["name"]),
        ("Dates", f"{period['starts_on']} to {period['ends_on']}"),
        ("Status", period["status"]),
        ("Created by", period["created_by"]),
        (
            "Published",
            f"{period['published_on']} by {period['published_by']}"
            if period["published_by"]
            else None,
        ),
    )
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
        notes=notes_with(
            "A published roster was rest-rule checked and segregated"
            " from its creator at publish time."
        ),
    )


def lifecycle_document(db: Database, component_id: int, *, issued_on: date | None = None) -> Row:
    """One component line's lifecycle statement: fleet and events."""
    with db.read() as conn:
        row = fetch_one(conn, "SELECT sku FROM components WHERE id = ?", (component_id,))
    if row is None:
        raise NotFoundError(f"component {component_id} does not exist", code="component_not_found")
    record = component_lifecycle(db, str(row["sku"]))
    meta = meta_pairs(
        ("Component", f"{record['sku']} {record['name']}"),
        ("Category", record["category"]),
        ("Status", record["status"]),
        ("Expected life (years)", record["expected_life_years"] or "unrecorded"),
        ("In service since", record["in_service_since"] or "unrecorded"),
        ("In service quantity", record["in_service_quantity"]),
        ("Retired quantity", record["retired_quantity"]),
        ("Replacement cost", format_money(int(record["replacement_cost_cents"]))),
    )
    event_rows = [
        [
            str(event["occurred_on"]),
            str(event["kind"]),
            str(event["quantity"]),
            format_money(int(event["unit_cost_cents"]))
            if event["unit_cost_cents"] is not None
            else "",
            str(event["supplier_name"] or ""),
            str(event["created_by"]),
        ]
        for event in record["events"]
    ]
    return new_document(
        db,
        kind="lifecycle",
        title=f"Lifecycle statement {record['sku']}: {record['name']}",
        reference=str(record["sku"]),
        party_name=str(record["name"]),
        issued_on=issued_on,
        meta=meta,
        sections=[
            table_section(
                "Lifecycle events",
                ["Date", "Kind", "Quantity", "Unit cost", "Supplier", "Recorded by"],
                event_rows,
            )
        ],
        notes=notes_with(
            "Lifecycle events are the planning record; stock pools are"
            " the quantity record. The two are reconciled in reports,"
            " never silently merged."
        ),
    )


def contract_profitability_document(
    db: Database, contract_id: int, *, issued_on: date | None = None
) -> Row:
    """One contract's margin statement with renewal inputs."""
    profit = contract_profitability(db, contract_id=contract_id)
    as_of = issued_on or date.fromisoformat(str(profit["period_end"]))
    renewal = renewal_inputs(db, contract_id=contract_id, as_of=as_of)
    margin_bp = profit["margin_bp"]
    meta = meta_pairs(
        ("Contract", f"{profit['reference']} {profit['title']}"),
        ("Customer", profit["customer_name"]),
        ("Period", f"{profit['period_start']} to {profit['period_end']}"),
        ("Hires", f"{profit['hire_count']} ({profit['loss_making_hires']} loss-making)"),
        ("Revenue", format_money(int(profit["revenue_cents"]))),
        ("Hire costs", format_money(int(profit["hire_cost_cents"]))),
        ("Rebate accrued", format_money(int(profit["rebate_accrued_cents"]))),
        ("Margin", format_money(int(profit["margin_cents"]))),
        ("Margin (basis points)", margin_bp if margin_bp is not None else "n/a"),
        ("Renewal recommendation", renewal["recommendation"]),
    )
    element_rows = [
        [str(item["element"]), format_money(int(item["cost_cents"]))] for item in profit["elements"]
    ]
    hire_rows = [
        [
            str(row["reference"]),
            format_money(int(row["revenue_cents"])),
            format_money(int(row["total_cost_cents"])),
            format_money(int(row["margin_cents"])),
        ]
        for row in profit["hires"]
    ]
    return new_document(
        db,
        kind="contract_profitability",
        title=f"Contract profitability {profit['reference']}: {profit['title']}",
        reference=str(profit["reference"]),
        party_name=str(profit["customer_name"]),
        issued_on=issued_on,
        meta=meta,
        sections=[
            table_section("Cost elements", ["Element", "Cost"], element_rows),
            table_section("Hires", ["Hire", "Revenue", "Cost", "Margin"], hire_rows),
        ],
        notes=notes_with(
            profit["allocation"],
            "Renewal recommendation is decision support with stated"
            " thresholds; reasons: " + "; ".join(renewal["reasons"]),
        ),
    )


def competency_statement_document(
    db: Database, member_id: int, *, issued_on: date | None = None
) -> Row:
    """One member's competency statement: requirements, held levels, gaps."""
    as_of = issued_on or date.today()
    report = gap_report(db, as_of=as_of)
    cells = [row for row in report["rows"] if row["member_id"] == member_id]
    assessments = list_assessments(db, member_id=member_id)
    if cells:
        member_name = str(cells[0]["member_name"])
        role = str(cells[0]["role"])
    elif assessments:
        member_name = str(assessments[0]["member_name"])
        role = str(assessments[0]["member_role"])
    else:
        with db.read() as conn:
            row = fetch_one(conn, "SELECT name, role FROM crew_members WHERE id = ?", (member_id,))
        if row is None:
            raise NotFoundError(
                f"crew member {member_id} does not exist", code="crew_member_not_found"
            )
        member_name, role = str(row["name"]), str(row["role"])
    cell_rows = [
        [
            str(cell["course_code"]),
            str(cell["required_level_name"]),
            str(cell["held_level_name"] or "none"),
            str(cell["state"]),
            str(cell["expires_on"] or ""),
            str(cell["next_session_on"] or ""),
        ]
        for cell in cells
    ]
    assessment_rows = [
        [
            str(item["course_code"]),
            str(item["level_name"]),
            str(item["assessed_on"]),
            str(item["expires_on"] or "no expiry"),
            str(item["assessor"]),
            str(item["evidence"] or ""),
        ]
        for item in assessments
    ]
    requirements = [row for row in list_requirements(db) if row["role"] == role]
    return new_document(
        db,
        kind="competency_statement",
        title=f"Competency statement: {member_name} ({role})",
        reference=f"member-{member_id}",
        party_name=member_name,
        issued_on=issued_on,
        meta=meta_pairs(
            ("Member", member_name),
            ("Role", role),
            ("As of", as_of.isoformat()),
            ("Requirements for role", len(requirements)),
            ("Gaps", sum(1 for cell in cells if cell["state"] != "met")),
        ),
        sections=[
            table_section(
                "Requirement cells",
                ["Course", "Required", "Held", "State", "Expires", "Next session"],
                cell_rows,
            ),
            table_section(
                "Assessment history",
                ["Course", "Level", "Assessed", "Expires", "Assessor", "Evidence"],
                assessment_rows,
            ),
        ],
        notes=notes_with(
            "Levels are awareness, practitioner, advanced. An expired"
            " assessment holds nothing; the expiry day itself still holds."
        ),
    )


def yard_audit_document(db: Database, audit_id: int, *, issued_on: date | None = None) -> Row:
    """One yard safety audit: checklist outcomes, hazards and actions."""
    audit = get_audit(db, audit_id=audit_id)
    score = audit["score_bp"] if audit["score_bp"] is not None else audit["live_score_bp"]
    item_rows = [
        [
            str(item["area"]),
            str(item["check_text"]),
            str(item["severity"]),
            str(item["outcome"]),
            str(item["hazard"] or ""),
            str(item["action_owner"] or ""),
            str(item["action_due_on"] or ""),
            str(item["action_status"]),
        ]
        for item in audit["items"]
    ]
    return new_document(
        db,
        kind="yard_audit",
        title=f"Yard audit {audit['reference']}: {audit['yard_name']}",
        reference=str(audit["reference"]),
        party_name=str(audit["yard_name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Audit", audit["reference"]),
            ("Yard", audit["yard_name"]),
            ("Auditor", audit["auditor"]),
            ("Scheduled", audit["scheduled_on"]),
            ("Status", audit["status"]),
            ("Score (basis points)", score if score is not None else "n/a"),
        ),
        sections=[
            table_section(
                "Checklist",
                ["Area", "Check", "Severity", "Outcome", "Hazard", "Owner", "Due", "Action"],
                item_rows,
            )
        ],
        notes=notes_with(
            "Score is pass over pass plus fail in basis points; not-"
            "applicable items leave the denominator. Action verification"
            " is segregated from both completer and auditor."
        ),
    )


def portal_grant_document(db: Database, grant_id: int, *, issued_on: date | None = None) -> Row:
    """One portal access grant: contact, sections, window, access log."""
    as_of = issued_on or date.today()
    grant = get_grant(db, grant_id, as_of=as_of)
    log_rows = [
        [
            str(entry["recorded_on"]),
            str(entry["action"]),
            str(entry["outcome"]),
            str(entry["sections"]),
            str(entry["detail"]),
        ]
        for entry in grant["access_log"]
    ]
    return new_document(
        db,
        kind="portal_grant",
        title=f"Portal access grant {grant['reference']}: {grant['contact_name']}",
        reference=str(grant["reference"]),
        party_name=str(grant["customer_name"]),
        issued_on=issued_on,
        meta=meta_pairs(
            ("Grant", grant["reference"]),
            ("Customer", grant["customer_name"]),
            ("Contact", f"{grant['contact_name']} <{grant['contact_email']}>"),
            ("Sections", grant["sections"]),
            ("Valid from", grant["valid_from"]),
            ("Valid to", grant["valid_to"]),
            ("State", grant["state"]),
            ("Granted by", grant["granted_by"]),
        ),
        sections=[
            table_section(
                "Access log",
                ["Recorded", "Action", "Outcome", "Sections", "Detail"],
                log_rows,
            )
        ],
        notes=notes_with(
            "Access is record-only: this letter states what the contact"
            " may see in generated packs; nothing is sent or served."
            " Expired and revoked grants permit nothing."
        ),
    )
