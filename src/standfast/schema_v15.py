"""Migration 15: fixed assets and depreciation.

An asset is a capitalised thing the yard owns: a vehicle, a piece of
equipment, or a batch of components bought together. Cost and
residual are integer cents; the depreciable amount (cost - residual)
is spread over ``life_months`` by straight line or reducing balance.
Depreciation entries are one row per asset per month, unique so a
monthly run can be repeated safely, and each entry snapshots the
book value after it so the register reconciles without recomputing.
Disposal records proceeds and the gain/loss against book value at
disposal; a disposed asset depreciates no further.
"""

from __future__ import annotations

MIGRATION_15 = """
CREATE TABLE assets (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL
        CHECK (kind IN ('vehicle', 'equipment', 'component_batch', 'other')),
    name TEXT NOT NULL,
    vehicle_id INTEGER REFERENCES vehicles(id),
    component_id INTEGER REFERENCES components(id),
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    acquired_on TEXT NOT NULL,
    cost_cents INTEGER NOT NULL CHECK (cost_cents >= 0),
    residual_cents INTEGER NOT NULL DEFAULT 0
        CHECK (residual_cents >= 0 AND residual_cents <= cost_cents),
    life_months INTEGER NOT NULL CHECK (life_months > 0),
    method TEXT NOT NULL DEFAULT 'straight_line'
        CHECK (method IN ('straight_line', 'reducing_balance')),
    reducing_balance_bp INTEGER
        CHECK (reducing_balance_bp IS NULL
               OR reducing_balance_bp BETWEEN 1 AND 10000),
    status TEXT NOT NULL DEFAULT 'in_service'
        CHECK (status IN ('in_service', 'disposed')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    disposed_on TEXT,
    disposal_proceeds_cents INTEGER
        CHECK (disposal_proceeds_cents IS NULL OR disposal_proceeds_cents >= 0),
    disposal_gain_loss_cents INTEGER,
    disposal_reason TEXT,
    disposed_by TEXT,
    CHECK ((method = 'reducing_balance') = (reducing_balance_bp IS NOT NULL)),
    CHECK (status != 'disposed'
        OR (disposed_on IS NOT NULL AND disposal_proceeds_cents IS NOT NULL
            AND disposal_gain_loss_cents IS NOT NULL
            AND disposal_reason IS NOT NULL AND disposed_by IS NOT NULL)),
    CHECK (disposed_on IS NULL OR disposed_on >= acquired_on)
);
CREATE TABLE depreciation_entries (
    id INTEGER PRIMARY KEY,
    asset_id INTEGER NOT NULL REFERENCES assets(id),
    period_month TEXT NOT NULL CHECK (length(period_month) = 7),
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    book_value_cents INTEGER NOT NULL CHECK (book_value_cents >= 0),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (asset_id, period_month)
);
CREATE INDEX idx_assets_status ON assets(status, kind);
CREATE INDEX idx_assets_vehicle ON assets(vehicle_id);
CREATE INDEX idx_assets_component ON assets(component_id);
CREATE INDEX idx_depreciation_asset ON depreciation_entries(asset_id, period_month);
CREATE INDEX idx_depreciation_period ON depreciation_entries(period_month);
"""
