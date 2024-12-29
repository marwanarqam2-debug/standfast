"""Round-25 JSON-RPC methods: optimisation, checklists, portal.

Split from :mod:`standfast.api_methods`; the registry there
merges this table unchanged.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from standfast.api_params import Params, bind_method
from standfast.checklist_reports import trend_by_item
from standfast.checklists import get_checklist, list_checklists, list_templates
from standfast.optimisation import apply_run, get_run, run_optimisation
from standfast.optimisation import list_runs as list_optimisation_runs
from standfast.optimisation_reports import run_summary
from standfast.portal_packs import due_packs, generate_pack, get_pack, list_packs
from standfast.store import Database

Handler = Callable[[Database, Params, str], Any]
m = bind_method

ROUND25_METHODS: dict[str, tuple[Handler, bool, tuple[str, ...], str]] = {
    "optimisation.list": m(
        list_optimisation_runs, "stock optimisation runs", params=(("status", "opt_str"),)
    ),
    "optimisation.get": m(
        get_run, "one optimisation run with component lines", params=(("!id", "req_int"),)
    ),
    "optimisation.summary": m(
        run_summary, "optimisation headline numbers", params=(("!id", "req_int"),)
    ),
    "optimisation.run": m(
        run_optimisation,
        "compute a safety-stock optimisation run",
        mutating=True,
        actor=True,
        params=(("as_of", "req_date"), ("service_level_bp", "opt_int_or:9500")),
    ),
    "optimisation.apply": m(
        apply_run,
        "create draft purchase orders from a run",
        mutating=True,
        actor=True,
        params=(("id", "req_int:run_id"),),
    ),
    "checklist.templates": m(
        list_templates,
        "inspection checklist templates",
        params=(("status", "opt_str"),),
    ),
    "checklist.list": m(
        list_checklists,
        "checklist inspections",
        params=(("status", "opt_str"), ("hire_id", "opt_int")),
    ),
    "checklist.get": m(
        get_checklist,
        "one checklist with per-item results",
        params=(("!id", "req_int"),),
    ),
    "checklist.trend": m(
        trend_by_item,
        "failure rate per checklist item",
        params=(("since", "opt_date"),),
    ),
    "portal.list": m(
        list_packs,
        "customer portal packs",
        params=(("status", "opt_str"), ("customer_id", "opt_int")),
    ),
    "portal.get": m(
        get_pack,
        "one portal pack with generation log",
        params=(("!id", "req_int"),),
    ),
    "portal.due": m(due_packs, "portal packs due", params=(("as_of", "req_date"),)),
    "portal.generate": m(
        generate_pack,
        "generate a portal pack (record only, never sent)",
        mutating=True,
        actor=True,
        params=(("id", "req_int:pack_id"), ("generated_on", "req_date")),
    ),
}
