"""CLI commands for the local API: list methods, serve."""

from __future__ import annotations

import argparse
from collections.abc import Callable

from standfast.api import list_methods
from standfast.api_server import DEFAULT_MAX_BODY_BYTES, load_token, serve_api
from standfast.cli_args import CommandSpec, Handler, add_group, make_dispatch
from standfast.store import Database

_COMMANDS: tuple[CommandSpec, ...] = (
    ("methods", "list JSON-RPC methods, params and mutability", ()),
    (
        "serve",
        "serve the JSON-RPC API on localhost (blocks; Ctrl-C stops)",
        (
            ("--host", {"default": "127.0.0.1"}),
            ("--port", {"type": int, "default": 8765}),
            (
                "--token-file",
                {"help": "0600 file holding the bearer token (default: $STANDFAST_API_TOKEN)"},
            ),
            (
                "--allow-non-loopback",
                {
                    "action": "store_true",
                    "help": "acknowledge binding beyond localhost (no TLS)",
                },
            ),
            ("--max-body-bytes", {"type": int, "default": DEFAULT_MAX_BODY_BYTES}),
        ),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "api", "local JSON-RPC API", _COMMANDS)


def _serve(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> object:
    # Token and bind validation happen before the socket opens, so a
    # misconfigured serve fails fast with exit 2 instead of hanging.
    token = load_token(token_file=args.token_file)
    return serve_api(
        db.path,
        token=token,
        host=args.host,
        port=args.port,
        allow_non_loopback=args.allow_non_loopback,
        max_body_bytes=args.max_body_bytes,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("api", "methods"): lambda db, args, actor: list_methods(),
    ("api", "serve"): _serve,
}

dispatch = make_dispatch(_HANDLERS)
