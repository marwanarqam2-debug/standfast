"""API transport errors and typed params validation.

Split from :mod:`standfast.api` at the transport seam: this module
owns how a malformed request fails (JSON-RPC code, HTTP status,
stable machine code) and how params are typed (unknown fields
refused, booleans are not integers, dates must be ISO); api.py owns
the method registry and dispatch.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from standfast.errors import ValidationError
from standfast.validate import parse_date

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
