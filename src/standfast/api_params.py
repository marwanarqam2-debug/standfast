"""API transport errors and typed params validation.

Split from :mod:`standfast.api` at the transport seam: this module
owns how a malformed request fails (JSON-RPC code, HTTP status,
stable machine code) and how params are typed (unknown fields
refused, booleans are not integers, dates must be ISO); api.py owns
the method registry and dispatch.
"""

from __future__ import annotations

import inspect
import types
from collections.abc import Callable
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Union, get_args, get_origin, get_type_hints

from standfast.dates import parse_datetime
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

    def require_str_list(self, name: str) -> list[str]:
        value = self._value(name)
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item.strip() for item in value
        ):
            raise _invalid_params(f"param {name} must be a list of non-blank strings")
        return list(value)

    def optional_bool(self, name: str) -> bool:
        value = self._value(name)
        if value is None:
            return False
        if not isinstance(value, bool):
            raise _invalid_params(f"param {name} must be a boolean")
        return value

    def optional_bool_or_none(self, name: str) -> bool | None:
        value = self._value(name)
        if value is None:
            return None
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

    def require_datetime(self, name: str) -> datetime:
        value = self.require_str(name)
        try:
            return parse_datetime(value, field=name)
        except ValidationError as exc:
            raise _invalid_params(exc.message, code=exc.code) from None

    def optional_datetime(self, name: str) -> datetime | None:
        if self._value(name) is None:
            return None
        return self.require_datetime(name)

    def optional_dict(self, name: str) -> dict[str, Any] | None:
        value = self._value(name)
        if value is None:
            return None
        if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
            raise _invalid_params(f"param {name} must be an object")
        return dict(value)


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
            elif kind_name == "req_str_list":
                value = raw_params.require_str_list(clean)
            elif kind_name == "opt_bool":
                value = raw_params.optional_bool(clean)
            elif kind_name == "opt_bool_none":
                value = raw_params.optional_bool_or_none(clean)
            elif kind_name == "req_date":
                value = raw_params.require_date(clean)
            elif kind_name == "opt_date":
                value = raw_params.optional_date(clean)
            elif kind_name == "req_datetime":
                value = raw_params.require_datetime(clean)
            elif kind_name == "opt_datetime":
                value = raw_params.optional_datetime(clean)
            elif kind_name == "opt_dict":
                value = raw_params.optional_dict(clean)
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


def _inferred_kind(annotation: Any, default: Any, *, name: str) -> str:
    """The bind_method kind one annotated parameter implies."""
    optional = False
    if get_origin(annotation) in (Union, types.UnionType):
        args = [arg for arg in get_args(annotation) if arg is not type(None)]
        optional = len(args) != len(get_args(annotation))
        if len(args) != 1:
            raise AssertionError(f"cannot infer API param kind for {name}: {annotation!r}")
        annotation = args[0]
    has_default = default is not inspect.Parameter.empty
    if annotation is int:
        if optional:
            return "opt_int" if not has_default or default is None else f"opt_int_or:{default}"
        return f"int_or:{default}" if has_default else "req_int"
    if annotation is str:
        if optional:
            return "opt_str"
        return f"str_or:{default}" if has_default else "req_str"
    if annotation == list[str]:
        if optional or has_default:
            raise AssertionError(f"list[str] API param {name} must be required")
        return "req_str_list"
    if annotation is bool:
        if optional:
            return "opt_bool_none"
        if has_default and default is not False:
            raise AssertionError(f"bool API param {name} must default to False")
        return "opt_bool"
    if annotation is date:
        return "opt_date" if optional or has_default else "req_date"
    if annotation is datetime:
        return "opt_datetime" if optional or has_default else "req_datetime"
    if annotation == dict[str, Any]:
        if not optional and not has_default:
            raise AssertionError(f"dict API param {name} must be optional")
        return "opt_dict"
    raise AssertionError(f"cannot infer API param kind for {name}: {annotation!r}")


def bind_service(
    fn: Callable[..., Any],
    summary: str,
    *,
    mutating: bool | None = None,
    rename: dict[str, str] | None = None,
    exclude: tuple[str, ...] = (),
) -> tuple[Callable[[Database, Params, str], Any], bool, tuple[str, ...], str]:
    """Declare a method from the service signature itself.

    The service functions already state everything the registry
    table used to repeat: parameter names, types, optionality and
    defaults, whether an actor is required (a mutation), and
    whether the record id is positional. A positional ``*_id``
    parameter is the record the method acts on, so it is exposed
    as ``id`` without restating that in every table row;
    ``rename`` maps a service parameter to a different public
    name where that rule does not apply; ``exclude`` leaves a
    defaulted parameter unexposed. Anything the inference cannot
    state exactly -- an unannotated parameter, an exotic type --
    fails at import, never at request time.
    """
    hints = get_type_hints(fn)
    parameters = list(inspect.signature(fn).parameters.values())
    if not parameters or parameters[0].name != "db":
        raise AssertionError(f"API service {fn.__name__} must take db first")
    actor = False
    declared: list[tuple[str, str]] = []
    for parameter in parameters[1:]:
        if parameter.name == "actor":
            actor = True
            continue
        if parameter.name in exclude:
            if parameter.default is inspect.Parameter.empty:
                raise AssertionError(f"excluded API param {parameter.name} needs a default")
            continue
        if parameter.name not in hints:
            raise AssertionError(f"API service {fn.__name__} param {parameter.name} unannotated")
        kind = _inferred_kind(hints[parameter.name], parameter.default, name=parameter.name)
        positional = parameter.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
        inferred = "id" if positional and parameter.name.endswith("_id") else parameter.name
        public = (rename or {}).get(parameter.name, inferred)
        if public != parameter.name:
            kind = f"{kind}:{parameter.name}" if ":" not in kind else kind
            if ":" in kind and not kind.endswith(f":{parameter.name}"):
                raise AssertionError(
                    f"renamed API param {parameter.name} with default kind {kind} is ambiguous"
                )
        declared.append((f"!{public}" if positional else public, kind))
    return bind_method(
        fn,
        summary,
        mutating=actor if mutating is None else mutating,
        actor=actor,
        params=tuple(declared),
    )
