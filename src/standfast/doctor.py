"""Doctor: deep consistency checks beyond the health report.

``health`` answers "is this database openable and at the right
schema". ``doctor`` answers "does the data still agree with
itself": stock pools that cannot exceed what the yard owns,
availability that cannot go negative, invoice and quote totals
that reconcile, references that were never left pending, audit
rows that name an actor, and saved designs whose stored result
still matches recomputing their spec. Each check reports a count
and a plain-language detail; problems make the exit code 1 (a
negative answer), an unusable database makes it 2.

Most checks are one counting query, so they are data: a spec table
of (name, SQL, ok detail, problem detail with ``{n}``). Adding a
check is one row. The three checks that are not a single query
(pending references across tables, foreign-key pragma, design
recomputation) stay as functions.
"""

from __future__ import annotations

import json
import sqlite3

from standfast.design_kinds import compute_design
from standfast.doctor_experiments import EXPERIMENT_SPECS
from standfast.doctor_finance import FINANCE_SPECS
from standfast.doctor_operations import OPERATIONS_SPECS
from standfast.errors import StandfastError
from standfast.health import health_check
from standfast.store import Database, Row, fetch_all, fetch_one

# (name, counting SQL returning one row with column n, ok, problem)
CheckSpec = tuple[str, str, str, str]

_SPECS_BEFORE_RECORDS: tuple[CheckSpec, ...] = (
    (
        "stock_pools_coherent",
        "SELECT COUNT(*) AS n FROM components WHERE stock_damaged + stock_lost "
        "+ stock_quarantined > stock_total OR stock_damaged < 0 "
        "OR stock_lost < 0 OR stock_quarantined < 0 OR stock_total < 0",
        "damaged + lost + quarantined never exceeds owned stock",
        "{n} component(s) with damaged + lost + quarantined exceeding owned stock",
    ),
    (
        "availability_non_negative",
        "SELECT COUNT(*) AS n FROM component_availability WHERE available < 0",
        "no component is committed beyond what the yard owns",
        "{n} component(s) with negative availability (over-committed)",
    ),
    (
        "located_within_owned",
        "SELECT COUNT(*) AS n FROM ( SELECT cl.component_id, SUM(cl.quantity) AS located, "
        "c.stock_total FROM component_locations cl JOIN components c ON c.id = "
        "cl.component_id GROUP BY cl.component_id HAVING located > c.stock_total)",
        "located stock never exceeds owned stock",
        "{n} component(s) located in yards beyond owned stock",
    ),
    (
        "invoice_totals_reconcile",
        "SELECT COUNT(*) AS n FROM invoices WHERE total_cents != subtotal_cents + tax_cents - "
        "deposit_applied_cents",
        "every invoice total is subtotal + tax - deposit",
        "{n} invoice(s) whose total does not reconcile",
    ),
    (
        "quote_totals_reconcile",
        "SELECT COUNT(*) AS n FROM quotes WHERE total_cents != subtotal_cents + tax_cents",
        "every quote total is subtotal + tax (deposit held on top)",
        "{n} quote(s) whose total does not reconcile",
    ),
    (
        "payments_within_invoice",
        "SELECT COUNT(*) AS n FROM ( SELECT i.id FROM invoices i JOIN payments p ON "
        "p.invoice_id = i.id GROUP BY i.id HAVING SUM(p.amount_cents) > i.total_cents AND "
        "i.total_cents >= 0)",
        "payments never exceed the invoiced total",
        "{n} invoice(s) paid beyond their total",
    ),
)

