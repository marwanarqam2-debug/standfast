"""Round-26 JSON-RPC methods: scaffold tags, capacity, disputes.

Split from :mod:`standfast.api_methods`; the registry there
merges this table unchanged.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from standfast.api_params import Params, bind_method
from standfast.capacity import (
    apply_rebalance,
    create_plan,
    get_plan,
    list_plans,
    overflow_report,
    rebalance_suggestions,
)
from standfast.disputes import (
    dispute_ageing,
    get_dispute,
    list_disputes,
    open_dispute,
    resolve_credit,
)
from standfast.scaffold_tags import (
    create_tag,
    get_tag,
    list_tags,
    reassess_tag,
    tag_report,
)
from standfast.store import Database

Handler = Callable[[Database, Params, str], Any]
m = bind_method

ROUND26_METHODS: dict[str, tuple[Handler, bool, tuple[str, ...], str]] = {
    "tag.list": m(
        list_tags,
        "scaffold tags, red first",
        params=(
            ("status", "opt_str"),
            ("kind", "opt_str"),
            ("hire_id", "opt_int"),
            ("site_id", "opt_int"),
        ),
    ),
    "tag.get": m(get_tag, "one scaffold tag with history", params=(("!id", "req_int"),)),
    "tag.report": m(tag_report, "active tags by colour", params=(("as_of", "req_date"),)),
    "tag.create": m(
        create_tag,
        "hang a tag (colour derived)",
        mutating=True,
        actor=True,
        params=(("hire_id", "req_int"), ("label", "req_str"), ("issued_on", "req_date")),
    ),
    "tag.reassess": m(
        reassess_tag,
        "re-derive one tag's colour",
        mutating=True,
        actor=True,
        params=(("id", "req_int:tag_id"), ("as_of", "req_date")),
    ),
    "capacity.list": m(list_plans, "capacity plans", params=(("status", "opt_str"),)),
    "capacity.get": m(get_plan, "one capacity plan with lines", params=(("!id", "req_int"),)),
    "capacity.overflow": m(
        overflow_report, "projected overflow by yard", params=(("!id", "req_int"),)
    ),
    "capacity.suggestions": m(
        rebalance_suggestions, "rebalancing moves", params=(("!id", "req_int"),)
    ),
    "capacity.create": m(
        create_plan,
        "snapshot locations and project stock",
        mutating=True,
        actor=True,
        params=(
            ("name", "req_str"),
            ("as_of", "req_date"),
            ("horizon_weeks", "opt_int_or:12"),
            ("growth_bp", "opt_int_or:0"),
        ),
    ),
    "capacity.apply": m(
        apply_rebalance,
        "create draft transfers from suggestions",
        mutating=True,
        actor=True,
        params=(("id", "req_int:plan_id"),),
    ),
    "dispute.list": m(
        list_disputes,
        "customer disputes",
        params=(("status", "opt_str"), ("customer_id", "opt_int"), ("invoice_id", "opt_int")),
    ),
    "dispute.get": m(get_dispute, "one dispute with evidence", params=(("!id", "req_int"),)),
    "dispute.ageing": m(
        dispute_ageing, "open disputes by age bucket", params=(("as_of", "req_date"),)
    ),
    "dispute.open": m(
        open_dispute,
        "open a dispute for an exact amount",
        mutating=True,
        actor=True,
        params=(
            ("amount_cents", "req_int"),
            ("reason", "req_str"),
            ("opened_on", "req_date"),
            ("invoice_id", "opt_int"),
            ("hire_id", "opt_int"),
        ),
    ),
    "dispute.resolve_credit": m(
        resolve_credit,
        "uphold a dispute and credit the amount",
        mutating=True,
        actor=True,
        params=(("id", "req_int:dispute_id"), ("resolved_on", "req_date")),
    ),
}
