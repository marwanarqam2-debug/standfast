"""API transport errors and typed params validation.

Split from :mod:`standfast.api` at the transport seam: this module
owns how a malformed request fails (JSON-RPC code, HTTP status,
stable machine code) and how params are typed (unknown fields
refused, booleans are not integers, dates must be ISO); api.py owns
the method registry and dispatch.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING, Any

from standfast.errors import ValidationError
from standfast.validate import parse_date

if TYPE_CHECKING:
    from standfast.store import Database

#: One registry handler: (db, params, actor) -> JSON-able result.
Handler = Callable[["Database", "Params", str], Any]
#: A method table: name -> (handler, mutating, allowed params, summary).
MethodTable = dict[str, tuple[Handler, bool, tuple[str, ...], str]]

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

    def optional_bool(self, name: str) -> bool:
        value = self._value(name)
        if value is None:
            return False
        if not isinstance(value, bool):
            raise _invalid_params(f"param {name} must be a boolean")
        return value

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


def bind_method(
    fn: Callable[..., Any],
    summary: str,
    *,
    mutating: bool = False,
    actor: bool = False,
    params: tuple[tuple[str, str], ...] = (),
) -> tuple[Callable[[Database, Params, str], Any], bool, tuple[str, ...], str]:
    """Declare one registry method without a hand-written lambda.

    ``params`` is a tuple of ``(name, kind)`` pairs in allowed
    order; kind is one of req_int/opt_int/req_str/opt_str/opt_bool/
    req_date/opt_date, ``int_or:<default>``, ``str_or:<default>``
    or ``int_or_none``-style ``opt_int_or:<default>``. A name
    prefixed ``!`` is passed positionally (the record id in
    ``get_*`` services); ``rename:name`` after the kind maps the
    param to a differently named service argument. The handler
    calls ``fn(db, [actor=actor,] **bound)`` -- the same call the
    lambda table made, with the allowed-params tuple derived
    from the declaration instead of repeated beside it.
    """

    def handler(db: Database, raw_params: Params, actor_name: str) -> Any:
        kwargs: dict[str, Any] = {}
        positional: list[Any] = []
        for name, kind in params:
            positional_arg = name.startswith("!")
            clean = name.lstrip("!")
            kind_name, _, rest = kind.partition(":")
            rename = None
            if rest and not rest.lstrip("-").isdigit() and kind_name not in ("str_or",):
                rename = rest
            value: Any
            if kind_name == "req_int":
                value = raw_params.require_int(clean)
            elif kind_name == "opt_int":
                value = raw_params.optional_int(clean)
            elif kind_name == "req_str":
                value = raw_params.require_str(clean)
            elif kind_name == "opt_str":
                value = raw_params.optional_str(clean)
            elif kind_name == "opt_bool":
                value = raw_params.optional_bool(clean)
            elif kind_name == "req_date":
                value = raw_params.require_date(clean)
            elif kind_name == "opt_date":
                value = raw_params.optional_date(clean)
            elif kind_name == "int_or":
                value = raw_params.int_or(clean, int(rest))
            elif kind_name == "opt_int_or":
                value = raw_params.optional_int(clean) or int(rest)
            elif kind_name == "str_or":
                value = raw_params.optional_str(clean) or rest
            else:  # pragma: no cover - declaration error, caught by tests
                raise AssertionError(f"unknown param kind {kind!r}")
            if positional_arg:
                positional.append(value)
            else:
                kwargs[rename or clean] = value
        if actor:
            kwargs["actor"] = actor_name
        return fn(db, *positional, **kwargs)

    allowed = tuple(name.lstrip("!") for name, _kind in params)
    return (handler, mutating, allowed, summary)
