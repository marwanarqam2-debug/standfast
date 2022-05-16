"""Migration 7: workshop, purchasing and maintenance tables.

Kept in its own module so :mod:`standfast.migrations` stays readable;
the SQL is append-only history exactly like the earlier migrations.
It adds:

* ``components.reorder_point`` and ``vehicles.odometer_km``;
* suppliers and their per-component price list (unit price, lead
  days, minimum order quantity);
* purchase orders with lines, and goods receipts with lines, so a
  partial delivery is a first-class record and over-receipt is
  impossible in the schema as well as in the service;
* repair orders raised against the damaged pool, with the parts they
  consume and their labour/parts costing;
* maintenance schedules for vehicles and yard equipment (interval in
  days and/or kilometres) and the service records that reset them.

Money is integer cents and tax is basis points, as everywhere else.
Totals reconcile in CHECK constraints, so a stored total can never
disagree with its lines.
"""

from __future__ import annotations

MIGRATION_7 = """
ALTER TABLE components ADD COLUMN reorder_point INTEGER NOT NULL
    DEFAULT 0 CHECK (reorder_point >= 0);
ALTER TABLE vehicles ADD COLUMN odometer_km INTEGER NOT NULL
    DEFAULT 0 CHECK (odometer_km >= 0);
CREATE TABLE suppliers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    contact_name TEXT,
    email TEXT,
    phone TEXT,
    address TEXT,
    payment_terms_days INTEGER NOT NULL DEFAULT 30
        CHECK (payment_terms_days BETWEEN 0 AND 365),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive')),
    notes TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE supplier_components (
    id INTEGER PRIMARY KEY,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    supplier_sku TEXT,
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
    lead_days INTEGER NOT NULL DEFAULT 0 CHECK (lead_days >= 0),
    minimum_order_quantity INTEGER NOT NULL DEFAULT 1
        CHECK (minimum_order_quantity > 0),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (supplier_id, component_id)
);
CREATE TABLE purchase_orders (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'sent', 'part_received', 'received',
                          'cancelled')),
    tax_rate_basis_points INTEGER NOT NULL DEFAULT 0
        CHECK (tax_rate_basis_points BETWEEN 0 AND 10000),
    subtotal_cents INTEGER NOT NULL DEFAULT 0 CHECK (subtotal_cents >= 0),
    tax_cents INTEGER NOT NULL DEFAULT 0 CHECK (tax_cents >= 0),
    total_cents INTEGER NOT NULL DEFAULT 0 CHECK (total_cents >= 0),
    expected_on TEXT,
    sent_on TEXT,
    cancelled_on TEXT,
    cancel_reason TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (total_cents = subtotal_cents + tax_cents),
    CHECK (status IN ('draft', 'cancelled') OR sent_on IS NOT NULL),
    CHECK (status != 'cancelled'
           OR (cancel_reason IS NOT NULL AND cancelled_on IS NOT NULL)),
    CHECK (expected_on IS NULL OR sent_on IS NULL
           OR expected_on >= sent_on)
);
CREATE TABLE purchase_order_lines (
    id INTEGER PRIMARY KEY,
    purchase_order_id INTEGER NOT NULL REFERENCES purchase_orders(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    received_quantity INTEGER NOT NULL DEFAULT 0
        CHECK (received_quantity >= 0),
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    created_at TEXT NOT NULL,
    UNIQUE (purchase_order_id, component_id),
    CHECK (received_quantity <= quantity),
    CHECK (amount_cents = quantity * unit_price_cents)
);
CREATE TABLE goods_receipts (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    purchase_order_id INTEGER NOT NULL REFERENCES purchase_orders(id),
    received_on TEXT NOT NULL,
    received_by TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE goods_receipt_lines (
    id INTEGER PRIMARY KEY,
    goods_receipt_id INTEGER NOT NULL REFERENCES goods_receipts(id),
    purchase_order_line_id INTEGER NOT NULL
        REFERENCES purchase_order_lines(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    location_id INTEGER REFERENCES yard_locations(id),
    UNIQUE (goods_receipt_id, purchase_order_line_id)
);
CREATE TABLE repair_orders (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    component_id INTEGER NOT NULL REFERENCES components(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    source TEXT NOT NULL DEFAULT 'stock'
        CHECK (source IN ('hire', 'inspection', 'stock')),
    source_hire_id INTEGER REFERENCES hires(id),
    source_inspection_id INTEGER REFERENCES inspections(id),
    from_location_id INTEGER REFERENCES yard_locations(id),
    to_location_id INTEGER REFERENCES yard_locations(id),
    priority TEXT NOT NULL DEFAULT 'normal'
        CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'in_progress', 'awaiting_parts',
                          'completed', 'scrapped', 'cancelled')),
    outcome TEXT CHECK (outcome IN ('repaired', 'scrapped')),
    fault_description TEXT NOT NULL,
    labour_minutes INTEGER NOT NULL DEFAULT 0 CHECK (labour_minutes >= 0),
    labour_rate_cents_per_hour INTEGER NOT NULL DEFAULT 0
        CHECK (labour_rate_cents_per_hour >= 0),
    labour_cost_cents INTEGER NOT NULL DEFAULT 0
        CHECK (labour_cost_cents >= 0),
    parts_cost_cents INTEGER NOT NULL DEFAULT 0
        CHECK (parts_cost_cents >= 0),
    total_cost_cents INTEGER NOT NULL DEFAULT 0
        CHECK (total_cost_cents >= 0),
    scrap_reason TEXT,
    cancel_reason TEXT,
    notes TEXT,
    raised_on TEXT NOT NULL,
    started_on TEXT,
    completed_on TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (total_cost_cents = labour_cost_cents + parts_cost_cents),
    CHECK ((source = 'hire') = (source_hire_id IS NOT NULL)),
    CHECK ((source = 'inspection') = (source_inspection_id IS NOT NULL)),
    CHECK (status != 'completed'
           OR (outcome = 'repaired' AND completed_on IS NOT NULL)),
    CHECK (status != 'scrapped'
           OR (outcome = 'scrapped' AND completed_on IS NOT NULL
               AND scrap_reason IS NOT NULL)),
    CHECK (outcome IS NULL OR status IN ('completed', 'scrapped')),
    CHECK (status != 'cancelled' OR cancel_reason IS NOT NULL),
    CHECK (completed_on IS NULL OR completed_on >= raised_on),
    CHECK (started_on IS NULL OR started_on >= raised_on)
);
CREATE TABLE repair_parts (
    id INTEGER PRIMARY KEY,
    repair_order_id INTEGER NOT NULL REFERENCES repair_orders(id),
    component_id INTEGER NOT NULL REFERENCES components(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost_cents INTEGER NOT NULL CHECK (unit_cost_cents >= 0),
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    created_at TEXT NOT NULL,
    UNIQUE (repair_order_id, component_id),
    CHECK (amount_cents = quantity * unit_cost_cents)
);
CREATE TABLE maintenance_schedules (
    id INTEGER PRIMARY KEY,
    asset_kind TEXT NOT NULL CHECK (asset_kind IN ('vehicle', 'equipment')),
    vehicle_id INTEGER REFERENCES vehicles(id),
    equipment_name TEXT,
    yard_id INTEGER REFERENCES yards(id),
    service_kind TEXT NOT NULL,
    safety_critical INTEGER NOT NULL DEFAULT 0
        CHECK (safety_critical IN (0, 1)),
    interval_days INTEGER CHECK (interval_days IS NULL OR interval_days > 0),
    interval_km INTEGER CHECK (interval_km IS NULL OR interval_km > 0),
    last_done_on TEXT,
    last_done_km INTEGER CHECK (last_done_km IS NULL OR last_done_km >= 0),
    next_due_on TEXT,
    next_due_km INTEGER CHECK (next_due_km IS NULL OR next_due_km >= 0),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive')),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK ((asset_kind = 'vehicle') = (vehicle_id IS NOT NULL)),
    CHECK ((asset_kind = 'equipment') = (equipment_name IS NOT NULL)),
    CHECK (interval_days IS NOT NULL OR interval_km IS NOT NULL),
    CHECK ((interval_days IS NULL) = (next_due_on IS NULL)),
    CHECK ((interval_km IS NULL) = (next_due_km IS NULL)),
    CHECK (asset_kind = 'vehicle' OR interval_km IS NULL)
);
CREATE TABLE service_records (
    id INTEGER PRIMARY KEY,
    schedule_id INTEGER NOT NULL REFERENCES maintenance_schedules(id),
    serviced_on TEXT NOT NULL,
    odometer_km INTEGER CHECK (odometer_km IS NULL OR odometer_km >= 0),
    performed_by TEXT NOT NULL,
    cost_cents INTEGER NOT NULL DEFAULT 0 CHECK (cost_cents >= 0),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_supplier_components_supplier
    ON supplier_components(supplier_id, status);
CREATE INDEX idx_supplier_components_component
    ON supplier_components(component_id, status);
CREATE INDEX idx_purchase_orders_supplier
    ON purchase_orders(supplier_id, status);
CREATE INDEX idx_purchase_orders_status
    ON purchase_orders(status, expected_on);
CREATE INDEX idx_po_lines_order ON purchase_order_lines(purchase_order_id);
CREATE INDEX idx_po_lines_component ON purchase_order_lines(component_id);
CREATE INDEX idx_goods_receipts_order ON goods_receipts(purchase_order_id);
CREATE INDEX idx_receipt_lines_receipt
    ON goods_receipt_lines(goods_receipt_id);
CREATE INDEX idx_repair_orders_component
    ON repair_orders(component_id, status);
CREATE INDEX idx_repair_orders_status
    ON repair_orders(status, priority, raised_on);
CREATE INDEX idx_repair_parts_order ON repair_parts(repair_order_id);
CREATE INDEX idx_maintenance_vehicle
    ON maintenance_schedules(vehicle_id, status);
CREATE INDEX idx_maintenance_due
    ON maintenance_schedules(status, next_due_on);
CREATE INDEX idx_service_records_schedule
    ON service_records(schedule_id, serviced_on);
"""
