"""Migration 35: accounting journal (chart, entries, periods).

The journal is a derived double-entry record of money events that
already exist operationally -- issued invoices, payments, credit
notes, hire-purchase and depreciation. Every derived entry carries
a unique ``source_key`` so re-running derivation can never
double-post; the operational tables stay the system of record and
the journal is the accountant's view of them. Amounts are integer
USD cents; each line is one-sided (debit xor credit) and the
service proves debits equal credits before an entry lands.

Periods are calendar months that can be locked: derivation into a
locked month is refused and reported, never silently backdated.
"""

from __future__ import annotations

MIGRATION_35 = """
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
             'accumulated_depreciation', 'customer_deposits',
             'tax_payable', 'wages_payable', 'deductions_payable',
             'hire_revenue', 'interest_income',
             'depreciation_expense', 'payroll_expense')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'archived')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    archived_by TEXT,
    archived_at TEXT,
    CHECK ((status = 'archived') = (archived_at IS NOT NULL))
);
CREATE INDEX idx_accounts_type ON chart_of_accounts(account_type, status);
CREATE TABLE journal_periods (
    id INTEGER PRIMARY KEY,
    period_month TEXT NOT NULL UNIQUE CHECK (length(period_month) = 7),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'locked')),
    locked_by TEXT,
    locked_at TEXT,
    lock_reason TEXT,
    unlocked_by TEXT,
    unlocked_at TEXT,
    unlock_reason TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((status = 'locked') = (locked_at IS NOT NULL))
);
CREATE TABLE journal_entries (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    entry_date TEXT NOT NULL,
    source_type TEXT NOT NULL
        CHECK (source_type IN ('invoice', 'invoice_void', 'payment',
                               'credit_note', 'hp_agreement',
                               'hp_payment', 'hp_settlement',
                               'depreciation', 'pay_run', 'manual')),
    source_id INTEGER,
    source_key TEXT NOT NULL UNIQUE,
    memo TEXT NOT NULL,
    total_cents INTEGER NOT NULL CHECK (total_cents > 0),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((source_type = 'manual') = (source_id IS NULL))
);
CREATE INDEX idx_journal_date ON journal_entries(entry_date, id);
CREATE INDEX idx_journal_source ON journal_entries(source_type, source_id);
CREATE TABLE journal_lines (
    id INTEGER PRIMARY KEY,
    entry_id INTEGER NOT NULL REFERENCES journal_entries(id),
    account_id INTEGER NOT NULL REFERENCES chart_of_accounts(id),
    debit_cents INTEGER NOT NULL DEFAULT 0 CHECK (debit_cents >= 0),
    credit_cents INTEGER NOT NULL DEFAULT 0 CHECK (credit_cents >= 0),
    memo TEXT,
    CHECK ((debit_cents > 0) != (credit_cents > 0))
);
CREATE INDEX idx_journal_lines_entry ON journal_lines(entry_id);
CREATE INDEX idx_journal_lines_account ON journal_lines(account_id, entry_id);
"""
