"""CLI commands for data export and import.

Exports are sensitive (customer details, pricing), so both export
forms require an actor and are audited by the service layer. Writing
to ``--output`` produces a ``0600`` file and refuses to replace an
existing one without ``--overwrite``; without ``--output`` the export
itself is the command output, for piping.
"""

from __future__ import annotations

from typing import Any

from standfast.cli_args import CommandSpec, Handler, bind, cli_module
from standfast.data_export import (
    EXPORT_ENTITIES,
    export_csv,
    export_entity_catalogue,
    export_json,
    render_json,
    write_export_file,
)
from standfast.data_import import import_file
from standfast.import_fields import DUPLICATE_MODES, IMPORT_ENTITIES

_OUTPUT = (
    ("--output", {"help": "write to this file (0600) instead of stdout"}),
    ("--overwrite", {"action": "store_true", "help": "replace an existing output file"}),
)

_COMMANDS: tuple[CommandSpec, ...] = (
    ("json", "all core entities in one JSON envelope", _OUTPUT),
    (
        "csv",
        "one entity as CSV",
        (("entity", {"choices": list(EXPORT_ENTITIES)}), *_OUTPUT),
    ),
    ("list", "exportable entities and their columns", ()),
)

_STANDALONE: tuple[CommandSpec, ...] = (
    (
        "import",
        "import customers, components or suppliers from CSV or JSON",
        (
            ("entity", {"choices": list(IMPORT_ENTITIES)}),
            ("file", {"help": "CSV or JSON file to import"}),
            ("--format", {"choices": ["csv", "json"]}),
            ("--on-duplicate", {"choices": list(DUPLICATE_MODES), "default": "refuse"}),
            ("--dry-run", {"action": "store_true"}),
        ),
    ),
)


def _export_json(db: Any, args: Any, actor: Any) -> Any:
    envelope = export_json(db, actor=actor(args))
    if args.output:
        written = write_export_file(args.output, render_json(envelope), overwrite=args.overwrite)
        return {
            **written,
            "format": envelope["format"],
            "format_version": envelope["format_version"],
            "schema_version": envelope["schema_version"],
            "exported_at": envelope["exported_at"],
            "counts": envelope["counts"],
        }
    return envelope


def _export_csv(db: Any, args: Any, actor: Any) -> Any:
    result = export_csv(db, actor=actor(args), entity=args.entity)
    if args.output:
        written = write_export_file(args.output, str(result["content"]), overwrite=args.overwrite)
        return {**written, "entity": result["entity"], "row_count": result["row_count"]}
    return result


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("import", None): bind(import_file, rename={"path": "file"}),
    ("export", "list"): bind(export_entity_catalogue, pass_db=False),
    ("export", "json"): _export_json,
    ("export", "csv"): _export_csv,
}

register, register_reports, dispatch = cli_module(
    groups=(("export", "export core records as JSON or CSV", _COMMANDS),),
    reports=(),
    handlers=_HANDLERS,
    standalone=_STANDALONE,
)
