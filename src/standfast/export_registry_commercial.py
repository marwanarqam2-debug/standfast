"""Commercial export entities: contracts, call-offs, assets.

Split from :mod:`standfast.export_registry` at the commercial seam:
the operational registry stays readable, and these entities (added
with framework contracts and the asset register) live here. Same
contract: identifiers only from this fixed registry.
"""

from __future__ import annotations

COMMERCIAL_ENTITY_COLUMNS: dict[str, tuple[str, tuple[str, ...]]] = {
    "contracts": (
        "contracts",
        (
            "id",
            "reference",
            "customer_id",
            "title",
            "starts_on",
            "ends_on",
            "status",
            "committed_min_spend_cents",
            "committed_min_units",
            "price_list_id",
            "notes",
            "created_by",
            "created_at",
            "activated_by",
            "activated_at",
            "terminated_by",
            "terminated_at",
            "termination_reason",
        ),
    ),
    "contract_rebate_tiers": (
        "contract_rebate_tiers",
        ("id", "contract_id", "threshold_cents", "rebate_basis_points", "created_by", "created_at"),
    ),
    "call_off_orders": (
        "call_off_orders",
        (
            "id",
            "reference",
            "contract_id",
            "status",
            "required_from",
            "required_to",
            "site_id",
            "hire_id",
            "notes",
            "created_by",
            "created_at",
            "placed_by",
            "placed_at",
            "fulfilled_by",
            "fulfilled_at",
            "cancel_reason",
        ),
    ),
    "call_off_lines": (
        "call_off_lines",
        ("id", "call_off_order_id", "component_id", "quantity"),
    ),
    "contract_rebate_accruals": (
        "contract_rebate_accruals",
        (
            "id",
            "contract_id",
            "period_start",
            "period_end",
            "spend_cents",
            "tier_threshold_cents",
            "rebate_basis_points",
            "rebate_cents",
            "status",
            "invoice_id",
            "credit_note_id",
            "created_by",
            "created_at",
            "credited_by",
            "credited_at",
        ),
    ),
    "assets": (
        "assets",
        (
            "id",
            "reference",
            "kind",
            "name",
            "vehicle_id",
            "component_id",
            "quantity",
            "acquired_on",
            "cost_cents",
            "residual_cents",
            "life_months",
            "method",
            "reducing_balance_bp",
            "status",
            "notes",
            "created_by",
            "created_at",
            "disposed_on",
            "disposal_proceeds_cents",
            "disposal_gain_loss_cents",
            "disposal_reason",
            "disposed_by",
        ),
    ),
    "depreciation_entries": (
        "depreciation_entries",
        (
            "id",
            "asset_id",
            "period_month",
            "amount_cents",
            "book_value_cents",
            "created_by",
            "created_at",
        ),
    ),
}
