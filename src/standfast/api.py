"""The local JSON-RPC API surface over the domain services.

One dispatch function, no framework: a request is a JSON-RPC 2.0
object naming a method from the closed registry in
:mod:`standfast.api_methods` and a params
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
from typing import Any

from standfast.api_methods import METHODS
from standfast.api_params import (
    DOMAIN_ERROR,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    UNAUTHORIZED,
    ApiError,
    Params,
)
from standfast.errors import (
    ConflictError,
    DatabaseError,
    NotFoundError,
    StandfastError,
    StateError,
    ValidationError,
)
from standfast.store import Database, Row
from standfast.validate import require_actor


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
