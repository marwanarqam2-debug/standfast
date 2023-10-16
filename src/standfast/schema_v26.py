"""Migration 26: hire-purchase (rent-to-own) agreements.

An agreement sells pooled components to a customer over monthly
instalments: deposit up front, the financed balance amortised at a
stated annual rate, ownership transferring when the schedule is paid
in full. While an agreement is active or defaulted its units are
committed stock -- promised to that customer, not available to hire
-- so the availability view grows an ``hp_committed`` column and
subtracts it exactly like hire commitments. Completion writes the
units out of owned stock; repossession returns them to the pool.

The schedule rows freeze principal/interest per instalment at
activation terms; payments allocate oldest-first into ``paid_cents``
so arrears are a sum over due rows, never a recomputation.
"""

from __future__ import annotations

MIGRATION_26 = """
CREATE TABLE hp_agreements (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'completed', 'settled',
                          'defaulted', 'repossessed', 'cancelled')),
    start_on TEXT NOT NULL,
    term_months INTEGER NOT NULL CHECK (term_months BETWEEN 1 AND 120),
    deposit_cents INTEGER NOT NULL DEFAULT 0 CHECK (deposit_cents >= 0),
    cash_price_cents INTEGER NOT NULL DEFAULT 0 CHECK (cash_price_cents >= 0),
    financed_cents INTEGER NOT NULL DEFAULT 0 CHECK (financed_cents >= 0),
    interest_rate_bp INTEGER NOT NULL DEFAULT 0
        CHECK (interest_rate_bp BETWEEN 0 AND 10000),
    total_interest_cents INTEGER NOT NULL DEFAULT 0
        CHECK (total_interest_cents >= 0),
    total_payable_cents INTEGER NOT NULL DEFAULT 0
        CHECK (total_payable_cents >= 0),
    instalment_cents INTEGER NOT NULL DEFAULT 0 CHECK (instalment_cents >= 0),
    notes TEXT,
    activated_on TEXT,
    completed_on TEXT,
    settled_on TEXT,
    settlement_cents INTEGER CHECK (settlement_cents IS NULL OR settlement_cents >= 0),
    rebate_cents INTEGER CHECK (rebate_cents IS NULL OR rebate_cents >= 0),
    defaulted_on TEXT,
    default_reason TEXT,
    repossessed_on TEXT,
    repossession_reason TEXT,
    cancelled_on TEXT,
    cancel_reason TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (financed_cents = cash_price_cents - deposit_cents),
    CHECK (total_payable_cents = financed_cents + total_interest_cents),
    CHECK ((status = 'draft') = (activated_on IS NULL)
           OR status = 'cancelled'),
    CHECK ((status = 'completed') = (completed_on IS NOT NULL)),
    CHECK ((status = 'settled') = (settled_on IS NOT NULL)),
    CHECK ((status = 'repossessed') = (repossessed_on IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancelled_on IS NOT NULL))
);
CREATE INDEX idx_hp_agreements_customer ON hp_agreements(customer_id, status);
CREATE TABLE hp_lines (
    id INTEGER PRIMARY KEY,
    agreement_id INTEGER NOT NULL REFERENCES hp_agreements(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
    line_total_cents INTEGER NOT NULL CHECK (line_total_cents >= 0),
    damaged_on_repossession INTEGER NOT NULL DEFAULT 0
        CHECK (damaged_on_repossession >= 0),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (agreement_id, component_id),
    CHECK (line_total_cents = quantity * unit_price_cents),
    CHECK (damaged_on_repossession <= quantity)
);
CREATE INDEX idx_hp_lines_component ON hp_lines(component_id);
CREATE TABLE hp_schedule (
    id INTEGER PRIMARY KEY,
    agreement_id INTEGER NOT NULL REFERENCES hp_agreements(id),
    instalment_no INTEGER NOT NULL CHECK (instalment_no > 0),
    due_on TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    principal_cents INTEGER NOT NULL CHECK (principal_cents >= 0),
    interest_cents INTEGER NOT NULL CHECK (interest_cents >= 0),
    balance_after_cents INTEGER NOT NULL CHECK (balance_after_cents >= 0),
    paid_cents INTEGER NOT NULL DEFAULT 0 CHECK (paid_cents >= 0),
    UNIQUE (agreement_id, instalment_no),
    CHECK (amount_cents = principal_cents + interest_cents),
    CHECK (paid_cents <= amount_cents)
);
CREATE INDEX idx_hp_schedule_due ON hp_schedule(agreement_id, due_on);
CREATE TABLE hp_payments (
    id INTEGER PRIMARY KEY,
    agreement_id INTEGER NOT NULL REFERENCES hp_agreements(id),
    kind TEXT NOT NULL CHECK (kind IN ('deposit', 'instalment', 'settlement')),
    paid_on TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    method TEXT NOT NULL DEFAULT 'bank'
        CHECK (method IN ('cash', 'bank', 'card', 'cheque', 'other')),
    reference_text TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_hp_payments_agreement ON hp_payments(agreement_id, paid_on, id);
DROP VIEW component_availability;
CREATE VIEW component_availability AS
SELECT c.*,
    COALESCE((
        SELECT SUM(hl.quantity - hl.returned_quantity
                   - hl.damaged_quantity - hl.lost_quantity)
        FROM hire_lines hl
        JOIN hires h ON h.id = hl.hire_id
        WHERE hl.component_id = c.id
          AND h.status IN ('reserved', 'on_hire')
    ), 0) AS committed,
    COALESCE((
        SELECT SUM(x.received_quantity - x.returned_quantity
                   - x.written_off_quantity)
        FROM cross_hire_orders x
        WHERE x.component_id = c.id
          AND x.status IN ('part_received', 'received', 'part_returned')
    ), 0) AS cross_hired,
    COALESCE((
        SELECT SUM(l.quantity)
        FROM hp_lines l
        JOIN hp_agreements a ON a.id = l.agreement_id
        WHERE l.component_id = c.id
          AND a.status IN ('active', 'defaulted')
    ), 0) AS hp_committed,
    c.stock_total - c.stock_damaged - c.stock_lost - COALESCE((
        SELECT SUM(hl.quantity - hl.returned_quantity
                   - hl.damaged_quantity - hl.lost_quantity)
        FROM hire_lines hl
        JOIN hires h ON h.id = hl.hire_id
        WHERE hl.component_id = c.id
          AND h.status IN ('reserved', 'on_hire')
    ), 0) - COALESCE((
        SELECT SUM(l.quantity)
        FROM hp_lines l
        JOIN hp_agreements a ON a.id = l.agreement_id
        WHERE l.component_id = c.id
          AND a.status IN ('active', 'defaulted')
    ), 0) AS owned_available,
    c.stock_total - c.stock_damaged - c.stock_lost
    + COALESCE((
        SELECT SUM(x.received_quantity - x.returned_quantity
                   - x.written_off_quantity)
        FROM cross_hire_orders x
        WHERE x.component_id = c.id
          AND x.status IN ('part_received', 'received', 'part_returned')
    ), 0)
    - COALESCE((
        SELECT SUM(hl.quantity - hl.returned_quantity
                   - hl.damaged_quantity - hl.lost_quantity)
        FROM hire_lines hl
        JOIN hires h ON h.id = hl.hire_id
        WHERE hl.component_id = c.id
          AND h.status IN ('reserved', 'on_hire')
    ), 0) - COALESCE((
        SELECT SUM(l.quantity)
        FROM hp_lines l
        JOIN hp_agreements a ON a.id = l.agreement_id
        WHERE l.component_id = c.id
          AND a.status IN ('active', 'defaulted')
    ), 0) AS available
FROM components c;
"""