_SPECS_AFTER_DESIGNS: tuple[CheckSpec, ...] = (
    (
        "insurance_cover_current",
        "SELECT COUNT(DISTINCT p.kind) AS n FROM insurance_policies p WHERE p.status = "
        "'active' AND p.valid_to < date('now') AND NOT EXISTS (SELECT 1 FROM "
        "insurance_policies q WHERE q.kind = p.kind AND q.status = 'active' AND q.valid_from "
        "<= date('now') AND q.valid_to >= date('now'))",
        "no insurance kind has lapsed without a renewal in force",
        "{n} insurance kind(s) lapsed with no renewal in force",
    ),
    (
        "subcontractor_insurance_covers_work",
        "SELECT COUNT(*) AS n FROM subcontractor_work_orders w JOIN subcontractors s ON s.id "
        "= w.subcontractor_id WHERE w.status IN ('issued', 'in_progress') AND "
        "(s.insurance_expires_on IS NULL OR s.insurance_expires_on < w.scheduled_date)",
        "every open work order is covered by the firm's insurance",
        "{n} open work order(s) beyond the firm's insurance",
    ),
    (
        "deliveries_routed_once",
        "SELECT COUNT(*) AS n FROM ( SELECT s.delivery_id FROM route_stops s JOIN route_plans "
        "r ON r.id = s.route_plan_id WHERE r.status IN ('draft', 'confirmed') GROUP BY "
        "s.delivery_id HAVING COUNT(*) > 1)",
        "no delivery sits on two live routes",
        "{n} deliver(ies) on more than one live route",
    ),
    (
        "route_stops_on_plan_date",
        "SELECT COUNT(*) AS n FROM route_stops s JOIN route_plans r ON r.id = s.route_plan_id "
        "JOIN deliveries d ON d.id = s.delivery_id WHERE r.status IN ('draft', 'confirmed') "
        "AND d.scheduled_date != r.plan_date",
        "every live route stop is scheduled on the plan date",
        "{n} route stop(s) scheduled on a different date",
    ),
    (
        "route_sequences_contiguous",
        "SELECT COUNT(*) AS n FROM route_plans r WHERE r.status != 'cancelled' AND EXISTS ( "
        "SELECT 1 FROM route_stops s WHERE s.route_plan_id = r.id) AND (SELECT MAX(sequence) "
        "FROM route_stops WHERE route_plan_id = r.id) != (SELECT COUNT(*) FROM route_stops "
        "WHERE route_plan_id = r.id)",
        "route stop sequences run 1..n without gaps",
        "{n} route(s) with a gapped stop sequence",
    ),
    (
        "snags_on_hire_site",
        "SELECT COUNT(*) AS n FROM snags s JOIN hires h ON h.id = s.hire_id WHERE s.site_id "
        "!= h.site_id",
        "every snag sits on its hire's site",
        "{n} snag(s) recorded against the wrong site",
    ),
    (
        "inductions_do_not_overlap",
        "SELECT COUNT(*) AS n FROM site_inductions a JOIN site_inductions b ON b.site_id = "
        "a.site_id AND b.member_id = a.member_id AND b.id > a.id WHERE a.revoked_on IS NULL "
        "AND b.revoked_on IS NULL AND a.inducted_on <= b.expires_on AND b.inducted_on <= "
        "a.expires_on",
        "no member holds overlapping inductions for one site",
        "{n} overlapping induction pair(s)",
    ),
    (
        "fuel_odometers_monotonic",
        "SELECT COUNT(*) AS n FROM fuel_logs f WHERE EXISTS (SELECT 1 FROM fuel_logs g WHERE "
        "g.vehicle_id = f.vehicle_id AND g.id < f.id AND g.odometer_km > f.odometer_km)",
        "fuel-log odometers never run backwards",
        "{n} fuel log(s) below an earlier odometer reading",
    ),
    (
        "budget_allocations_within_100_percent",
        "SELECT COUNT(*) AS n FROM ( SELECT budget_id FROM budget_allocations GROUP BY "
        "budget_id HAVING SUM(allocation_bp) > 10000)",
        "no budget allocates more than 100% across yards",
        "{n} budget(s) allocated beyond 100%",
    ),
    (
        "budget_lines_within_period",
        "SELECT COUNT(*) AS n FROM budget_lines bl JOIN budgets b ON b.id = bl.budget_id "
        "WHERE bl.month < b.start_month OR bl.month > strftime('%Y-%m', b.start_month || "
        "'-01', '+' || (b.months - 1) || ' months')",
        "every budget line falls inside its budget period",
        "{n} budget line(s) outside the budget period",
    ),
    (
        "active_budgets_have_lines",
        "SELECT COUNT(*) AS n FROM budgets b WHERE b.status = 'active' AND NOT EXISTS (SELECT "
        "1 FROM budget_lines bl WHERE bl.budget_id = b.id)",
        "every active budget carries at least one line",
        "{n} active budget(s) without lines",
    ),
    (
        "tender_quotes_match_customer",
        "SELECT COUNT(*) AS n FROM tenders t JOIN quotes q ON q.id = t.converted_quote_id "
        "WHERE q.customer_id != t.customer_id",
        "every converted tender quote belongs to the tender customer",
        "{n} tender quote(s) for a different customer",
    ),
    (
        "active_kits_use_active_components",
        "SELECT COUNT(*) AS n FROM kit_items ki JOIN kits k ON k.id = ki.kit_id JOIN "
        "components c ON c.id = ki.component_id WHERE k.status = 'active' AND c.status != "
        "'active'",
        "no active kit contains a retired component",
        "{n} kit item(s) reference a retired component",
    ),
    (
        "active_kits_have_items",
        "SELECT COUNT(*) AS n FROM kits k WHERE k.status = 'active' AND NOT EXISTS (SELECT 1 "
        "FROM kit_items ki WHERE ki.kit_id = k.id)",
        "every active kit has at least one item",
        "{n} active kit(s) are empty",
    ),
    (
        "tagged_units_within_pool",
        "SELECT COUNT(*) AS n FROM ( SELECT c.id FROM components c JOIN tagged_units t ON "
        "t.component_id = c.id AND t.status NOT IN ('lost', 'retired') GROUP BY c.id HAVING "
        "COUNT(*) > c.stock_total - c.stock_lost)",
        "tagged units never exceed the pool they name",
        "{n} component(s) have more tags than pooled units",
    ),
    (
        "tagged_damaged_within_pool",
        "SELECT COUNT(*) AS n FROM ( SELECT c.id FROM components c JOIN tagged_units t ON "
        "t.component_id = c.id AND t.status = 'damaged' GROUP BY c.id HAVING COUNT(*) > "
        "c.stock_damaged)",
        "damaged tagged units never exceed the damaged pool",
        "{n} component(s) have more damaged tags than damaged stock",
    ),
    (
        "tagged_out_matches_hire_lines",
        "SELECT COUNT(*) AS n FROM tagged_units t WHERE t.status = 'on_hire' AND NOT EXISTS ( "
        "SELECT 1 FROM hire_lines hl WHERE hl.hire_id = t.hire_id AND hl.component_id = "
        "t.component_id)",
        "every unit scanned out matches a hire line",
        "{n} unit(s) scanned out without a hire line",
    ),
    (
        "credit_snapshots_sum_to_score",
        "SELECT COUNT(*) AS n FROM credit_score_snapshots WHERE score IS NOT NULL AND score "
        "!= timeliness_points + overdue_points + utilisation_points + tenure_points + "
        "volume_points",
        "every credit snapshot's components sum to its score",
        "{n} credit snapshot(s) do not sum to their score",
    ),
    (
        "hp_schedule_sums_to_payable",
        "SELECT COUNT(*) AS n FROM hp_agreements a WHERE a.total_payable_cents != "
        "COALESCE((SELECT SUM(amount_cents) FROM hp_schedule s WHERE s.agreement_id = a.id), "
        "0)",
        "every hire-purchase schedule sums to its total payable",
        "{n} hire-purchase agreement(s) whose schedule does not sum to the payable",
    ),
    (
        "hp_payments_within_schedule",
        "SELECT COUNT(*) AS n FROM ( SELECT a.id FROM hp_agreements a JOIN hp_payments p ON "
        "p.agreement_id = a.id AND p.kind = 'instalment' GROUP BY a.id HAVING "
        "SUM(p.amount_cents) > a.total_payable_cents)",
        "hire-purchase instalments never exceed the schedule",
        "{n} hire-purchase agreement(s) paid beyond the schedule",
    ),
    (
        "hp_committed_within_stock",
        "SELECT COUNT(*) AS n FROM component_availability WHERE hp_committed > stock_total - "
        "stock_damaged - stock_lost",
        "hire-purchase commitments never exceed serviceable stock",
        "{n} component(s) over-committed to hire-purchase",
    ),
    (
        "hazardous_waste_has_evidence",
        "SELECT COUNT(*) AS n FROM waste_consignments w JOIN waste_streams s ON s.id = "
        "w.stream_id WHERE s.hazardous = 1 AND w.status = 'recorded' AND (w.carrier_licence "
        "IS NULL OR w.transfer_note_ref IS NULL)",
        "every hazardous consignment carries licence and transfer note",
        "{n} hazardous consignment(s) missing licence or transfer note",
    ),
    (
        "intake_accepted_links_match_kind",
        "SELECT COUNT(*) AS n FROM intake_orders WHERE status = 'accepted' AND "
        "((kind = 'hire' AND (hire_id IS NULL OR quote_id IS NOT NULL)) OR "
        "(kind = 'quote' AND (quote_id IS NULL OR hire_id IS NOT NULL)))",
        "every accepted intake order links the record its kind created",
        "{n} accepted intake order(s) link the wrong record kind",
    ),
    (
        "intake_pending_not_stale",
        "SELECT COUNT(*) AS n FROM intake_orders WHERE status = 'pending' AND "
        "substr(created_at, 1, 10) < date('now', '-30 days')",
        "no intake order has waited over 30 days for a decision",
        "{n} intake order(s) pending over 30 days (undecided EDI orders)",
    ),
    (
        "kpi_snapshots_have_values",
        "SELECT COUNT(*) AS n FROM kpi_snapshots s WHERE NOT EXISTS "
        "(SELECT 1 FROM kpi_snapshot_values v WHERE v.snapshot_id = s.id)",
        "every KPI snapshot carries its values",
        "{n} KPI snapshot(s) without values",
    ),
    (
        "kpi_ratios_have_denominators",
        "SELECT COUNT(*) AS n FROM kpi_snapshot_values WHERE unit = 'bp' AND "
        "(denominator IS NULL OR (denominator = 0 AND value IS NOT NULL))",
        "every basis-point KPI states its denominator (None value at zero)",
        "{n} basis-point KPI value(s) without an honest denominator",
    ),
    (
        "report_definitions_versioned",
        "SELECT COUNT(*) AS n FROM report_definitions d WHERE d.version != "
        "COALESCE((SELECT MAX(h.version) FROM report_definition_history h "
        "WHERE h.definition_id = d.id), 0)",
        "every report definition version matches its history",
        "{n} report definition(s) whose version disagrees with history",
    ),
    (
        "webhook_events_not_stuck",
        "SELECT COUNT(*) AS n FROM webhook_events WHERE status = 'queued' "
        "AND created_at < strftime('%Y-%m-%dT%H:%M:%S', 'now', '-7 days')",
        "no webhook event has waited queued for over a week",
        "{n} webhook event(s) queued for over a week (dispatch not running?)",
    ),
    (
        "webhook_attempts_match_events",
        "SELECT COUNT(*) AS n FROM webhook_events e WHERE e.status = 'delivered' "
        "AND NOT EXISTS (SELECT 1 FROM webhook_attempts a WHERE a.event_id = e.id "
        "AND a.outcome = 'delivered')",
        "every delivered webhook event has a delivered attempt",
        "{n} delivered webhook event(s) without a delivered attempt",
    ),
    (
        "training_sessions_within_capacity",
        "SELECT COUNT(*) AS n FROM (SELECT s.id FROM training_sessions s "
        "JOIN training_bookings b ON b.session_id = s.id AND b.status IN ('booked', 'attended') "
        "GROUP BY s.id HAVING COUNT(*) > s.capacity)",
        "no training session is booked beyond capacity",
        "{n} training session(s) booked beyond capacity",
    ),
    (
        "training_attended_have_records",
        "SELECT COUNT(*) AS n FROM training_bookings WHERE status = 'attended' "
        "AND training_record_id IS NULL",
        "every attended booking wrote its training record",
        "{n} attended booking(s) without a training record",
    ),
    (
        "compliance_derived_sources_exist",
        "SELECT COUNT(*) AS n FROM compliance_obligations o"
        " WHERE o.source_type = 'derived' AND ("
        "  (o.entity_type = 'insurance_policy' AND NOT EXISTS"
        "    (SELECT 1 FROM insurance_policies p WHERE p.id = o.entity_id))"
        "  OR (o.entity_type = 'crew_certification' AND NOT EXISTS"
        "    (SELECT 1 FROM crew_certifications c WHERE c.id = o.entity_id))"
        "  OR (o.entity_type = 'maintenance_schedule' AND NOT EXISTS"
        "    (SELECT 1 FROM maintenance_schedules m WHERE m.id = o.entity_id))"
        "  OR (o.entity_type = 'driver_licence' AND NOT EXISTS"
        "    (SELECT 1 FROM driver_licences l WHERE l.id = o.entity_id))"
        "  OR (o.entity_type = 'inspection' AND NOT EXISTS"
        "    (SELECT 1 FROM inspections i WHERE i.id = o.entity_id)))",
        "every derived compliance obligation points at a real source",
        "{n} derived compliance obligation(s) whose source has vanished",
    ),
    (
        "compliance_recurrence_chain",
        "SELECT COUNT(*) AS n FROM compliance_obligations child"
        " JOIN compliance_obligations parent"
        "   ON parent.id = child.parent_obligation_id"
        " WHERE parent.status != 'completed' OR parent.kind != child.kind"
        " OR child.due_on <= parent.due_on",
        "every recurring obligation follows a completed parent of its kind",
        "{n} compliance obligation(s) with a broken recurrence chain",
    ),
    (
        "gate_movements_not_stale",
        "SELECT COUNT(*) AS n FROM gate_movements WHERE exited_at IS NULL AND entered_at < "
        "strftime('%Y-%m-%dT%H:%M', 'now', '-7 days')",
        "no gate movement has been open for over a week",
        "{n} gate movement(s) open for over a week (missed exit?)",
    ),
)


