"""Round-25 JSON-RPC methods: optimisation, checklists, portal.

Split from :mod:`standfast.api_methods` at the size cap; the
registry there merges this table unchanged, so method names,
params and summaries are exactly as declared here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from standfast.api_params import Params
from standfast.checklist_reports import trend_by_item
from standfast.checklists import get_checklist, list_checklists, list_templates
from standfast.optimisation import apply_run, get_run, run_optimisation
from standfast.optimisation import list_runs as list_optimisation_runs
from standfast.optimisation_reports import run_summary
from standfast.portal_packs import due_packs, generate_pack, get_pack, list_packs
from standfast.store import Database

Handler = Callable[[Database, Params, str], Any]

ROUND25_METHODS: dict[str, tuple[Handler, bool, tuple[str, ...], str]] = {
    "optimisation.list": (
        lambda db, params, actor: list_optimisation_runs(db, status=params.optional_str("status")),
        False,
        ("status",),
        "stock optimisation runs",
    ),
    "optimisation.get": (
        lambda db, params, actor: get_run(db, params.require_int("id")),
        False,
        ("id",),
        "one optimisation run with component lines",
    ),
    "optimisation.summary": (
        lambda db, params, actor: run_summary(db, params.require_int("id")),
        False,
        ("id",),
        "optimisation headline numbers",
    ),
    "optimisation.run": (
        lambda db, params, actor: run_optimisation(
            db,
            actor=actor,
            as_of=params.require_date("as_of"),
            service_level_bp=params.optional_int("service_level_bp") or 9500,
        ),
        True,
        ("as_of", "service_level_bp"),
        "compute a safety-stock optimisation run",
    ),
    "optimisation.apply": (
        lambda db, params, actor: apply_run(db, actor=actor, run_id=params.require_int("id")),
        True,
        ("id",),
        "create draft purchase orders from a run",
    ),
    "checklist.templates": (
        lambda db, params, actor: list_templates(db, status=params.optional_str("status")),
        False,
        ("status",),
        "inspection checklist templates",
    ),
    "checklist.list": (
        lambda db, params, actor: list_checklists(
            db,
            status=params.optional_str("status"),
            hire_id=params.optional_int("hire_id"),
        ),
        False,
        ("status", "hire_id"),
        "checklist inspections",
    ),
    "checklist.get": (
        lambda db, params, actor: get_checklist(db, params.require_int("id")),
        False,
        ("id",),
        "one checklist with per-item results",
    ),
    "checklist.trend": (
        lambda db, params, actor: trend_by_item(db, since=params.optional_date("since")),
        False,
        ("since",),
        "failure rate per checklist item",
    ),
    "portal.list": (
        lambda db, params, actor: list_packs(
            db,
            status=params.optional_str("status"),
            customer_id=params.optional_int("customer_id"),
        ),
        False,
        ("status", "customer_id"),
        "customer portal packs",
    ),
    "portal.get": (
        lambda db, params, actor: get_pack(db, params.require_int("id")),
        False,
        ("id",),
        "one portal pack with generation log",
    ),
    "portal.due": (
        lambda db, params, actor: due_packs(db, as_of=params.require_date("as_of")),
        False,
        ("as_of",),
        "portal packs due",
    ),
    "portal.generate": (
        lambda db, params, actor: generate_pack(
            db,
            actor=actor,
            pack_id=params.require_int("id"),
            generated_on=params.require_date("generated_on"),
        ),
        True,
        ("id", "generated_on"),
        "generate a portal pack (record only, never sent)",
    ),
}
