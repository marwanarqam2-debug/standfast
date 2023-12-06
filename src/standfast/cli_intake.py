"""CLI commands for EDI order intake."""

from __future__ import annotations

import argparse
from pathlib import Path

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    add_reports,
    date_or_today,
    make_dispatch,
)
from standfast.errors import DatabaseError, ValidationError
from standfast.intake import get_batch, get_order, import_intake, list_batches, list_orders
from standfast.intake_accept import accept_batch, accept_order, reject_order
from standfast.intake_reports import intake_ageing, intake_summary
from standfast.store import Database, Row

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "import",
        "receive an order file (CSV or JSON); records, never accepts",
        (
            ("file", {"help": "path to the order file"}),
            ("--source", {"required": True, "help": "sender/source name"}),
            ("--format", {"choices": ["csv", "json"], "help": "default: from file extension"}),
            ("--dry-run", {"action": "store_true", "help": "validate only, record nothing"}),
        ),
    ),
    ("batches", "list received intake batches", (("--source", {}),)),
    ("batch", "show one batch with its orders", (("batch_id", {"type": int}),)),
    (
        "orders",
        "list intake orders",
        (("--status", {}), ("--batch-id", {"type": int})),
    ),
    ("order", "show one intake order", (("order_id", {"type": int}),)),
    (
        "accept",
        "accept a pending order into a draft hire/quote",
        (("order_id", {"type": int}),),
    ),
    (
        "reject",
        "reject a pending order with a reason",
        (("order_id", {"type": int}), ("--reason", {"required": True})),
    ),
    (
        "accept-batch",
        "accept every pending order in a batch",
        (("batch_id", {"type": int}),),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    ("intake-summary", "intake counts and decision rates", ()),
    (
        "intake-ageing",
        "pending intake orders by days waiting",
        (("--as-of", {"dest": "as_of"}),),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "intake", "EDI order intake", _COMMANDS)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_reports(report, _REPORTS)


def _import(db: Database, args: argparse.Namespace, actor: str) -> Row:
    path = Path(args.file)
    format = args.format
    if format is None:
        suffix = path.suffix.lower().lstrip(".")
        if suffix not in ("csv", "json"):
            raise ValidationError(
                f"cannot infer intake format from {path.name!r}; pass --format csv|json",
                code="intake_format_invalid",
            )
        format = suffix
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DatabaseError(
            f"cannot read intake file {path}: {exc.strerror or exc}",
            code="intake_file_unreadable",
        ) from exc
    except UnicodeDecodeError as exc:
        raise ValidationError(
            f"intake file {path.name} is not UTF-8 text", code="intake_file_encoding"
        ) from exc
    return import_intake(
        db,
        actor=actor,
        source_name=args.source,
        format=format,
        file_name=path.name,
        content=content,
        dry_run=args.dry_run,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("intake", "import"): lambda db, args, actor: _import(db, args, actor(args)),
    ("intake", "batches"): lambda db, args, actor: list_batches(db, source_name=args.source),
    ("intake", "batch"): lambda db, args, actor: get_batch(db, args.batch_id),
    ("intake", "orders"): lambda db, args, actor: list_orders(
        db, status=args.status, batch_id=args.batch_id
    ),
    ("intake", "order"): lambda db, args, actor: get_order(db, args.order_id),
    ("intake", "accept"): lambda db, args, actor: accept_order(
        db, actor=actor(args), order_id=args.order_id
    ),
    ("intake", "reject"): lambda db, args, actor: reject_order(
        db, actor=actor(args), order_id=args.order_id, reason=args.reason
    ),
    ("intake", "accept-batch"): lambda db, args, actor: accept_batch(
        db, actor=actor(args), batch_id=args.batch_id
    ),
    ("report", "intake-summary"): lambda db, args, actor: intake_summary(db),
    ("report", "intake-ageing"): lambda db, args, actor: intake_ageing(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
}

dispatch = make_dispatch(_HANDLERS)
