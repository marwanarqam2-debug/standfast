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

from standfast.schema_v35 import MIGRATION_35

_DISPOSAL_TABLES = """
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
"""


def _table_definition(table: str) -> str:
    """The v35 CREATE TABLE for ``table``, verbatim.

    The journal tables are rebuilt below with widened CHECK
    lists. Deriving the new definition from the v35 text keeps
    one source for the table shape instead of a second copy
    that can drift from the first.
    """
    start = MIGRATION_35.index(f"CREATE TABLE {table} (")
    end = MIGRATION_35.index(");", start) + 2
    return MIGRATION_35[start:end]


def _widen(definition: str, old: str, new: str) -> str:
    if old not in definition:
        raise AssertionError(f"v35 definition no longer contains {old!r}")
    return definition.replace(old, new, 1)


def _rebuild(table: str, definition: str, columns: str, index_sql: str) -> str:
    # Table/column/index are closed literals from this module.
    lines = [
        "PRAGMA legacy_alter_table = ON;",
        f"ALTER TABLE {table} RENAME TO {table}_pre_v50;",
        "PRAGMA legacy_alter_table = OFF;",
        definition,
        f"INSERT INTO {table} ({columns})",
        f"    SELECT {columns} FROM {table}_pre_v50;",  # noqa: S608 - closed literals
        f"DROP TABLE {table}_pre_v50;",
        index_sql,
        "",
    ]
    return "\n".join(lines)


_CHART = _widen(
    _widen(
        _table_definition("chart_of_accounts"),
        "'accumulated_depreciation', 'customer_deposits',",
        "'fixed_assets', 'accumulated_depreciation', 'customer_deposits',",
    ),
    "'hire_revenue', 'interest_income',",
    "'hire_revenue', 'interest_income', 'disposal_gain_loss',",
)
_ENTRIES = _widen(
    _table_definition("journal_entries"),
    "'depreciation', 'pay_run', 'manual'",
    "'depreciation', 'pay_run', 'disposal_lot', 'manual'",
)

MIGRATION_50 = (
    _DISPOSAL_TABLES
    + "-- Widen the journal vocabulary for disposal derivation: two new\n"
    + "-- system accounts and a new entry source type. Both tables are\n"
    + "-- rebuilt with data copied across, following the v34 pattern.\n"
    + _rebuild(
        "chart_of_accounts",
        _CHART,
        "id, code, name, account_type, normal_balance, system_key, status,"
        " created_by, created_at, archived_by, archived_at",
        "CREATE INDEX idx_accounts_type ON chart_of_accounts(account_type, status);",
    )
    + _rebuild(
        "journal_entries",
        _ENTRIES,
        "id, reference, entry_date, source_type, source_id, source_key, memo,"
        " total_cents, created_by, created_at",
        "CREATE INDEX idx_journal_date ON journal_entries(entry_date, id);\n"
        "CREATE INDEX idx_journal_source ON journal_entries(source_type, source_id);",
    )
)
