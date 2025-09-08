"""Table-rebuild helpers for migrations that widen CHECK lists.

SQLite cannot alter a CHECK in place, so widening a vocabulary
means rebuilding the table with data copied across. Deriving the
new definition from the original migration text keeps one source
for the table shape instead of a second copy that can drift.
First used by migration 50; shared here so later widenings do
not copy the mechanics.
"""

from __future__ import annotations


def table_definition(migration: str, table: str) -> str:
    """The CREATE TABLE for ``table`` inside ``migration``, verbatim."""
    start = migration.index(f"CREATE TABLE {table} (")
    end = migration.index(");", start) + 2
    return migration[start:end]


def widen(definition: str, old: str, new: str) -> str:
    if old not in definition:
        raise AssertionError(f"definition no longer contains {old!r}")
    return definition.replace(old, new, 1)


def rebuild(table: str, definition: str, columns: str, index_sql: str, *, suffix: str) -> str:
    """Rename, recreate, copy, drop, reindex -- one table."""
    # Table/column/index are closed literals from the migration module.
    lines = [
        "PRAGMA legacy_alter_table = ON;",
        f"ALTER TABLE {table} RENAME TO {table}_{suffix};",
        "PRAGMA legacy_alter_table = OFF;",
        definition,
        f"INSERT INTO {table} ({columns})",
        f"    SELECT {columns} FROM {table}_{suffix};",  # noqa: S608 - closed literals
        f"DROP TABLE {table}_{suffix};",
        index_sql,
        "",
    ]
    return "\n".join(lines)
