"""The export entity registry: entities, columns, nesting.

One declarative spec split by domain -- operations and commercial
-- and merged here. Entity -> its columns in export order, as a
space-separated string. The table name is the entity name (true
for every entity; a future exception must extend the spec format,
not sneak in a second registry). Identifiers come only from this
fixed registry, never from input, so interpolating them into SQL
is safe; values are never interpolated at all. Adding an entity
is one entry in the domain module plus, when it nests under a
parent, one ``NESTED`` entry in :mod:`standfast.export_nested`.
Export order groups operations before commercial.
"""

from __future__ import annotations

from standfast.export_registry_commercial import ENTITY_SPEC_COMMERCIAL
from standfast.export_registry_operations import ENTITY_SPEC_OPERATIONS

_ENTITY_SPEC: dict[str, str] = {**ENTITY_SPEC_OPERATIONS, **ENTITY_SPEC_COMMERCIAL}

# entity -> (table, columns in export order)
ENTITY_COLUMNS: dict[str, tuple[str, tuple[str, ...]]] = {
    entity: (entity, tuple(columns.split())) for entity, columns in _ENTITY_SPEC.items()
}

EXPORT_ENTITIES: tuple[str, ...] = tuple(ENTITY_COLUMNS)
