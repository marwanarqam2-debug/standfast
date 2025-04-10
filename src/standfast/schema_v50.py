"""Migration 50: asset disposal lots and recorded bids.

A lot is a sale the yard runs itself: assets and component
quantities gathered under a reserve price, bids recorded as they
arrive, award segregated from whoever created the lot. Nothing
moves while a lot is draft or open -- stock and the asset
register change only at award, atomically, so an unsold lot
returns everything by doing nothing. Proceeds, book value and
gain/loss are snapshotted on the lot at award; settlement (the
money arriving) is a separate stated step, and the journal
derives from settled lots.
"""

from __future__ import annotations

MIGRATION_50 = """
CREATE TABLE disposal_lots (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'open', 'awarded', 'unsold',
                          'cancelled', 'settled')),
    reserve_cents INTEGER NOT NULL DEFAULT 0 CHECK (reserve_cents >= 0),
    opens_on TEXT,
    closes_on TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    awarded_bid_id INTEGER REFERENCES disposal_bids(id),
    awarded_by TEXT,
    awarded_on TEXT,
    proceeds_cents INTEGER CHECK (proceeds_cents IS NULL OR proceeds_cents >= 0),
    book_value_cents INTEGER CHECK (book_value_cents IS NULL OR book_value_cents >= 0),
    cost_cents INTEGER CHECK (cost_cents IS NULL OR cost_cents >= 0),
    accumulated_cents INTEGER
        CHECK (accumulated_cents IS NULL OR accumulated_cents >= 0),
    gain_loss_cents INTEGER,
    settled_on TEXT,
    settled_by TEXT,
    payment_reference TEXT,
    cancel_reason TEXT,
    notes TEXT,
    CHECK (opens_on IS NULL OR closes_on IS NULL OR closes_on >= opens_on),
    CHECK (status != 'open' OR (opens_on IS NOT NULL AND closes_on IS NOT NULL)),
    CHECK (status NOT IN ('awarded', 'settled')
           OR (awarded_bid_id IS NOT NULL AND awarded_by IS NOT NULL
               AND awarded_on IS NOT NULL AND proceeds_cents IS NOT NULL
               AND book_value_cents IS NOT NULL AND gain_loss_cents IS NOT NULL)),
    CHECK (status != 'settled'
           OR (settled_on IS NOT NULL AND settled_by IS NOT NULL
               AND payment_reference IS NOT NULL)),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL),
    CHECK (settled_on IS NULL OR awarded_on IS NULL OR settled_on >= awarded_on)
);
CREATE INDEX idx_disposal_lots_status ON disposal_lots(status, closes_on);

CREATE TABLE disposal_lot_items (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL REFERENCES disposal_lots(id),
    asset_id INTEGER REFERENCES assets(id),
    component_id INTEGER REFERENCES components(id),
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    description TEXT NOT NULL,
    book_value_cents INTEGER NOT NULL DEFAULT 0 CHECK (book_value_cents >= 0),
    cost_cents INTEGER NOT NULL DEFAULT 0 CHECK (cost_cents >= 0),
    accumulated_cents INTEGER NOT NULL DEFAULT 0 CHECK (accumulated_cents >= 0),
    allocated_proceeds_cents INTEGER
        CHECK (allocated_proceeds_cents IS NULL OR allocated_proceeds_cents >= 0),
    created_at TEXT NOT NULL,
    CHECK ((asset_id IS NULL) != (component_id IS NULL)),
    CHECK (asset_id IS NULL OR quantity = 1)
);
CREATE INDEX idx_disposal_items_lot ON disposal_lot_items(lot_id, id);
CREATE INDEX idx_disposal_items_asset ON disposal_lot_items(asset_id);

CREATE TABLE disposal_bids (
    id INTEGER PRIMARY KEY,
    lot_id INTEGER NOT NULL REFERENCES disposal_lots(id),
    bidder_name TEXT NOT NULL,
    bidder_email TEXT,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    bid_on TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'withdrawn')),
    recorded_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    withdrawn_by TEXT,
    withdrawn_reason TEXT,
    CHECK ((status = 'withdrawn') = (withdrawn_reason IS NOT NULL))
);
CREATE INDEX idx_disposal_bids_lot ON disposal_bids(lot_id, status, amount_cents);

-- Widen the journal vocabulary for disposal derivation: two new
-- system accounts and a new entry source type. Both tables are
-- rebuilt with data copied across, following the v34 pattern.
PRAGMA legacy_alter_table = ON;
ALTER TABLE chart_of_accounts RENAME TO chart_of_accounts_pre_v50;
PRAGMA legacy_alter_table = OFF;
CREATE TABLE chart_of_accounts (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    account_type TEXT NOT NULL
        CHECK (account_type IN ('asset', 'liability', 'equity',
                                'revenue', 'expense')),
    normal_balance TEXT NOT NULL
        CHECK (normal_balance IN ('debit', 'credit')),
    system_key TEXT UNIQUE
        CHECK (system_key IS NULL OR system_key IN
            ('cash', 'accounts_receivable', 'hp_receivable',
             'fixed_assets', 'accumulated_depreciation',
             'customer_deposits', 'tax_payable', 'wages_payable',
             'deductions_payable', 'hire_revenue', 'interest_income',
             'disposal_gain_loss', 'depreciation_expense',
             'payroll_expense')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'archived')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    archived_by TEXT,
    archived_at TEXT,
    CHECK ((status = 'archived') = (archived_at IS NOT NULL))
);
INSERT INTO chart_of_accounts (id, code, name, account_type,
    normal_balance, system_key, status, created_by, created_at,
    archived_by, archived_at)
    SELECT id, code, name, account_type, normal_balance, system_key,
           status, created_by, created_at, archived_by, archived_at
    FROM chart_of_accounts_pre_v50;
DROP TABLE chart_of_accounts_pre_v50;
CREATE INDEX idx_accounts_type ON chart_of_accounts(account_type, status);

PRAGMA legacy_alter_table = ON;
ALTER TABLE journal_entries RENAME TO journal_entries_pre_v50;
PRAGMA legacy_alter_table = OFF;
CREATE TABLE journal_entries (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    entry_date TEXT NOT NULL,
    source_type TEXT NOT NULL
        CHECK (source_type IN ('invoice', 'invoice_void', 'payment',
                               'credit_note', 'hp_agreement',
                               'hp_payment', 'hp_settlement',
                               'depreciation', 'pay_run', 'disposal_lot',
                               'manual')),
    source_id INTEGER,
    source_key TEXT NOT NULL UNIQUE,
    memo TEXT NOT NULL,
    total_cents INTEGER NOT NULL CHECK (total_cents > 0),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((source_type = 'manual') = (source_id IS NULL))
);
INSERT INTO journal_entries (id, reference, entry_date, source_type,
    source_id, source_key, memo, total_cents, created_by, created_at)
    SELECT id, reference, entry_date, source_type, source_id,
           source_key, memo, total_cents, created_by, created_at
    FROM journal_entries_pre_v50;
DROP TABLE journal_entries_pre_v50;
CREATE INDEX idx_journal_date ON journal_entries(entry_date, id);
CREATE INDEX idx_journal_source ON journal_entries(source_type, source_id);
"""
