"""API methods for investigations and hire profitability.

Investigation lifecycle and recommendation methods plus the
profitability reports, bound from service signatures like every
other method table; merged into the registry in
:mod:`standfast.api_methods`.
"""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.hire_profitability import (
    customer_profitability,
    hire_profitability,
    loss_making_hires,
    margin_distribution,
)
from standfast.investigation_actions import (
    add_recommendation,
    convert_recommendation,
    list_recommendations,
    reject_recommendation,
)
from standfast.investigation_reports import (
    investigation_ageing,
    investigation_summary,
    root_cause_report,
)
from standfast.investigations import (
    add_evidence,
    cancel_investigation,
    conclude_investigation,
    get_investigation,
    list_investigations,
    open_investigation,
    sign_off_investigation,
)

m = bind_service

ROUND30_METHODS: MethodTable = {
    "investigation.open": m(open_investigation, "open an investigation on an incident"),
    "investigation.list": m(list_investigations, "list investigations"),
    "investigation.get": m(
        get_investigation,
        "one investigation with evidence and recommendations",
        rename={"investigation_id": "id"},
    ),
    "investigation.evidence": m(add_evidence, "append evidence", rename={"investigation_id": "id"}),
    "investigation.conclude": m(
        conclude_investigation,
        "record findings and root cause",
        rename={"investigation_id": "id"},
    ),
    "investigation.recommend": m(
        add_recommendation, "add a recommendation", rename={"investigation_id": "id"}
    ),
    "investigation.recommendations": m(list_recommendations, "list recommendations"),
    "investigation.action": m(
        convert_recommendation,
        "convert a recommendation to a corrective action",
        rename={"recommendation_id": "id"},
    ),
    "investigation.reject": m(
        reject_recommendation,
        "reject a recommendation with a reason",
        rename={"recommendation_id": "id"},
    ),
    "investigation.sign_off": m(
        sign_off_investigation,
        "segregated sign-off",
        rename={"investigation_id": "id"},
    ),
    "investigation.cancel": m(
        cancel_investigation, "cancel a live investigation", rename={"investigation_id": "id"}
    ),
    "investigation.summary": m(investigation_summary, "investigation position"),
    "investigation.root_causes": m(root_cause_report, "root-cause shares"),
    "investigation.ageing": m(investigation_ageing, "live and undecided ageing"),
    "profitability.hire": m(
        hire_profitability, "full cost stack for a hire", rename={"hire_id": "id"}
    ),
    "profitability.distribution": m(margin_distribution, "margin bp distribution"),
    "profitability.loss_making": m(loss_making_hires, "loss-making hires worst first"),
    "profitability.customers": m(customer_profitability, "per-customer roll-up"),
}
