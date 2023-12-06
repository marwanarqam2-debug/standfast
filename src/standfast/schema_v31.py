"""Migration 31: saved report definitions.

Operators ask the same questions every week -- hires by status,
overdue invoices by customer, stock by category. A saved report
definition names an entity and columns from the closed export
registry allowlist, typed filters, optional grouping and sorting.
It is data, never SQL: no definition can name a table or column
outside the registry, and filter values are always bound
parameters when the report runs.

Definitions are versioned: every edit increments the version and
keeps the previous spec in the history table, so "the Monday
report changed" is answerable. Archiving retires a definition
without deleting its history.
"""

from __future__ import annotations

MIGRATION_31 = """
CREATE TABLE report_definitions (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    entity TEXT NOT NULL,
    columns_json TEXT NOT NULL,
    filters_json TEXT NOT NULL DEFAULT '[]',
    group_by TEXT,
    aggregate_columns_json TEXT NOT NULL DEFAULT '[]',
    sort_by TEXT,
    sort_direction TEXT NOT NULL DEFAULT 'asc'
        CHECK (sort_direction IN ('asc', 'desc')),
    row_limit INTEGER NOT NULL DEFAULT 1000
        CHECK (row_limit BETWEEN 1 AND 10000),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE report_definition_history (
    id INTEGER PRIMARY KEY,
    definition_id INTEGER NOT NULL REFERENCES report_definitions(id),
    version INTEGER NOT NULL CHECK (version >= 1),
    spec_json TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    UNIQUE (definition_id, version)
);
CREATE INDEX idx_report_history_definition
    ON report_definition_history(definition_id, version);
"""