def _check(name: str, problems: int, ok_detail: str, problem_detail: str) -> Row:
    return {
        "name": name,
        "status": "ok" if problems == 0 else "problem",
        "problems": problems,
        "detail": ok_detail if problems == 0 else problem_detail,
    }


def _count(conn: sqlite3.Connection, sql: str) -> int:
    row = fetch_one(conn, sql)
    return int(row["n"]) if row else 0


def _run_specs(conn: sqlite3.Connection, specs: tuple[CheckSpec, ...]) -> list[Row]:
    checks = []
    for name, sql, ok, problem in specs:
        problems = _count(conn, sql)
        checks.append(_check(name, problems, ok, problem.format(n=problems)))
    return checks


def _record_checks(conn: sqlite3.Connection) -> list[Row]:
    pending = 0
    for table in (
        "hires",
        "quotes",
        "invoices",
        "designs",
        "deliveries",
        "jobs",
        "insurance_policies",
        "insurance_claims",
        "route_plans",
        "snags",
        "hp_agreements",
        "waste_consignments",
        "intake_batches",
        "journal_entries",
        "pay_runs",
        "erection_plans",
        "component_tests",
        "vehicle_inspections",
        "service_requests",
        "simulation_scenarios",
        "optimisation_runs",
        "checklist_inspections",
        "portal_packs",
        "scaffold_tags",
        "capacity_plans",
        "disputes",
        "weather_records",
        "disposal_lots",
        "quality_audits",
        "quality_audit_findings",
        "onboarding_cases",
    ):
        pending += _count(conn, f"SELECT COUNT(*) AS n FROM {table} WHERE reference = 'pending'")  # noqa: S608
    blank_actor = _count(conn, "SELECT COUNT(*) AS n FROM audit_log WHERE TRIM(actor) = ''")
    orphans = len(conn.execute("PRAGMA foreign_key_check").fetchall())
    return [
        _check(
            "references_assigned",
            pending,
            "no record was left with a pending reference",
            f"{pending} record(s) still carrying a pending reference",
        ),
        _check(
            "audit_actors_named",
            blank_actor,
            "every audit row names an actor",
            f"{blank_actor} audit row(s) with a blank actor",
        ),
        _check(
            "foreign_keys_intact",
            orphans,
            "no foreign-key violations",
            f"{orphans} foreign-key violation(s)",
        ),
    ]


