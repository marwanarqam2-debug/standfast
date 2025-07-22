"""Round-25 JSON-RPC methods: optimisation, checklists, portal.

Split from :mod:`standfast.api_methods`; the registry there
merges this table unchanged."""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.checklist_reports import trend_by_item
from standfast.checklists import get_checklist, list_checklists, list_templates
from standfast.optimisation import apply_run, get_run, run_optimisation
from standfast.optimisation import list_runs as list_optimisation_runs
from standfast.optimisation_reports import run_summary
from standfast.portal_packs import due_packs, generate_pack, get_pack, list_packs

m = bind_service

ROUND25_METHODS: MethodTable = {
    "optimisation.list": m(list_optimisation_runs, "stock optimisation runs"),
    "optimisation.get": m(
        get_run, "one optimisation run with component lines", rename={"run_id": "id"}
    ),
    "optimisation.summary": m(
        run_summary, "optimisation headline numbers", rename={"run_id": "id"}
    ),
    "optimisation.run": m(
        run_optimisation,
        "compute a safety-stock optimisation run",
        exclude=("review_days", "history_weeks", "default_lead_days", "notes"),
    ),
    "optimisation.apply": m(
        apply_run, "create draft purchase orders from a run", rename={"run_id": "id"}
    ),
    "checklist.templates": m(list_templates, "inspection checklist templates"),
    "checklist.list": m(list_checklists, "checklist inspections"),
    "checklist.get": m(
        get_checklist, "one checklist with per-item results", rename={"checklist_id": "id"}
    ),
    "checklist.trend": m(trend_by_item, "failure rate per checklist item"),
    "portal.list": m(list_packs, "customer portal packs"),
    "portal.get": m(get_pack, "one portal pack with generation log", rename={"pack_id": "id"}),
    "portal.due": m(due_packs, "portal packs due"),
    "portal.generate": m(
        generate_pack, "generate a portal pack (record only, never sent)", rename={"pack_id": "id"}
    ),
}
