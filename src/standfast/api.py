"""The local JSON-RPC API surface over the domain services.

One dispatch function, no framework: a request is a JSON-RPC 2.0
object naming a method from the closed registry below and a params
object validated field by field (unknown fields refused, booleans
are not integers, dates must be ISO). Every request needs the
bearer token and an actor header -- the actor lands in the audit
trail exactly as a CLI mutation would, because the handlers call
the same domain services. Domain errors keep their stable codes
in ``error.data``; the numeric JSON-RPC code and HTTP status are
transport detail.

The HTTP shell lives in :mod:`standfast.api_server`; this module
is transport-free so method behaviour is testable in-process.
"""

from __future__ import annotations

import hmac
from collections.abc import Callable
from datetime import date
from typing import Any

from standfast.analytics.metrics import collect_metrics
from standfast.components import get_component, list_components
from standfast.errors import (
    ConflictError,
    DatabaseError,
    NotFoundError,
    StandfastError,
    StateError,
    ValidationError,
)
from standfast.fleet_reports import defect_report, licence_report
from standfast.health import health_check
from standfast.hires import create_hire, get_hire, list_hires
from standfast.quotes import create_quote, get_quote, list_quotes
from standfast.receivables import get_invoice, list_invoices
from standfast.requests import convert_request, create_request, get_request, list_requests
from standfast.store import Database, Row
from standfast.testing_reports import due_report, overdue_report
from standfast.training_bookings import book_member
from standfast.training_courses import list_sessions
from standfast.training_matrix import training_matrix
from standfast.validate import parse_date, require_actor
from standfast.webhook_reports import delivery_report
from standfast.webhook_sync import list_events, sync_webhooks
from standfast.webhooks import list_subscriptions

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
UNAUTHORIZED = -32001
DOMAIN_ERROR = -32002


class ApiError(Exception):
    """Transport-level failure with a JSON-RPC code and HTTP status."""

    def __init__(
        self,
        message: str,
        *,
        rpc_code: int,
        http_status: int,
        code: str,
        exit_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.rpc_code = rpc_code
        self.http_status = http_status
        self.code = code
        self.exit_code = exit_code


def _invalid_params(message: str, code: str = "invalid_params") -> ApiError:
    return ApiError(message, rpc_code=INVALID_PARAMS, http_status=400, code=code)


class Params:
    """Typed access to one params object; unknown fields refused."""

    def __init__(self, raw: Any, allowed: tuple[str, ...]) -> None:
        if raw is None:
            raw = {}
        if not isinstance(raw, dict):
            raise _invalid_params("params must be an object")
        unknown = sorted(set(raw) - set(allowed))
        if unknown:
            raise _invalid_params(f"unknown param(s): {', '.join(unknown)}", code="unknown_param")
        self._raw: dict[str, Any] = raw

    def _value(self, name: str) -> Any:
        return self._raw.get(name)

    def require_int(self, name: str) -> int:
        value = self._value(name)
        if isinstance(value, bool) or not isinstance(value, int):
            raise _invalid_params(f"param {name} must be an integer")
        return value

    def optional_int(self, name: str) -> int | None:
        if self._value(name) is None:
            return None
        return self.require_int(name)

    def int_or(self, name: str, default: int) -> int:
        value = self.optional_int(name)
        return default if value is None else value

    def require_str(self, name: str) -> str:
        value = self._value(name)
        if not isinstance(value, str) or not value.strip():
            raise _invalid_params(f"param {name} must be a non-blank string")
        return value

    def optional_str(self, name: str) -> str | None:
        if self._value(name) is None:
            return None
        return self.require_str(name)

    def require_date(self, name: str) -> date:
        value = self.require_str(name)
        try:
            return parse_date(value, field=name)
        except ValidationError as exc:
            raise _invalid_params(exc.message, code=exc.code) from None

    def optional_date(self, name: str) -> date | None:
        if self._value(name) is None:
            return None
        return self.require_date(name)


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
}


def list_methods() -> list[Row]:
    return [
        {"method": name, "mutating": mutating, "params": list(allowed), "summary": summary}
        for name, (_, mutating, allowed, summary) in sorted(METHODS.items())
    ]


def _domain_api_error(exc: StandfastError) -> ApiError:
    if isinstance(exc, NotFoundError):
        status = 404
    elif isinstance(exc, (ConflictError, StateError)):
        status = 409
    elif isinstance(exc, DatabaseError):
        status = 503
    else:
        status = 400
    return ApiError(
        exc.message,
        rpc_code=DOMAIN_ERROR,
        http_status=status,
        code=exc.code,
        exit_code=exc.exit_code,
    )


def dispatch_rpc(
    db: Database,
    request: Any,
    *,
    token: str,
    provided_token: str | None,
    actor: str | None,
) -> tuple[int, Row]:
    """Run one JSON-RPC request; returns (http_status, envelope)."""
    request_id: Any = request.get("id") if isinstance(request, dict) else None
    try:
        if not provided_token or not hmac.compare_digest(provided_token, token):
            raise ApiError(
                "missing or incorrect bearer token",
                rpc_code=UNAUTHORIZED,
                http_status=401,
                code="unauthorized",
            )
        try:
            clean_actor = require_actor(actor)
        except ValidationError as exc:
            raise ApiError(
                "an actor header is required for every API request",
                rpc_code=UNAUTHORIZED,
                http_status=401,
                code=exc.code,
            ) from None
        if not isinstance(request, dict):
            raise ApiError(
                "request must be a JSON-RPC object (batches are not supported)",
                rpc_code=INVALID_REQUEST,
                http_status=400,
                code="invalid_request",
            )
        if request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
            raise ApiError(
                'request must carry "jsonrpc": "2.0" and a method name',
                rpc_code=INVALID_REQUEST,
                http_status=400,
                code="invalid_request",
            )
        method = str(request["method"])
        entry = METHODS.get(method)
        if entry is None:
            raise ApiError(
                f"unknown method {method!r}; see api methods",
                rpc_code=METHOD_NOT_FOUND,
                http_status=404,
                code="method_not_found",
            )
        handler, _mutating, allowed, _summary = entry
        params = Params(request.get("params"), allowed)
        try:
            result = handler(db, params, clean_actor)
        except StandfastError as exc:
            raise _domain_api_error(exc) from None
        return 200, {"jsonrpc": "2.0", "id": request_id, "result": result}
    except ApiError as exc:
        data: Row = {"code": exc.code}
        if exc.exit_code is not None:
            data["exit_code"] = exc.exit_code
        return exc.http_status, {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": exc.rpc_code, "message": exc.message, "data": data},
        }
