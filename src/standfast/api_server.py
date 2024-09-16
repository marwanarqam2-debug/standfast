"""The HTTP shell for the local API: stdlib only, localhost first.

``standfast api serve`` binds 127.0.0.1 unless the operator passes
an explicit non-loopback acknowledgement -- this is a local
integration surface, not a public service, and there is no TLS.
The bearer token comes from ``$STANDFAST_API_TOKEN`` or a token
file that must be ``0600``; it is compared in constant time and
never logged. Request bodies are size-capped, must be JSON, and
only ``POST /rpc`` exists. Each request gets a fresh
:class:`~standfast.store.Database` handle, so the threading server
never shares transaction state.
"""

from __future__ import annotations

import ipaddress
import json
import os
import stat
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from standfast.api import dispatch_rpc
from standfast.api_params import PARSE_ERROR
from standfast.errors import ValidationError
from standfast.logsetup import get_logger
from standfast.store import Database, Row

TOKEN_ENV = "STANDFAST_API_TOKEN"  # noqa: S105 - env var name, not a secret
MIN_TOKEN_LENGTH = 16
DEFAULT_MAX_BODY_BYTES = 65_536
ACTOR_HEADER = "X-Standfast-Actor"


def load_token(
    *, token_file: str | Path | None = None, environ: Mapping[str, str] | None = None
) -> str:
    """Resolve the bearer token from file or environment; refuse weak ones."""
    env = environ if environ is not None else os.environ
    if token_file is not None:
        path = Path(token_file)
        if not path.is_file():
            raise ValidationError(
                f"api token file {path} does not exist", code="api_token_file_missing"
            )
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & 0o077:
            raise ValidationError(
                f"api token file {path} must be 0600 (it is {oct(mode)}); chmod 600 it first",
                code="api_token_file_permissions",
            )
        token = path.read_text(encoding="utf-8").strip()
    else:
        token = env.get(TOKEN_ENV, "").strip()
        if not token:
            raise ValidationError(
                f"set ${TOKEN_ENV} or pass --token-file; the API never serves unauthenticated",
                code="api_token_missing",
            )
    if len(token) < MIN_TOKEN_LENGTH:
        raise ValidationError(
            f"api token must be at least {MIN_TOKEN_LENGTH} characters",
            code="api_token_too_short",
        )
    return token


def require_bind_allowed(host: str, *, allow_non_loopback: bool) -> None:
    try:
        address = ipaddress.ip_address(host)
        loopback = address.is_loopback
    except ValueError:
        loopback = host == "localhost"
    if not loopback and not allow_non_loopback:
        raise ValidationError(
            f"refusing to bind non-loopback host {host!r} without --allow-non-loopback;"
            " the API has no TLS and is a local surface",
            code="api_bind_refused",
        )


class _RpcHandler(BaseHTTPRequestHandler):
    server_version = "Standfast"
    # Set by make_server on the server instance.
    db_path: Path
    token: str
    max_body_bytes: int

    def log_message(self, format: str, *args: Any) -> None:
        # Never the default access log: it would record request lines.
        get_logger("api").info("api request", extra={"path": self.path})

    def _send(self, status: int, envelope: Row) -> None:
        body = json.dumps(envelope, sort_keys=True).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, rpc_code: int, code: str, message: str) -> None:
        self._send(
            status,
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": rpc_code, "message": message, "data": {"code": code}},
            },
        )

    def do_GET(self) -> None:
        self._error(404, -32601, "not_found", "only POST /rpc exists")

    def do_POST(self) -> None:
        if self.path != "/rpc":
            self._error(404, -32601, "not_found", "only POST /rpc exists")
            return
        content_type = self.headers.get("Content-Type", "")
        if content_type.split(";")[0].strip().lower() != "application/json":
            self._error(
                415, PARSE_ERROR, "content_type_invalid", "Content-Type must be application/json"
            )
            return
        raw_length = self.headers.get("Content-Length")
        if raw_length is None or not raw_length.isdigit():
            self._error(411, PARSE_ERROR, "length_required", "Content-Length is required")
            return
        length = int(raw_length)
        if length > self.max_body_bytes:
            self._error(
                413,
                PARSE_ERROR,
                "body_too_large",
                f"request body exceeds {self.max_body_bytes} bytes",
            )
            return
        raw = self.rfile.read(length)
        try:
            request = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._error(400, PARSE_ERROR, "parse_error", "request body is not valid JSON")
            return
        authorization = self.headers.get("Authorization", "")
        provided = authorization[7:] if authorization.startswith("Bearer ") else None
        status, envelope = dispatch_rpc(
            Database(self.db_path),
            request,
            token=self.token,
            provided_token=provided,
            actor=self.headers.get(ACTOR_HEADER),
        )
        self._send(status, envelope)


def make_server(
    db_path: str | Path,
    *,
    token: str,
    host: str = "127.0.0.1",
    port: int = 8765,
    allow_non_loopback: bool = False,
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
) -> ThreadingHTTPServer:
    require_bind_allowed(host, allow_non_loopback=allow_non_loopback)
    if max_body_bytes <= 0:
        raise ValidationError(
            f"max body bytes must be positive: {max_body_bytes}", code="api_body_limit_invalid"
        )
    handler = type(
        "StandfastRpcHandler",
        (_RpcHandler,),
        {"db_path": Path(db_path), "token": token, "max_body_bytes": max_body_bytes},
    )
    return ThreadingHTTPServer((host, port), handler)


def serve_api(
    db_path: str | Path,
    *,
    token: str,
    host: str = "127.0.0.1",
    port: int = 8765,
    allow_non_loopback: bool = False,
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
) -> Row:
    """Serve until interrupted; returns a summary row for the CLI."""
    server = make_server(
        db_path,
        token=token,
        host=host,
        port=port,
        allow_non_loopback=allow_non_loopback,
        max_body_bytes=max_body_bytes,
    )
    bound_host, bound_port = server.server_address[:2]
    get_logger("api").info("api serving", extra={"host": str(bound_host), "port": int(bound_port)})
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return {"status": "stopped", "host": str(bound_host), "port": int(bound_port)}
