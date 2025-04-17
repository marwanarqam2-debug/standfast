"""The closed JSON-RPC method registry.

Method name -> (handler, mutating, allowed params, summary),
declared with bind_method so the allowed-params tuple is derived
from the binding instead of repeated beside a lambda. Anything
with real logic belongs in the service, not here. Split from
:mod:`standfast.api` so dispatch stays transport-only.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from standfast.analytics.metrics import collect_metrics
from standfast.api_methods_round25 import ROUND25_METHODS
from standfast.api_methods_round26 import ROUND26_METHODS
from standfast.api_methods_round27 import ROUND27_METHODS
from standfast.api_params import Params, bind_method
from standfast.audit_analytics import (
    actor_activity,
    audit_summary,
    dormant_report,
    segregation_report,
)
from standfast.components import get_component, list_components
from standfast.fleet_reports import defect_report, licence_report
from standfast.health import health_check
from standfast.hires import create_hire, get_hire, list_hires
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
m = bind_method

METHODS: dict[str, tuple[Handler, bool, tuple[str, ...], str]] = {
    "health.get": m(health_check, "database health and schema version"),
    "metrics.get": m(
        collect_metrics, "operational metrics snapshot", params=(("as_of", "opt_date"),)
    ),
    "availability.list": m(
        list_components,
        "component availability by category",
        params=(("category", "opt_str"),),
    ),
    "availability.get": m(
        get_component, "one component's availability", params=(("!sku", "req_str"),)
    ),
    "hires.list": m(
        list_hires,
        "list hires",
        params=(("status", "opt_str"), ("customer_id", "opt_int")),
    ),
    "hires.get": m(get_hire, "one hire with lines", params=(("!id", "req_int"),)),
    "hires.create": m(
        create_hire,
        "create a draft hire",
        mutating=True,
        actor=True,
        params=(
            ("customer_id", "req_int"),
            ("start_date", "req_date"),
            ("expected_end_date", "req_date"),
            ("site_id", "opt_int"),
            ("deposit_cents", "int_or:0"),
            ("notes", "opt_str"),
        ),
    ),
    "quotes.list": m(
        list_quotes,
        "list quotes",
        params=(("status", "opt_str"), ("customer_id", "opt_int")),
    ),
    "quotes.get": m(get_quote, "one quote with lines", params=(("!id", "req_int"),)),
    "quotes.create": m(
        create_quote,
        "create a draft quote",
        mutating=True,
        actor=True,
        params=(
            ("customer_id", "req_int"),
            ("valid_until", "req_date"),
            ("hire_start_date", "req_date"),
            ("hire_end_date", "req_date"),
            ("site_id", "opt_int"),
            ("deposit_cents", "int_or:0"),
            ("tax_rate_basis_points", "int_or:0"),
            ("notes", "opt_str"),
        ),
    ),
    "invoices.list": m(
        list_invoices,
        "list invoices",
        params=(
            ("customer_id", "opt_int"),
            ("status", "opt_str"),
            ("as_of", "opt_date"),
        ),
    ),
    "invoices.get": m(
        get_invoice,
        "one invoice with lines/payments",
        params=(("!id", "req_int"), ("as_of", "opt_date")),
    ),
    "webhooks.subscriptions": m(
        list_subscriptions, "webhook subscriptions", params=(("status", "opt_str"),)
    ),
    "webhooks.events": m(
        list_events,
        "webhook outbox events, newest first",
        params=(
            ("status", "opt_str"),
            ("subscription_id", "opt_int"),
            ("limit", "int_or:100"),
        ),
    ),
    "webhooks.delivery": m(
        delivery_report,
        "webhook delivery health and dead letters",
        params=(("as_of", "opt_date"),),
    ),
    "training.sessions": m(
        list_sessions,
        "training sessions with places left",
        params=(
            ("status", "opt_str"),
            ("course_code", "opt_str"),
            ("from_date", "opt_date"),
            ("to_date", "opt_date"),
        ),
    ),
    "webhooks.sync": m(
        sync_webhooks, "queue events from new audit rows", mutating=True, actor=True
    ),
    "training.book": m(
        book_member,
        "book a member onto a session (waitlists when full)",
        mutating=True,
        actor=True,
        params=(("session_id", "req_int"), ("member_id", "req_int")),
    ),
    "requests.list": m(
        list_requests,
        "list customer service requests",
        params=(
            ("status", "opt_str"),
            ("kind", "opt_str"),
            ("customer_id", "opt_int"),
            ("as_of", "opt_date"),
        ),
    ),
    "requests.get": m(
        get_request,
        "one service request with SLA state",
        params=(("!id", "req_int"), ("as_of", "opt_date")),
    ),
    "testing.due": m(
        due_report,
        "component test due states by regime",
        params=(("as_of", "opt_date"), ("sku", "opt_str")),
    ),
    "testing.overdue": m(
        overdue_report,
        "never-tested and overdue component tests",
        params=(("as_of", "opt_date"),),
    ),
    "fleet.defects": m(
        defect_report,
        "open vehicle defects by severity and age",
        params=(("as_of", "opt_date"),),
    ),
    "fleet.licences": m(
        licence_report,
        "driver licence states and gaps",
        params=(("as_of", "opt_date"),),
    ),
    "requests.create": m(
        create_request,
        "record a customer service request",
        mutating=True,
        actor=True,
        params=(
            ("customer_id", "req_int"),
            ("kind", "req_str"),
            ("title", "req_str"),
            ("hire_id", "opt_int"),
            ("site_id", "opt_int"),
            ("priority", "str_or:normal"),
            ("description", "opt_str"),
            ("requested_on", "opt_date"),
            ("requested_by", "opt_str"),
            ("sla_days", "opt_int"),
            ("extend_to_date", "opt_date"),
        ),
    ),
    "requests.convert": m(
        convert_request,
        "convert a request to a job or hire extension",
        mutating=True,
        actor=True,
        params=(
            ("id", "req_int:request_id"),
            ("scheduled_date", "opt_date"),
            ("start_time", "str_or:08:00"),
            ("end_time", "str_or:10:00"),
            ("crew_id", "opt_int"),
            ("vehicle_id", "opt_int"),
            ("job_kind", "opt_str"),
        ),
    ),
    "simulation.list": m(
        list_scenarios, "what-if simulation scenarios", params=(("status", "opt_str"),)
    ),
    "simulation.get": m(
        get_scenario, "one scenario with purchases and runs", params=(("!id", "req_int"),)
    ),
    "simulation.runs": m(
        list_runs,
        "stored simulation runs",
        params=(("scenario_id", "opt_int"),),
    ),
    "simulation.run": m(
        run_scenario,
        "run and store a labelled projection",
        mutating=True,
        actor=True,
        params=(("id", "req_int:scenario_id"), ("as_of", "req_date")),
    ),
    "simulation.compare": m(
        compare_runs,
        "headline deltas between two stored runs",
        params=(("run_id", "req_int"), ("other_run_id", "req_int")),
    ),
    "audit.summary": m(audit_summary, "headline audit numbers", params=(("as_of", "req_date"),)),
    "audit.actors": m(
        actor_activity,
        "mutations per actor",
        params=(("since", "opt_date"), ("until", "opt_date")),
    ),
    "audit.segregation": m(segregation_report, "same actor on both sides of a segregated pair"),
    "audit.dormant": m(
        dormant_report,
        "actors, customers and components gone quiet",
        params=(("as_of", "req_date"), ("days", "opt_int_or:90")),
    ),
    "training.matrix": m(
        training_matrix,
        "member x required-card training matrix",
        params=(
            ("as_of", "opt_date"),
            ("warning_days", "opt_int"),
            ("crew_id", "opt_int"),
        ),
    ),
    **ROUND25_METHODS,
    **ROUND26_METHODS,
    **ROUND27_METHODS,
}
