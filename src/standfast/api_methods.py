"""The closed JSON-RPC method registry.

Method name -> (handler, mutating, allowed params, summary),
declared with bind_service so params, optionality and mutation
are inferred from the service signature instead of repeated. Anything
with real logic belongs in the service, not here. Split from
:mod:`standfast.api` so dispatch stays transport-only."""

from __future__ import annotations

from standfast.analytics.metrics import collect_metrics
from standfast.api_methods_round25 import ROUND25_METHODS
from standfast.api_methods_round26 import ROUND26_METHODS
from standfast.api_methods_round27 import ROUND27_METHODS
from standfast.api_methods_round28 import ROUND28_METHODS
from standfast.api_methods_round29 import ROUND29_METHODS
from standfast.api_methods_round30 import ROUND30_METHODS
from standfast.api_params import MethodTable, bind_service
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
from standfast.testing_reports import due_report, overdue_report
from standfast.training_bookings import book_member
from standfast.training_courses import list_sessions
from standfast.training_matrix import training_matrix
from standfast.webhook_reports import delivery_report
from standfast.webhook_sync import list_events, sync_webhooks
from standfast.webhooks import list_subscriptions

m = bind_service

METHODS: MethodTable = {
    "health.get": m(health_check, "database health and schema version"),
    "metrics.get": m(collect_metrics, "operational metrics snapshot"),
    "availability.list": m(list_components, "component availability by category"),
    "availability.get": m(get_component, "one component's availability"),
    "hires.list": m(list_hires, "list hires"),
    "hires.get": m(get_hire, "one hire with lines", rename={"hire_id": "id"}),
    "hires.create": m(create_hire, "create a draft hire", exclude=("contract_id", "design_id")),
    "quotes.list": m(list_quotes, "list quotes"),
    "quotes.get": m(get_quote, "one quote with lines", rename={"quote_id": "id"}),
    "quotes.create": m(
        create_quote, "create a draft quote", exclude=("design", "contract_id", "design_id")
    ),
    "invoices.list": m(list_invoices, "list invoices"),
    "invoices.get": m(get_invoice, "one invoice with lines/payments", rename={"invoice_id": "id"}),
    "webhooks.subscriptions": m(list_subscriptions, "webhook subscriptions"),
    "webhooks.events": m(list_events, "webhook outbox events, newest first"),
    "webhooks.delivery": m(delivery_report, "webhook delivery health and dead letters"),
    "training.sessions": m(list_sessions, "training sessions with places left"),
    "webhooks.sync": m(sync_webhooks, "queue events from new audit rows"),
    "training.book": m(
        book_member, "book a member onto a session (waitlists when full)", exclude=("today",)
    ),
    "requests.list": m(list_requests, "list customer service requests"),
    "requests.get": m(
        get_request, "one service request with SLA state", rename={"request_id": "id"}
    ),
    "testing.due": m(due_report, "component test due states by regime"),
    "testing.overdue": m(overdue_report, "never-tested and overdue component tests"),
    "fleet.defects": m(defect_report, "open vehicle defects by severity and age"),
    "fleet.licences": m(licence_report, "driver licence states and gaps"),
    "requests.create": m(create_request, "record a customer service request"),
    "requests.convert": m(
        convert_request, "convert a request to a job or hire extension", rename={"request_id": "id"}
    ),
    "simulation.list": m(list_scenarios, "what-if simulation scenarios"),
    "simulation.get": m(
        get_scenario, "one scenario with purchases and runs", rename={"scenario_id": "id"}
    ),
    "simulation.runs": m(list_runs, "stored simulation runs"),
    "simulation.run": m(
        run_scenario, "run and store a labelled projection", rename={"scenario_id": "id"}
    ),
    "simulation.compare": m(compare_runs, "headline deltas between two stored runs"),
    "audit.summary": m(audit_summary, "headline audit numbers"),
    "audit.actors": m(actor_activity, "mutations per actor"),
    "audit.segregation": m(segregation_report, "same actor on both sides of a segregated pair"),
    "audit.dormant": m(dormant_report, "actors, customers and components gone quiet"),
    "training.matrix": m(training_matrix, "member x required-card training matrix"),
    **ROUND25_METHODS,
    **ROUND26_METHODS,
    **ROUND27_METHODS,
    **ROUND28_METHODS,
    **ROUND29_METHODS,
    **ROUND30_METHODS,
}
