"""CLI commands for the saved-report builder."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from standfast.cli_args import (
    CommandSpec,
    Handler,
    add_group,
    bind,
    id_arg,
    make_dispatch,
    text_arg,
)
from standfast.errors import DatabaseError, ValidationError
from standfast.report_builder import (
    create_definition,
    definition_history,
    get_definition,
    list_definitions,
    report_catalogue,
    set_definition_status,
    update_definition,
)
from standfast.report_run import run_definition
from standfast.store import Database, Row

_SPEC_ARGS = (
    ("--spec-json", {"help": "report spec as inline JSON"}),
    ("--spec-file", {"help": "path to a JSON report spec"}),
)

_COMMANDS: tuple[CommandSpec, ...] = (
    ("catalogue", "entities and columns a report may name", ()),
    ("create", "save a report definition", (text_arg("--name", required=True), *_SPEC_ARGS)),
    ("list", "list saved reports", (("--status", {}),)),
    ("show", "show one saved report", (id_arg("definition_id"),)),
    (
        "update",
        "replace a report spec (new version, history kept)",
        (id_arg("definition_id"), *_SPEC_ARGS),
    ),
    ("archive", "archive a saved report", (id_arg("definition_id"),)),
    ("restore", "restore an archived report", (id_arg("definition_id"),)),
    ("history", "spec versions of a saved report", (id_arg("definition_id"),)),
    (
        "run",
        "run a saved report to text, CSV or JSON",
        (
            id_arg("definition_id"),
            ("--format", {"choices": ["text", "csv", "json"], "default": "text"}),
            ("--output", {"help": "write the rendering to this file (0600)"}),
            ("--overwrite", {"action": "store_true"}),
        ),
    ),
)


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    add_group(sub, "report-builder", "saved report definitions", _COMMANDS)


def _spec(args: argparse.Namespace) -> Any:
    if bool(args.spec_json) == bool(args.spec_file):
        raise ValidationError(
            "pass exactly one of --spec-json or --spec-file", code="report_spec_source"
        )
    if args.spec_file:
        path = Path(args.spec_file)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise DatabaseError(
                f"cannot read spec file {path}: {exc.strerror or exc}",
                code="report_spec_unreadable",
            ) from exc
    else:
        text = args.spec_json
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            f"report spec is not valid JSON: {exc.msg} at line {exc.lineno}",
            code="report_spec_json_invalid",
        ) from exc


def _create(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Row:
    return create_definition(db, actor=actor(args), name=args.name, spec=_spec(args))


def _update(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> Row:
    return update_definition(
        db, actor=actor(args), definition_id=args.definition_id, spec=_spec(args)
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("report-builder", "catalogue"): bind(report_catalogue, pass_db=False),
    ("report-builder", "create"): _create,
    ("report-builder", "list"): bind(list_definitions),
    ("report-builder", "show"): bind(get_definition),
    ("report-builder", "update"): _update,
    ("report-builder", "archive"): bind(set_definition_status, consts={"status": "archived"}),
    ("report-builder", "restore"): bind(set_definition_status, consts={"status": "active"}),
    ("report-builder", "history"): bind(definition_history),
    ("report-builder", "run"): bind(run_definition, rename={"output_path": "output"}),
}

dispatch = make_dispatch(_HANDLERS)
