"""Migration 10: settings and document numbering.

``settings`` is a key/value store for the company profile printed on
documents (name, address, tax id, contact details) and for operator
defaults (tax rate, payment terms, transport tariff). Keys and their
types are defined in :mod:`standfast.settings`; the table stores only
overrides, as text, so a default can improve in code without a data
migration and an untouched database has an empty table.

``document_sequences`` allocates document numbers per kind. Numbers
are allocated inside the same transaction that audits the document,
so a number is never issued twice and a rolled-back allocation
leaves no gap that looks like a missing document.
"""

from __future__ import annotations

MIGRATION_10 = """
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE document_sequences (
    kind TEXT PRIMARY KEY,
    next_number INTEGER NOT NULL DEFAULT 1 CHECK (next_number > 0)
);
"""
