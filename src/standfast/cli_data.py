"""CLI commands for data export and import.

Exports are sensitive (customer details, pricing), so both export
forms require an actor and are audited by the service layer. Writing
to ``--output`` produces a ``0600`` file and refuses to replace an
existing one without ``--overwrite``; without ``--output`` the export
itself is the command output, for piping.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

from standfast.data_export import (
    EXPORT_ENTITIES,
    export_csv,
    export_json,
    render_json,
    write_export_file,
)
from standfast.store import Database

NOT_HANDLED = object()


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    export = sub.add_parser("export", help="export core records as JSON or CSV").add_subparsers(
        dest="subcommand", required=True
    )
    export_json_cmd = export.add_parser("json", help="all core entities in one JSON envelope")
    export_json_cmd.add_argument("--output", help="write to this file (0600) instead of stdout")
    export_json_cmd.add_argument(
        "--overwrite", action="store_true", help="replace an existing output file"
    )
    export_csv_cmd = export.add_parser("csv", help="one entity as CSV")
    export_csv_cmd.add_argument("entity", choices=list(EXPORT_ENTITIES))
    export_csv_cmd.add_argument("--output", help="write to this file (0600) instead of stdout")
    export_csv_cmd.add_argument(
        "--overwrite", action="store_true", help="replace an existing output file"
    )


def dispatch(db: Database, args: argparse.Namespace, actor: Callable[[Any], str]) -> Any:
    if args.command != "export":
        return NOT_HANDLED
    if args.subcommand == "json":
        envelope = export_json(db, actor=actor(args))
        if args.output:
            written = write_export_file(
                args.output, render_json(envelope), overwrite=args.overwrite
            )
            return {
                **written,
                "format": envelope["format"],
                "format_version": envelope["format_version"],
                "schema_version": envelope["schema_version"],
                "exported_at": envelope["exported_at"],
                "counts": envelope["counts"],
            }
        return envelope
    if args.subcommand == "csv":
        result = export_csv(db, actor=actor(args), entity=args.entity)
        if args.output:
            written = write_export_file(
                args.output, str(result["content"]), overwrite=args.overwrite
            )
            return {**written, "entity": result["entity"], "row_count": result["row_count"]}
        return result
    return NOT_HANDLED
