"""API methods for commercial subjects: disputes, subcontractors,
waivers and profitability.

Bound from service signatures like
every other method table; merged into the registry in
:mod:`standfast.api_methods`.
"""

from __future__ import annotations

from standfast.api_params import MethodTable, bind_service
from standfast.disputes import (
    dispute_ageing,
    get_dispute,
    list_disputes,
    open_dispute,
    resolve_credit,
)
from standfast.hire_profitability import (
    customer_profitability,
    hire_profitability,
    loss_making_hires,
    margin_distribution,
)
from standfast.subcontractor_capacity import capacity_calendar, set_capacity
from standfast.subcontractor_depth import (
    add_rate,
    list_rates,
    rate_expiry_report,
    rate_lookup,
)
from standfast.subcontractor_scorecard import preferred_suppliers, subcontractor_scorecard
from standfast.waiver_claims import record_claim, waiver_exposure_report, waiver_income_report
from standfast.waivers import (
    archive_product,
    attach_waiver,
    cancel_waiver,
    create_product,
    get_waiver,
    list_products,
    list_waivers,
)

m = bind_service

COMMERCIAL_METHODS: MethodTable = {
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
    "subcontractor.rates": m(list_rates, "framework rates"),
    "subcontractor.rate_lookup": m(rate_lookup, "framework rate covering a date"),
    "subcontractor.rate_add": m(add_rate, "add a framework rate"),
    "subcontractor.rate_expiry": m(rate_expiry_report, "framework rates expiring or expired"),
    "subcontractor.capacity": m(capacity_calendar, "capacity calendar beside issued work"),
    "subcontractor.capacity_set": m(set_capacity, "state crews available on a date"),
    "subcontractor.scorecard": m(
        subcontractor_scorecard,
        "performance scorecard for one firm",
        rename={"subcontractor_id": "id"},
    ),
    "subcontractor.preferred": m(preferred_suppliers, "preferred suppliers ranked by score"),
    "waiver.product_create": m(create_product, "create a waiver product"),
    "waiver.product_list": m(list_products, "list waiver products"),
    "waiver.product_archive": m(
        archive_product, "archive a waiver product", rename={"product_id": "id"}
    ),
    "waiver.attach": m(attach_waiver, "attach cover to a hire"),
    "waiver.list": m(list_waivers, "list hire waivers"),
    "waiver.get": m(get_waiver, "one waiver with claims", rename={"waiver_id": "id"}),
    "waiver.claim": m(record_claim, "record a damage claim", rename={"waiver_id": "id"}),
    "waiver.cancel": m(cancel_waiver, "cancel unclaimed cover", rename={"waiver_id": "id"}),
    "waiver.income": m(waiver_income_report, "premiums, offsets and net"),
    "waiver.exposure": m(waiver_exposure_report, "remaining cover by customer"),
    "profitability.hire": m(
        hire_profitability, "full cost stack for a hire", rename={"hire_id": "id"}
    ),
    "profitability.distribution": m(margin_distribution, "margin bp distribution"),
    "profitability.loss_making": m(loss_making_hires, "loss-making hires worst first"),
    "profitability.customers": m(customer_profitability, "per-customer roll-up"),
}
