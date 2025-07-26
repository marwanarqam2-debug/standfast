"""Round-26 JSON-RPC methods: scaffold tags, capacity, disputes.

Split from :mod:`standfast.api_methods`; the registry there
merges this table unchanged."""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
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

m = bind_service

ROUND26_METHODS: MethodTable = {
    "tag.list": m(list_tags, "scaffold tags, red first"),
    "tag.get": m(get_tag, "one scaffold tag with history", rename={"tag_id": "id"}),
    "tag.report": m(tag_report, "active tags by colour"),
    "tag.create": m(create_tag, "hang a tag (colour derived)"),
    "tag.reassess": m(reassess_tag, "re-derive one tag's colour", rename={"tag_id": "id"}),
    "capacity.list": m(list_plans, "capacity plans"),
    "capacity.get": m(get_plan, "one capacity plan with lines", rename={"plan_id": "id"}),
    "capacity.overflow": m(overflow_report, "projected overflow by yard", rename={"plan_id": "id"}),
    "capacity.suggestions": m(rebalance_suggestions, "rebalancing moves", rename={"plan_id": "id"}),
    "capacity.create": m(create_plan, "snapshot locations and project stock", exclude=("notes",)),
    "capacity.apply": m(
        apply_rebalance, "create draft transfers from suggestions", rename={"plan_id": "id"}
    ),
    "dispute.list": m(list_disputes, "customer disputes"),
    "dispute.get": m(get_dispute, "one dispute with evidence", rename={"dispute_id": "id"}),
    "dispute.ageing": m(dispute_ageing, "open disputes by age bucket"),
    "dispute.open": m(open_dispute, "open a dispute for an exact amount"),
    "dispute.resolve_credit": m(
        resolve_credit,
        "uphold a dispute and credit the amount",
        rename={"dispute_id": "id"},
        exclude=("notes",),
    ),
}
