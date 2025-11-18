"""Migration 58: data-quality rules, runs and violations.

A rule is a named, severity-rated instance of one closed check
kind -- never arbitrary SQL. Running the enabled rules stores
one run row and one violation row per offending record, with
the entity reference snapshotted, so trend reporting compares
runs even after records are fixed or renamed. Violations are
evidence about a moment; fixing the data does not rewrite past
runs. Rules can be disabled without deleting their history.
"""

MIGRATION_58 = """
CREATE TABLE data_quality_rules (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    check_kind TEXT NOT NULL
        CHECK (check_kind IN (
            'customer_missing_email', 'customer_missing_phone',
            'site_missing_address', 'component_zero_replacement_cost',
            'component_missing_weight', 'component_zero_hire_rate',
            'crew_member_missing_rate', 'supplier_missing_email',
            'vehicle_missing_payload', 'stale_draft_hire',
            'stale_draft_quote', 'hire_without_site')),
    severity TEXT NOT NULL DEFAULT 'warning'
        CHECK (severity IN ('info', 'warning', 'error', 'critical')),
    threshold_days INTEGER
        CHECK (threshold_days IS NULL OR threshold_days >= 0),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    description TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (check_kind NOT IN ('stale_draft_hire', 'stale_draft_quote')
           OR threshold_days IS NOT NULL)
);
CREATE INDEX idx_dq_rules_enabled ON data_quality_rules(enabled, check_kind);

CREATE TABLE data_quality_runs (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    run_on TEXT NOT NULL,
    actor TEXT NOT NULL,
    rules_evaluated INTEGER NOT NULL CHECK (rules_evaluated >= 0),
    violation_count INTEGER NOT NULL CHECK (violation_count >= 0),
    critical_count INTEGER NOT NULL CHECK (critical_count >= 0),
    error_count INTEGER NOT NULL CHECK (error_count >= 0),
    warning_count INTEGER NOT NULL CHECK (warning_count >= 0),
    info_count INTEGER NOT NULL CHECK (info_count >= 0),
    created_at TEXT NOT NULL
);
CREATE INDEX idx_dq_runs_run_on ON data_quality_runs(run_on, id);

CREATE TABLE data_quality_violations (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES data_quality_runs(id),
    rule_id INTEGER NOT NULL REFERENCES data_quality_rules(id),
    entity_kind TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    entity_reference TEXT NOT NULL,
    severity TEXT NOT NULL
        CHECK (severity IN ('info', 'warning', 'error', 'critical')),
    detail TEXT NOT NULL,
    observed_value INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE (run_id, rule_id, entity_kind, entity_id)
);
CREATE INDEX idx_dq_violations_run
    ON data_quality_violations(run_id, severity, entity_kind);
CREATE INDEX idx_dq_violations_entity
    ON data_quality_violations(entity_kind, entity_id, run_id);
"""
