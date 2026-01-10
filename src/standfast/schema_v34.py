"""Migration 34: compliance obligations; designs learn two kinds.

The compliance calendar is one table of dated obligations with an
owner: insurance renewals, crew certifications, maintenance,
statutory inspections and policy reviews. An obligation is either
manual (someone typed it) or derived (synced from an expiry that
already exists elsewhere, deduplicated by ``source_key`` so
re-syncing never doubles it). Completing a recurring obligation
records the completion on the row and spawns the next occurrence
as a child row, so the chain is the history.

The same migration rebuilds ``designs`` to widen its kind CHECK
for the temporary-roof and propping take-offs. SQLite cannot
alter a CHECK, so the table is renamed, recreated, copied and
dropped -- safe under the migration runner's foreign-keys-off
plus foreign_key_check procedure. legacy_alter_table stops the
rename rewriting hires/quotes foreign keys to the old table name.
"""

from __future__ import annotations

from standfast.schema_rebuild import table_definition, widen
from standfast.schema_v16 import MIGRATION_16

_OBLIGATIONS = """
CREATE TABLE compliance_obligations (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL
        CHECK (kind IN ('insurance', 'certification', 'maintenance',
                        'inspection', 'policy_review')),
    title TEXT NOT NULL,
    owner TEXT NOT NULL,
    due_on TEXT NOT NULL,
    recurrence_months INTEGER
        CHECK (recurrence_months IS NULL OR recurrence_months > 0),
    warning_days INTEGER NOT NULL DEFAULT 30 CHECK (warning_days >= 0),
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'completed', 'cancelled')),
    source_type TEXT NOT NULL DEFAULT 'manual'
        CHECK (source_type IN ('manual', 'derived')),
    source_key TEXT UNIQUE,
    entity_type TEXT,
    entity_id INTEGER,
    parent_obligation_id INTEGER REFERENCES compliance_obligations(id),
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_by TEXT,
    completed_at TEXT,
    completion_notes TEXT,
    cancelled_by TEXT,
    cancelled_at TEXT,
    cancel_reason TEXT,
    CHECK ((status = 'completed') = (completed_at IS NOT NULL)),
    CHECK ((status = 'cancelled') = (cancel_reason IS NOT NULL)),
    CHECK ((source_type = 'derived') = (source_key IS NOT NULL))
);
CREATE INDEX idx_compliance_due ON compliance_obligations(status, due_on);
CREATE INDEX idx_compliance_kind ON compliance_obligations(kind, status);
CREATE INDEX idx_compliance_owner ON compliance_obligations(owner, status);
CREATE INDEX idx_compliance_parent ON compliance_obligations(parent_obligation_id);
PRAGMA legacy_alter_table = ON;
ALTER TABLE designs RENAME TO designs_pre_v34;
PRAGMA legacy_alter_table = OFF;
"""

_DESIGNS_REBUILD_TAIL = """INSERT INTO designs (id, reference, name, kind, spec_json, result_json,
                     status, revision, parent_design_id, customer_id,
                     site_id, notes, created_by, created_at,
                     finalised_by, finalised_at)
    SELECT id, reference, name, kind, spec_json, result_json,
           status, revision, parent_design_id, customer_id,
           site_id, notes, created_by, created_at,
           finalised_by, finalised_at
    FROM designs_pre_v34;
DROP TABLE designs_pre_v34;
CREATE INDEX idx_designs_status ON designs(status, kind);
CREATE INDEX idx_designs_parent ON designs(parent_design_id);
CREATE INDEX idx_designs_customer ON designs(customer_id);
"""

# The designs definition is migration 16's, widened -- one source
# for the table shape, byte-identical to the shipped SQL (pinned
# by hash in tests/test_schema_views.py).
MIGRATION_34 = (
    _OBLIGATIONS
    + widen(
        table_definition(MIGRATION_16, "designs"),
        "'loading_bay', 'cantilever', 'chimney_saddle'))",
        "'loading_bay', 'cantilever', 'chimney_saddle',\n"
        "                        'temporary_roof', 'propping'))",
    )
    + "\n"
    + _DESIGNS_REBUILD_TAIL
)
