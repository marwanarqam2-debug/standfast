"""The closed JSON-RPC method registry.

Method name -> (handler, mutating, allowed params, summary).
Handlers are one-line adapters onto the domain services; anything
with real logic belongs in the service, not here. Split from
:mod:`standfast.api` so the dispatch module stays transport-only
and under the size cap.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from standfast.analytics.metrics import collect_metrics
from standfast.api_params import (
    Params,
)
from standfast.audit_analytics import (
    actor_activity,
    audit_summary,
    dormant_report,
    segregation_report,
)
from standfast.checklist_reports import trend_by_item
from standfast.checklists import get_checklist, list_checklists, list_templates
from standfast.components import get_component, list_components
from standfast.fleet_reports import defect_report, licence_report
from standfast.health import health_check
from standfast.hires import create_hire, get_hire, list_hires
from standfast.optimisation import apply_run, get_run, run_optimisation
from standfast.optimisation import list_runs as list_optimisation_runs
from standfast.optimisation_reports import run_summary
from standfast.portal_packs import due_packs, generate_pack, get_pack, list_packs
from standfast.quotes import create_quote, get_quote, list_quotes
from standfast.receivables import get_invoice, list_invoices
from standfast.requests import convert_request, create_request, get_request, list_requests
from standfast.simulation import (
    compare_runs,
    get_scenario,
    list_runs,
    list_scenarios,
    run_scenario,
)
from standfast.store import Database
from standfast.testing_reports import due_report, overdue_report
from standfast.training_bookings import book_member
from standfast.training_courses import list_sessions
from standfast.training_matrix import training_matrix
from standfast.webhook_reports import delivery_report
from standfast.webhook_sync import list_events, sync_webhooks
from standfast.webhooks import list_subscriptions

Handler = Callable[[Database, Params, str], Any]


# method -> (handler, mutating, allowed params, summary). Handlers
# are one-line adapters onto the domain services; anything with
# real logic belongs in the service, not here.
METHODS: dict[str, tuple[Handler, bool, tuple[str, ...], str]] = {
    "health.get": (
        lambda db, params, actor: health_check(db),
        False,
        (),
        "database health and schema version",
    ),
    "metrics.get": (
        lambda db, params, actor: collect_metrics(db, as_of=params.optional_date("as_of")),
        False,
        ("as_of",),
        "operational metrics snapshot",
    ),
    "availability.list": (
        lambda db, params, actor: list_components(db, category=params.optional_str("category")),
        False,
        ("category",),
        "component availability by category",
    ),
    "availability.get": (
        lambda db, params, actor: get_component(db, params.require_str("sku")),
        False,
        ("sku",),
        "one component's availability",
    ),
    "hires.list": (
        lambda db, params, actor: list_hires(
            db,
            status=params.optional_str("status"),
            customer_id=params.optional_int("customer_id"),
        ),
        False,
        ("status", "customer_id"),
        "list hires",
    ),
    "hires.get": (
        lambda db, params, actor: get_hire(db, params.require_int("id")),
        False,
        ("id",),
        "one hire with lines",
    ),
    "hires.create": (
        lambda db, params, actor: create_hire(
            db,
            actor=actor,
            customer_id=params.require_int("customer_id"),
            start_date=params.require_date("start_date"),
            expected_end_date=params.require_date("expected_end_date"),
            site_id=params.optional_int("site_id"),
            deposit_cents=params.int_or("deposit_cents", 0),
            notes=params.optional_str("notes"),
        ),
        True,
        ("customer_id", "start_date", "expected_end_date", "site_id", "deposit_cents", "notes"),
        "create a draft hire",
    ),
    "quotes.list": (
        lambda db, params, actor: list_quotes(
            db,
            status=params.optional_str("status"),
            customer_id=params.optional_int("customer_id"),
        ),
        False,
        ("status", "customer_id"),
        "list quotes",
    ),
    "quotes.get": (
        lambda db, params, actor: get_quote(db, params.require_int("id")),
        False,
        ("id",),
        "one quote with lines",
    ),
    "quotes.create": (
        lambda db, params, actor: create_quote(
            db,
            actor=actor,
            customer_id=params.require_int("customer_id"),
            valid_until=params.require_date("valid_until"),
            hire_start_date=params.require_date("hire_start_date"),
            hire_end_date=params.require_date("hire_end_date"),
            site_id=params.optional_int("site_id"),
            deposit_cents=params.int_or("deposit_cents", 0),
            tax_rate_basis_points=params.int_or("tax_rate_basis_points", 0),
            notes=params.optional_str("notes"),
        ),
        True,
        (
            "customer_id",
            "valid_until",
            "hire_start_date",
            "hire_end_date",
            "site_id",
            "deposit_cents",
            "tax_rate_basis_points",
            "notes",
        ),
        "create a draft quote",
    ),
    "invoices.list": (
        lambda db, params, actor: list_invoices(
            db,
            customer_id=params.optional_int("customer_id"),
            status=params.optional_str("status"),
            as_of=params.optional_date("as_of"),
        ),
        False,
        ("customer_id", "status", "as_of"),
        "list invoices",
    ),
    "invoices.get": (
        lambda db, params, actor: get_invoice(
            db, params.require_int("id"), as_of=params.optional_date("as_of")
        ),
        False,
        ("id", "as_of"),
        "one invoice with lines/payments",
    ),
    "webhooks.subscriptions": (
        lambda db, params, actor: list_subscriptions(db, status=params.optional_str("status")),
        False,
        ("status",),
        "webhook subscriptions",
    ),
    "webhooks.events": (
        lambda db, params, actor: list_events(
            db,
            status=params.optional_str("status"),
            subscription_id=params.optional_int("subscription_id"),
            limit=params.int_or("limit", 100),
        ),
        False,
        ("status", "subscription_id", "limit"),
        "webhook outbox events, newest first",
    ),
    "webhooks.delivery": (
        lambda db, params, actor: delivery_report(db, as_of=params.optional_date("as_of")),
        False,
        ("as_of",),
        "webhook delivery health and dead letters",
    ),
    "training.sessions": (
        lambda db, params, actor: list_sessions(
            db,
            status=params.optional_str("status"),
            course_code=params.optional_str("course_code"),
            from_date=params.optional_date("from_date"),
            to_date=params.optional_date("to_date"),
        ),
        False,
        ("status", "course_code", "from_date", "to_date"),
        "training sessions with places left",
    ),
    "webhooks.sync": (
        lambda db, params, actor: sync_webhooks(db, actor=actor),
        True,
        (),
        "queue events from new audit rows",
    ),
    "training.book": (
        lambda db, params, actor: book_member(
            db,
            actor=actor,
            session_id=params.require_int("session_id"),
            member_id=params.require_int("member_id"),
        ),
        True,
        ("session_id", "member_id"),
        "book a member onto a session (waitlists when full)",
    ),
    "requests.list": (
        lambda db, params, actor: list_requests(
            db,
            status=params.optional_str("status"),
            kind=params.optional_str("kind"),
            customer_id=params.optional_int("customer_id"),
            as_of=params.optional_date("as_of"),
        ),
        False,
        ("status", "kind", "customer_id", "as_of"),
        "list customer service requests",
    ),
    "requests.get": (
        lambda db, params, actor: get_request(
            db, params.require_int("id"), as_of=params.optional_date("as_of")
        ),
        False,
        ("id", "as_of"),
        "one service request with SLA state",
    ),
    "testing.due": (
        lambda db, params, actor: due_report(
            db, as_of=params.optional_date("as_of"), sku=params.optional_str("sku")
        ),
        False,
        ("as_of", "sku"),
        "component test due states by regime",
    ),
    "testing.overdue": (
        lambda db, params, actor: overdue_report(db, as_of=params.optional_date("as_of")),
        False,
        ("as_of",),
        "never-tested and overdue component tests",
    ),
    "fleet.defects": (
        lambda db, params, actor: defect_report(db, as_of=params.optional_date("as_of")),
        False,
        ("as_of",),
        "open vehicle defects by severity and age",
    ),
    "fleet.licences": (
        lambda db, params, actor: licence_report(db, as_of=params.optional_date("as_of")),
        False,
        ("as_of",),
        "driver licence states and gaps",
    ),
    "requests.create": (
        lambda db, params, actor: create_request(
            db,
            actor=actor,
            customer_id=params.require_int("customer_id"),
            kind=params.require_str("kind"),
            title=params.require_str("title"),
            hire_id=params.optional_int("hire_id"),
            site_id=params.optional_int("site_id"),
            priority=params.optional_str("priority") or "normal",
            description=params.optional_str("description"),
            requested_on=params.optional_date("requested_on"),
            requested_by=params.optional_str("requested_by"),
            sla_days=params.optional_int("sla_days"),
            extend_to_date=params.optional_date("extend_to_date"),
        ),
        True,
        (
            "customer_id",
            "kind",
            "title",
            "hire_id",
            "site_id",
            "priority",
            "description",
            "requested_on",
            "requested_by",
            "sla_days",
            "extend_to_date",
        ),
        "record a customer service request",
    ),
    "requests.convert": (
        lambda db, params, actor: convert_request(
            db,
            actor=actor,
            request_id=params.require_int("id"),
            scheduled_date=params.optional_date("scheduled_date"),
            start_time=params.optional_str("start_time") or "08:00",
            end_time=params.optional_str("end_time") or "10:00",
            crew_id=params.optional_int("crew_id"),
            vehicle_id=params.optional_int("vehicle_id"),
            job_kind=params.optional_str("job_kind"),
        ),
        True,
        ("id", "scheduled_date", "start_time", "end_time", "crew_id", "vehicle_id", "job_kind"),
        "convert a request to a job or hire extension",
    ),
    "simulation.list": (
        lambda db, params, actor: list_scenarios(db, status=params.optional_str("status")),
        False,
        ("status",),
        "what-if simulation scenarios",
    ),
    "simulation.get": (
        lambda db, params, actor: get_scenario(db, params.require_int("id")),
        False,
        ("id",),
        "one scenario with purchases and runs",
    ),
    "simulation.runs": (
        lambda db, params, actor: list_runs(db, scenario_id=params.optional_int("scenario_id")),
        False,
        ("scenario_id",),
        "stored simulation runs",
    ),
    "simulation.run": (
        lambda db, params, actor: run_scenario(
            db,
            actor=actor,
            scenario_id=params.require_int("id"),
            as_of=params.require_date("as_of"),
        ),
        True,
        ("id", "as_of"),
        "run and store a labelled projection",
    ),
    "simulation.compare": (
        lambda db, params, actor: compare_runs(
            db,
            run_id=params.require_int("run_id"),
            other_run_id=params.require_int("other_run_id"),
        ),
        False,
        ("run_id", "other_run_id"),
        "headline deltas between two stored runs",
    ),
    "audit.summary": (
        lambda db, params, actor: audit_summary(db, as_of=params.require_date("as_of")),
        False,
        ("as_of",),
        "headline audit numbers",
    ),
    "audit.actors": (
        lambda db, params, actor: actor_activity(
            db, since=params.optional_date("since"), until=params.optional_date("until")
        ),
        False,
        ("since", "until"),
        "mutations per actor",
    ),
    "audit.segregation": (
        lambda db, params, actor: segregation_report(db),
        False,
        (),
        "same actor on both sides of a segregated pair",
    ),
    "audit.dormant": (
        lambda db, params, actor: dormant_report(
            db,
            as_of=params.require_date("as_of"),
            days=params.optional_int("days") or 90,
        ),
        False,
        ("as_of", "days"),
        "actors, customers and components gone quiet",
    ),
    "training.matrix": (
        lambda db, params, actor: training_matrix(
            db,
            as_of=params.optional_date("as_of"),
            warning_days=params.optional_int("warning_days"),
            crew_id=params.optional_int("crew_id"),
        ),
        False,
        ("as_of", "warning_days", "crew_id"),
        "member x required-card training matrix",
    ),
    "optimisation.list": (
        lambda db, params, actor: list_optimisation_runs(db, status=params.optional_str("status")),
        False,
        ("status",),
        "stock optimisation runs",
    ),
    "optimisation.get": (
        lambda db, params, actor: get_run(db, params.require_int("id")),
        False,
        ("id",),
        "one optimisation run with component lines",
    ),
    "optimisation.summary": (
        lambda db, params, actor: run_summary(db, params.require_int("id")),
        False,
        ("id",),
        "optimisation headline numbers",
    ),
    "optimisation.run": (
        lambda db, params, actor: run_optimisation(
            db,
            actor=actor,
            as_of=params.require_date("as_of"),
            service_level_bp=params.optional_int("service_level_bp") or 9500,
        ),
        True,
        ("as_of", "service_level_bp"),
        "compute a safety-stock optimisation run",
    ),
    "optimisation.apply": (
        lambda db, params, actor: apply_run(db, actor=actor, run_id=params.require_int("id")),
        True,
        ("id",),
        "create draft purchase orders from a run",
    ),
    "checklist.templates": (
        lambda db, params, actor: list_templates(db, status=params.optional_str("status")),
        False,
        ("status",),
        "inspection checklist templates",
    ),
    "checklist.list": (
        lambda db, params, actor: list_checklists(
            db,
            status=params.optional_str("status"),
            hire_id=params.optional_int("hire_id"),
        ),
        False,
        ("status", "hire_id"),
        "checklist inspections",
    ),
    "checklist.get": (
        lambda db, params, actor: get_checklist(db, params.require_int("id")),
        False,
        ("id",),
        "one checklist with per-item results",
    ),
    "checklist.trend": (
        lambda db, params, actor: trend_by_item(db, since=params.optional_date("since")),
        False,
        ("since",),
        "failure rate per checklist item",
    ),
    "portal.list": (
        lambda db, params, actor: list_packs(
            db,
            status=params.optional_str("status"),
            customer_id=params.optional_int("customer_id"),
        ),
        False,
        ("status", "customer_id"),
        "customer portal packs",
    ),
    "portal.get": (
        lambda db, params, actor: get_pack(db, params.require_int("id")),
        False,
        ("id",),
        "one portal pack with generation log",
    ),
    "portal.due": (
        lambda db, params, actor: due_packs(db, as_of=params.require_date("as_of")),
        False,
        ("as_of",),
        "portal packs due",
    ),
    "portal.generate": (
        lambda db, params, actor: generate_pack(
            db,
            actor=actor,
            pack_id=params.require_int("id"),
            generated_on=params.require_date("generated_on"),
        ),
        True,
        ("id", "generated_on"),
        "generate a portal pack (record only, never sent)",
    ),
}
