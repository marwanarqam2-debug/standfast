"""Migration 54: damage waiver products, attachments, claims.

A waiver product prices cover as basis points of hire value with
an excess the customer still bears and optional per-claim and
aggregate caps. Attaching snapshots the product terms and the
hire value onto the hire waiver, so later product edits never
rewrite sold cover. Claims record the exact split: damage,
excess applied, offset the waiver absorbs, and what the customer
still pays -- the three always sum to the damage, enforced by
CHECK. One active waiver per hire is a partial unique index.
The journal vocabulary widens for waiver derivation (two system
accounts, two entry source types).
"""

from __future__ import annotations

from standfast.schema_rebuild import rebuild, table_definition, widen
from standfast.schema_v35 import MIGRATION_35

_WAIVER_TABLES = """
CREATE TABLE waiver_products (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    rate_bp INTEGER NOT NULL CHECK (rate_bp BETWEEN 0 AND 10000),
    excess_cents INTEGER NOT NULL DEFAULT 0 CHECK (excess_cents >= 0),
    cap_cents INTEGER CHECK (cap_cents IS NULL OR cap_cents > 0),
    aggregate_cap_cents INTEGER
        CHECK (aggregate_cap_cents IS NULL OR aggregate_cap_cents > 0),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'archived')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (aggregate_cap_cents IS NULL OR cap_cents IS NULL
           OR aggregate_cap_cents >= cap_cents)
);
CREATE TABLE hire_waivers (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    hire_id INTEGER NOT NULL REFERENCES hires(id),
    product_id INTEGER NOT NULL REFERENCES waiver_products(id),
    rate_bp INTEGER NOT NULL CHECK (rate_bp BETWEEN 0 AND 10000),
    excess_cents INTEGER NOT NULL CHECK (excess_cents >= 0),
    cap_cents INTEGER CHECK (cap_cents IS NULL OR cap_cents > 0),
    aggregate_cap_cents INTEGER
        CHECK (aggregate_cap_cents IS NULL OR aggregate_cap_cents > 0),
    hire_value_cents INTEGER NOT NULL CHECK (hire_value_cents >= 0),
    premium_cents INTEGER NOT NULL CHECK (premium_cents >= 0),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'cancelled')),
    attached_by TEXT NOT NULL,
    attached_on TEXT NOT NULL,
    cancelled_by TEXT,
    cancelled_on TEXT,
    cancel_reason TEXT,
    created_at TEXT NOT NULL,
    CHECK ((status = 'cancelled') = (cancelled_on IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancel_reason IS NOT NULL))
);
CREATE UNIQUE INDEX idx_hire_waivers_one_active
    ON hire_waivers(hire_id) WHERE status = 'active';
CREATE TABLE waiver_claims (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    hire_waiver_id INTEGER NOT NULL REFERENCES hire_waivers(id),
    claim_on TEXT NOT NULL,
    damage_cents INTEGER NOT NULL CHECK (damage_cents > 0),
    excess_applied_cents INTEGER NOT NULL CHECK (excess_applied_cents >= 0),
    offset_cents INTEGER NOT NULL CHECK (offset_cents >= 0),
    customer_pays_cents INTEGER NOT NULL CHECK (customer_pays_cents >= 0),
    description TEXT NOT NULL,
    recorded_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (excess_applied_cents + offset_cents + customer_pays_cents
           = damage_cents)
);
CREATE INDEX idx_hire_waivers_hire ON hire_waivers(hire_id, status);
CREATE INDEX idx_waiver_claims_waiver ON waiver_claims(hire_waiver_id, claim_on);
"""

# Widen the journal vocabulary for waiver derivation: two new
# system accounts and two entry source types. The v35 definitions
# first take migration 50's widenings (fixed assets, disposal),
# then this migration's, so the rebuilt tables carry every key.
_CHART = widen(
    widen(
        widen(
            table_definition(MIGRATION_35, "chart_of_accounts"),
            "'accumulated_depreciation', 'customer_deposits',",
            "'fixed_assets', 'accumulated_depreciation', 'customer_deposits',",
        ),
        "'hire_revenue', 'interest_income',",
        "'hire_revenue', 'interest_income', 'disposal_gain_loss', 'waiver_income',",
    ),
    "'depreciation_expense', 'payroll_expense')",
    "'depreciation_expense', 'payroll_expense', 'waiver_claims_expense')",
)
_ENTRIES = widen(
    table_definition(MIGRATION_35, "journal_entries"),
    "'depreciation', 'pay_run', 'manual'",
    "'depreciation', 'pay_run', 'disposal_lot', 'waiver_premium', 'waiver_claim', 'manual'",
)

MIGRATION_54 = (
    _WAIVER_TABLES
    + rebuild(
        "chart_of_accounts",
        _CHART,
        "id, code, name, account_type, normal_balance, system_key, status,"
        " created_by, created_at, archived_by, archived_at",
        "CREATE INDEX idx_accounts_type ON chart_of_accounts(account_type, status);",
        suffix="pre_v54",
    )
    + rebuild(
        "journal_entries",
        _ENTRIES,
        "id, reference, entry_date, source_type, source_id, source_key, memo,"
        " total_cents, created_by, created_at",
        "CREATE INDEX idx_journal_date ON journal_entries(entry_date, id);\n"
        "CREATE INDEX idx_journal_source ON journal_entries(source_type, source_id);",
        suffix="pre_v54",
    )
)