def _design_checks(conn: sqlite3.Connection) -> list[Row]:
    mismatched = 0
    rows = fetch_all(conn, "SELECT kind, spec_json, result_json FROM designs")
    for row in rows:
        try:
            recomputed = compute_design(str(row["kind"]), json.loads(str(row["spec_json"])))
        except (StandfastError, ValueError):
            mismatched += 1
            continue
        stored = json.loads(str(row["result_json"]))
        if recomputed.total_components != stored.get("total_components"):
            mismatched += 1
    return [
        _check(
            "designs_recompute",
            mismatched,
            "every saved design still recomputes to its stored result",
            f"{mismatched} saved design(s) no longer recompute to the stored result",
        )
    ]


def doctor_report(db: Database) -> Row:
    """Run every deep check; ``exit_code`` 0 clean, 1 problems, 2 unusable."""
    health = health_check(db)
    if health["status"] != "ok":
        return {
            "status": "error",
            "exit_code": 2,
            "health": health,
            "checks": [],
            "problems": 0,
        }
    try:
        with db.read() as conn:
            checks = [
                *_run_specs(conn, _SPECS_BEFORE_RECORDS),
                *_record_checks(conn),
                *_design_checks(conn),
                *_run_specs(conn, _SPECS_AFTER_DESIGNS),
                *_run_specs(conn, FINANCE_SPECS),
                *_run_specs(conn, OPERATIONS_SPECS),
                *_run_specs(conn, EXPERIMENT_SPECS),
            ]
    except sqlite3.Error as exc:
        return {
            "status": "error",
            "exit_code": 2,
            "health": health,
            "detail": str(exc),
            "checks": [],
            "problems": 0,
        }
    problems = sum(int(check["problems"]) for check in checks)
    return {
        "status": "ok" if problems == 0 else "problems",
        "exit_code": 0 if problems == 0 else 1,
        "health": health,
        "checks": checks,
        "problems": problems,
    }
