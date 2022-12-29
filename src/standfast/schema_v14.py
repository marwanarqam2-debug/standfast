"""Migration 14: framework contracts, rebate tiers and call-offs.

A framework contract is the commercial wrapper around repeat hires
for one customer: a term, committed minimum spend and/or units, an
optional rate card (price list), and rebate tiers that pay back a
basis-point share of net spend once a threshold is crossed. Hires,
quotes and invoices link to the contract they were raised under;
spend tracking reads issued invoices, so the link is snapshotted
onto the invoice at creation and never inferred later.

Call-off orders are the customer's standing instruction against a
contract: lines are placed, then fulfilled into a draft hire linked
to the contract. Rebate accruals are one row per contract period,
unique so a period cannot be accrued twice; crediting one names the
invoice and credit note that settled it.
"""

from __future__ import annotations

MIGRATION_14 = """
CREATE TABLE contracts (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    title TEXT NOT NULL,
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL CHECK (ends_on >= starts_on),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'terminated')),
    committed_min_spend_cents INTEGER NOT NULL DEFAULT 0
        CHECK (committed_min_spend_cents >= 0),
    committed_min_units INTEGER NOT NULL DEFAULT 0
        CHECK (committed_min_units >= 0),
    price_list_id INTEGER REFERENCES price_lists(id),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    activated_by TEXT,
    activated_at TEXT,
    terminated_by TEXT,
    terminated_at TEXT,
    termination_reason TEXT,
    CHECK (status != 'active' OR activated_at IS NOT NULL),
    CHECK (status != 'terminated'
        OR (terminated_at IS NOT NULL AND termination_reason IS NOT NULL))
);
CREATE TABLE contract_rebate_tiers (
    id INTEGER PRIMARY KEY,
    contract_id INTEGER NOT NULL REFERENCES contracts(id),
    threshold_cents INTEGER NOT NULL CHECK (threshold_cents >= 0),
    rebate_basis_points INTEGER NOT NULL
        CHECK (rebate_basis_points BETWEEN 1 AND 10000),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (contract_id, threshold_cents)
);
CREATE TABLE call_off_orders (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    contract_id INTEGER NOT NULL REFERENCES contracts(id),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'placed', 'fulfilled', 'cancelled')),
    required_from TEXT NOT NULL,
    required_to TEXT NOT NULL CHECK (required_to >= required_from),
    site_id INTEGER REFERENCES sites(id),
    hire_id INTEGER UNIQUE REFERENCES hires(id),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    placed_by TEXT,
    placed_at TEXT,
    fulfilled_by TEXT,
    fulfilled_at TEXT,
    cancel_reason TEXT,
    CHECK (status NOT IN ('placed', 'fulfilled') OR placed_at IS NOT NULL),
    CHECK (status != 'fulfilled'
        OR (hire_id IS NOT NULL AND fulfilled_at IS NOT NULL)),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL)
);
CREATE TABLE call_off_lines (
    id INTEGER PRIMARY KEY,
    call_off_order_id INTEGER NOT NULL REFERENCES call_off_orders(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    UNIQUE (call_off_order_id, component_id)
);
CREATE TABLE contract_rebate_accruals (
    id INTEGER PRIMARY KEY,
    contract_id INTEGER NOT NULL REFERENCES contracts(id),
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL CHECK (period_end >= period_start),
    spend_cents INTEGER NOT NULL CHECK (spend_cents >= 0),
    tier_threshold_cents INTEGER,
    rebate_basis_points INTEGER NOT NULL DEFAULT 0
        CHECK (rebate_basis_points BETWEEN 0 AND 10000),
    rebate_cents INTEGER NOT NULL DEFAULT 0 CHECK (rebate_cents >= 0),
    status TEXT NOT NULL DEFAULT 'accrued'
        CHECK (status IN ('accrued', 'credited')),
    invoice_id INTEGER REFERENCES invoices(id),
    credit_note_id INTEGER REFERENCES credit_notes(id),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    credited_by TEXT,
    credited_at TEXT,
    UNIQUE (contract_id, period_start, period_end),
    CHECK (status != 'credited'
        OR (invoice_id IS NOT NULL AND credit_note_id IS NOT NULL
            AND credited_at IS NOT NULL))
);
ALTER TABLE hires ADD COLUMN contract_id INTEGER REFERENCES contracts(id);
ALTER TABLE quotes ADD COLUMN contract_id INTEGER REFERENCES contracts(id);
ALTER TABLE invoices ADD COLUMN contract_id INTEGER REFERENCES contracts(id);
CREATE INDEX idx_contracts_customer ON contracts(customer_id, status);
CREATE INDEX idx_contracts_term ON contracts(status, ends_on);
CREATE INDEX idx_rebate_tiers_contract ON contract_rebate_tiers(contract_id);
CREATE INDEX idx_call_offs_contract ON call_off_orders(contract_id, status);
CREATE INDEX idx_call_off_lines_order ON call_off_lines(call_off_order_id);
CREATE INDEX idx_accruals_contract ON contract_rebate_accruals(contract_id, status);
CREATE INDEX idx_hires_contract ON hires(contract_id);
CREATE INDEX idx_quotes_contract ON quotes(contract_id);
CREATE INDEX idx_invoices_contract ON invoices(contract_id, status, issued_on);
"""
