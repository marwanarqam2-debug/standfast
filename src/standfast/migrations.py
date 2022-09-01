"""Schema migrations: append-only, contiguity-checked by the store.

Split from :mod:`standfast.store` at the schema-history seam: this
module is the record of how the database shape evolved, store.py is
the runtime that applies it. Never edit a shipped migration; add the
next number. A database from a newer Standfast is refused rather than
guessed at.
"""

from __future__ import annotations

from standfast.schema_v7 import MIGRATION_7
from standfast.schema_v8 import MIGRATION_8
from standfast.schema_v9 import MIGRATION_9
from standfast.schema_v10 import MIGRATION_10
from standfast.schema_v11 import MIGRATION_11
from standfast.schema_v12 import MIGRATION_12

# Append-only. Never edit a shipped migration; add the next number.
# Migrations 7-11 live in standfast.schema_v7 .. schema_v12 to keep
# this file readable.
MIGRATIONS: tuple[tuple[int, str], ...] = (
    (
        1,
        """
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            contact_name TEXT,
            email TEXT,
            phone TEXT,
            address TEXT,
            credit_limit_cents INTEGER NOT NULL DEFAULT 0
                CHECK (credit_limit_cents >= 0),
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'on_hold', 'closed')),
            created_at TEXT NOT NULL
        );
        CREATE TABLE sites (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            name TEXT NOT NULL,
            address TEXT,
            access_notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE components (
            id INTEGER PRIMARY KEY,
            sku TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            description TEXT,
            stock_total INTEGER NOT NULL DEFAULT 0 CHECK (stock_total >= 0),
            stock_damaged INTEGER NOT NULL DEFAULT 0 CHECK (stock_damaged >= 0),
            stock_lost INTEGER NOT NULL DEFAULT 0 CHECK (stock_lost >= 0),
            weekly_hire_rate_cents INTEGER NOT NULL DEFAULT 0
                CHECK (weekly_hire_rate_cents >= 0),
            replacement_cost_cents INTEGER NOT NULL DEFAULT 0
                CHECK (replacement_cost_cents >= 0),
            weight_grams INTEGER NOT NULL DEFAULT 0 CHECK (weight_grams >= 0),
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'retired')),
            created_at TEXT NOT NULL
        );
        CREATE TABLE hires (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            site_id INTEGER REFERENCES sites(id),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'reserved', 'on_hire', 'off_hired',
                                  'closed', 'cancelled')),
            start_date TEXT NOT NULL,
            expected_end_date TEXT NOT NULL,
            actual_end_date TEXT,
            deposit_cents INTEGER NOT NULL DEFAULT 0 CHECK (deposit_cents >= 0),
            notes TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE hire_lines (
            id INTEGER PRIMARY KEY,
            hire_id INTEGER NOT NULL REFERENCES hires(id),
            component_id INTEGER NOT NULL REFERENCES components(id),
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            weekly_rate_cents INTEGER NOT NULL CHECK (weekly_rate_cents >= 0),
            returned_quantity INTEGER NOT NULL DEFAULT 0
                CHECK (returned_quantity >= 0),
            damaged_quantity INTEGER NOT NULL DEFAULT 0
                CHECK (damaged_quantity >= 0),
            lost_quantity INTEGER NOT NULL DEFAULT 0 CHECK (lost_quantity >= 0),
            UNIQUE (hire_id, component_id)
        );
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY,
            actor TEXT NOT NULL,
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id INTEGER,
            detail TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        CREATE INDEX idx_sites_customer ON sites(customer_id);
        CREATE INDEX idx_hires_customer ON hires(customer_id);
        CREATE INDEX idx_hires_status ON hires(status);
        CREATE INDEX idx_hire_lines_hire ON hire_lines(hire_id);
        CREATE INDEX idx_hire_lines_component ON hire_lines(component_id);
        CREATE INDEX idx_audit_entity ON audit_log(entity_type, entity_id);
        """,
    ),
    (
        2,
        """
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
            c.stock_total - c.stock_damaged - c.stock_lost - COALESCE((
                SELECT SUM(hl.quantity - hl.returned_quantity
                           - hl.damaged_quantity - hl.lost_quantity)
                FROM hire_lines hl
                JOIN hires h ON h.id = hl.hire_id
                WHERE hl.component_id = c.id
                  AND h.status IN ('reserved', 'on_hire')
            ), 0) AS available
        FROM components c;
        """,
    ),
    (
        3,
        """
        CREATE TABLE crews (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'inactive')),
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE crew_members (
            id INTEGER PRIMARY KEY,
            crew_id INTEGER NOT NULL REFERENCES crews(id),
            name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'scaffolder'
                CHECK (role IN ('supervisor', 'advanced', 'scaffolder',
                                'labourer', 'driver')),
            phone TEXT,
            active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
            created_at TEXT NOT NULL,
            UNIQUE (crew_id, name)
        );
        CREATE TABLE vehicles (
            id INTEGER PRIMARY KEY,
            registration TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL DEFAULT 'truck'
                CHECK (kind IN ('truck', 'flatbed', 'van', 'pickup', 'other')),
            capacity_kg INTEGER NOT NULL DEFAULT 0 CHECK (capacity_kg >= 0),
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'maintenance', 'retired')),
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE jobs (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL
                CHECK (kind IN ('erect', 'dismantle', 'inspect', 'deliver',
                                'collect', 'repair')),
            hire_id INTEGER REFERENCES hires(id),
            customer_id INTEGER REFERENCES customers(id),
            site_id INTEGER REFERENCES sites(id),
            crew_id INTEGER REFERENCES crews(id),
            vehicle_id INTEGER REFERENCES vehicles(id),
            scheduled_date TEXT NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL CHECK (end_time > start_time),
            status TEXT NOT NULL DEFAULT 'scheduled'
                CHECK (status IN ('scheduled', 'in_progress', 'completed',
                                  'cancelled')),
            notes TEXT,
            cancel_reason TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            started_at TEXT,
            completed_at TEXT
        );
        CREATE TABLE inspections (
            id INTEGER PRIMARY KEY,
            hire_id INTEGER NOT NULL REFERENCES hires(id),
            job_id INTEGER REFERENCES jobs(id),
            inspector TEXT NOT NULL,
            inspected_on TEXT NOT NULL,
            result TEXT NOT NULL CHECK (result IN ('pass', 'fail', 'advisory')),
            next_due_date TEXT NOT NULL CHECK (next_due_date > inspected_on),
            override_reason TEXT,
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE inspection_defects (
            id INTEGER PRIMARY KEY,
            inspection_id INTEGER NOT NULL REFERENCES inspections(id),
            description TEXT NOT NULL,
            severity TEXT NOT NULL CHECK (severity IN ('minor', 'major', 'critical')),
            status TEXT NOT NULL DEFAULT 'open'
                CHECK (status IN ('open', 'resolved')),
            resolved_at TEXT,
            resolved_by TEXT,
            resolution_note TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX idx_crew_members_crew ON crew_members(crew_id);
        CREATE INDEX idx_jobs_date_status ON jobs(scheduled_date, status);
        CREATE INDEX idx_jobs_crew_date ON jobs(crew_id, scheduled_date);
        CREATE INDEX idx_jobs_vehicle_date ON jobs(vehicle_id, scheduled_date);
        CREATE INDEX idx_jobs_hire ON jobs(hire_id);
        CREATE INDEX idx_inspections_hire ON inspections(hire_id, inspected_on);
        CREATE INDEX idx_inspections_due ON inspections(next_due_date);
        CREATE INDEX idx_defects_inspection ON inspection_defects(inspection_id, status);
        """,
    ),
    (
        4,
        """
        ALTER TABLE customers ADD COLUMN payment_terms_days INTEGER NOT NULL
            DEFAULT 30 CHECK (payment_terms_days BETWEEN 0 AND 365);
        CREATE TABLE invoices (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            hire_id INTEGER REFERENCES hires(id),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'issued', 'void')),
            issued_on TEXT,
            due_on TEXT,
            payment_terms_days INTEGER NOT NULL DEFAULT 30
                CHECK (payment_terms_days BETWEEN 0 AND 365),
            tax_rate_basis_points INTEGER NOT NULL DEFAULT 0
                CHECK (tax_rate_basis_points BETWEEN 0 AND 10000),
            subtotal_cents INTEGER NOT NULL DEFAULT 0 CHECK (subtotal_cents >= 0),
            tax_cents INTEGER NOT NULL DEFAULT 0 CHECK (tax_cents >= 0),
            deposit_applied_cents INTEGER NOT NULL DEFAULT 0
                CHECK (deposit_applied_cents >= 0),
            total_cents INTEGER NOT NULL DEFAULT 0,
            notes TEXT,
            void_reason TEXT,
            voided_on TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            CHECK (total_cents = subtotal_cents + tax_cents - deposit_applied_cents),
            CHECK (status != 'issued' OR (issued_on IS NOT NULL AND due_on IS NOT NULL
                                          AND due_on >= issued_on)),
            CHECK (status != 'void' OR void_reason IS NOT NULL)
        );
        CREATE TABLE invoice_lines (
            id INTEGER PRIMARY KEY,
            invoice_id INTEGER NOT NULL REFERENCES invoices(id),
            hire_line_id INTEGER REFERENCES hire_lines(id),
            kind TEXT NOT NULL
                CHECK (kind IN ('hire', 'damage', 'loss', 'transport', 'manual')),
            description TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            weeks INTEGER NOT NULL DEFAULT 1 CHECK (weeks > 0),
            unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
            amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
            created_at TEXT NOT NULL,
            CHECK (amount_cents = quantity * weeks * unit_price_cents)
        );
        CREATE TABLE payments (
            id INTEGER PRIMARY KEY,
            invoice_id INTEGER NOT NULL REFERENCES invoices(id),
            paid_on TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            method TEXT NOT NULL DEFAULT 'bank_transfer'
                CHECK (method IN ('bank_transfer', 'card', 'cash', 'cheque', 'other')),
            reference TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE credit_notes (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            invoice_id INTEGER NOT NULL REFERENCES invoices(id),
            issued_on TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            reason TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX idx_invoices_customer ON invoices(customer_id, status);
        CREATE INDEX idx_invoices_hire ON invoices(hire_id, status);
        CREATE INDEX idx_invoices_due ON invoices(status, due_on);
        CREATE INDEX idx_invoice_lines_invoice ON invoice_lines(invoice_id);
        CREATE INDEX idx_invoice_lines_hire_line ON invoice_lines(hire_line_id);
        CREATE INDEX idx_payments_invoice ON payments(invoice_id, paid_on);
        CREATE INDEX idx_credit_notes_invoice ON credit_notes(invoice_id, issued_on);
        """,
    ),
    (
        5,
        """
        CREATE TABLE quotes (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            site_id INTEGER REFERENCES sites(id),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'sent', 'accepted', 'rejected',
                                  'expired', 'converted')),
            valid_until TEXT NOT NULL,
            hire_start_date TEXT NOT NULL,
            hire_end_date TEXT NOT NULL CHECK (hire_end_date >= hire_start_date),
            hire_weeks INTEGER NOT NULL CHECK (hire_weeks > 0),
            deposit_cents INTEGER NOT NULL DEFAULT 0 CHECK (deposit_cents >= 0),
            tax_rate_basis_points INTEGER NOT NULL DEFAULT 0
                CHECK (tax_rate_basis_points BETWEEN 0 AND 10000),
            subtotal_cents INTEGER NOT NULL DEFAULT 0 CHECK (subtotal_cents >= 0),
            tax_cents INTEGER NOT NULL DEFAULT 0 CHECK (tax_cents >= 0),
            total_cents INTEGER NOT NULL DEFAULT 0 CHECK (total_cents >= 0),
            design_json TEXT,
            notes TEXT,
            sent_on TEXT,
            accepted_on TEXT,
            rejected_on TEXT,
            expired_on TEXT,
            converted_on TEXT,
            converted_hire_id INTEGER UNIQUE REFERENCES hires(id),
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            CHECK (total_cents = subtotal_cents + tax_cents),
            CHECK (status != 'converted' OR converted_hire_id IS NOT NULL),
            CHECK (converted_hire_id IS NULL OR status = 'converted'),
            CHECK (status NOT IN ('sent', 'accepted', 'converted')
                   OR sent_on IS NOT NULL),
            CHECK (status NOT IN ('accepted', 'converted')
                   OR accepted_on IS NOT NULL),
            CHECK (accepted_on IS NULL OR sent_on IS NULL
                   OR accepted_on >= sent_on),
            CHECK (rejected_on IS NULL OR sent_on IS NULL
                   OR rejected_on >= sent_on)
        );
        CREATE TABLE quote_lines (
            id INTEGER PRIMARY KEY,
            quote_id INTEGER NOT NULL REFERENCES quotes(id),
            component_id INTEGER REFERENCES components(id),
            kind TEXT NOT NULL
                CHECK (kind IN ('component', 'transport', 'erection',
                                'dismantle', 'manual')),
            sku TEXT,
            description TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            weeks INTEGER NOT NULL DEFAULT 1 CHECK (weeks > 0),
            weekly_rate_cents INTEGER NOT NULL CHECK (weekly_rate_cents >= 0),
            amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
            created_at TEXT NOT NULL,
            CHECK (amount_cents = quantity * weeks * weekly_rate_cents),
            CHECK ((kind = 'component') = (component_id IS NOT NULL)),
            CHECK ((kind = 'component') = (sku IS NOT NULL))
        );
        CREATE INDEX idx_quotes_customer ON quotes(customer_id, status);
        CREATE INDEX idx_quotes_status ON quotes(status, valid_until);
        CREATE INDEX idx_quote_lines_quote ON quote_lines(quote_id);
        CREATE INDEX idx_quote_lines_component ON quote_lines(component_id);
        """,
    ),
    (
        6,
        """
        CREATE TABLE yards (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            address TEXT,
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'closed')),
            notes TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE yard_locations (
            id INTEGER PRIMARY KEY,
            yard_id INTEGER NOT NULL REFERENCES yards(id),
            code TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'bay'
                CHECK (kind IN ('bay', 'rack', 'quarantine')),
            capacity_units INTEGER NOT NULL DEFAULT 0
                CHECK (capacity_units >= 0),
            status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'blocked', 'closed')),
            notes TEXT,
            created_at TEXT NOT NULL,
            UNIQUE (yard_id, code)
        );
        CREATE TABLE component_locations (
            id INTEGER PRIMARY KEY,
            component_id INTEGER NOT NULL REFERENCES components(id),
            location_id INTEGER NOT NULL REFERENCES yard_locations(id),
            condition_pool TEXT NOT NULL DEFAULT 'serviceable'
                CHECK (condition_pool IN ('serviceable', 'damaged')),
            quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
            updated_at TEXT NOT NULL,
            UNIQUE (component_id, location_id, condition_pool)
        );
        ALTER TABLE vehicles ADD COLUMN payload_kg INTEGER NOT NULL
            DEFAULT 0 CHECK (payload_kg >= 0);
        ALTER TABLE vehicles ADD COLUMN volume_litres INTEGER NOT NULL
            DEFAULT 0 CHECK (volume_litres >= 0);
        UPDATE vehicles SET payload_kg = capacity_kg;
        CREATE TABLE deliveries (
            id INTEGER PRIMARY KEY,
            reference TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL
                CHECK (kind IN ('delivery', 'collection', 'transfer')),
            hire_id INTEGER REFERENCES hires(id),
            job_id INTEGER REFERENCES jobs(id),
            vehicle_id INTEGER REFERENCES vehicles(id),
            driver_member_id INTEGER REFERENCES crew_members(id),
            from_yard_id INTEGER REFERENCES yards(id),
            to_yard_id INTEGER REFERENCES yards(id),
            scheduled_date TEXT NOT NULL,
            window_start TEXT NOT NULL,
            window_end TEXT NOT NULL CHECK (window_end > window_start),
            status TEXT NOT NULL DEFAULT 'planned'
                CHECK (status IN ('planned', 'loaded', 'in_transit',
                                  'delivered', 'failed', 'cancelled')),
            distance_metres INTEGER NOT NULL DEFAULT 0
                CHECK (distance_metres >= 0),
            base_rate_cents INTEGER NOT NULL DEFAULT 0
                CHECK (base_rate_cents >= 0),
            per_km_rate_cents INTEGER NOT NULL DEFAULT 0
                CHECK (per_km_rate_cents >= 0),
            waiting_block_cents INTEGER NOT NULL DEFAULT 0
                CHECK (waiting_block_cents >= 0),
            waiting_minutes INTEGER NOT NULL DEFAULT 0
                CHECK (waiting_minutes >= 0),
            distance_charge_cents INTEGER NOT NULL DEFAULT 0
                CHECK (distance_charge_cents >= 0),
            waiting_charge_cents INTEGER NOT NULL DEFAULT 0
                CHECK (waiting_charge_cents >= 0),
            charge_cents INTEGER NOT NULL DEFAULT 0 CHECK (charge_cents >= 0),
            received_by TEXT,
            delivered_at TEXT,
            loaded_at TEXT,
            dispatched_at TEXT,
            failed_reason TEXT,
            cancel_reason TEXT,
            notes TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            CHECK (charge_cents = base_rate_cents + distance_charge_cents
                                  + waiting_charge_cents),
            CHECK (kind = 'transfer' OR hire_id IS NOT NULL),
            CHECK (kind != 'transfer' OR (from_yard_id IS NOT NULL
                                          AND to_yard_id IS NOT NULL
                                          AND from_yard_id != to_yard_id)),
            CHECK (status != 'delivered' OR (received_by IS NOT NULL
                                             AND delivered_at IS NOT NULL)),
            CHECK (status != 'failed' OR failed_reason IS NOT NULL),
            CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL)
        );
        CREATE TABLE delivery_lines (
            id INTEGER PRIMARY KEY,
            delivery_id INTEGER NOT NULL REFERENCES deliveries(id),
            component_id INTEGER NOT NULL REFERENCES components(id),
            hire_line_id INTEGER REFERENCES hire_lines(id),
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            loaded_quantity INTEGER NOT NULL DEFAULT 0
                CHECK (loaded_quantity >= 0),
            delivered_quantity INTEGER NOT NULL DEFAULT 0
                CHECK (delivered_quantity >= 0),
            condition_notes TEXT,
            UNIQUE (delivery_id, component_id),
            CHECK (loaded_quantity <= quantity),
            CHECK (delivered_quantity <= loaded_quantity)
        );
        CREATE INDEX idx_yard_locations_yard ON yard_locations(yard_id, status);
        CREATE INDEX idx_component_locations_component
            ON component_locations(component_id, condition_pool);
        CREATE INDEX idx_component_locations_location
            ON component_locations(location_id);
        CREATE INDEX idx_deliveries_date_status
            ON deliveries(scheduled_date, status);
        CREATE INDEX idx_deliveries_hire ON deliveries(hire_id, status);
        CREATE INDEX idx_deliveries_vehicle
            ON deliveries(vehicle_id, scheduled_date, status);
        CREATE INDEX idx_deliveries_driver
            ON deliveries(driver_member_id, scheduled_date, status);
        CREATE INDEX idx_deliveries_job ON deliveries(job_id);
        CREATE INDEX idx_delivery_lines_delivery ON delivery_lines(delivery_id);
        CREATE INDEX idx_delivery_lines_component
            ON delivery_lines(component_id);
        """,
    ),
    (7, MIGRATION_7),
    (8, MIGRATION_8),
    (9, MIGRATION_9),
    (10, MIGRATION_10),
    (11, MIGRATION_11),
    (12, MIGRATION_12),
)
