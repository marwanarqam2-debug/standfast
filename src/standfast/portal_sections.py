"""The closed portal section vocabulary, shared by packs and grants.

A pack definition and an access grant both name sections from the
same closed list; keeping the list and its parser here means a
grant can never permit a section a pack cannot contain, and the
two services do not import each other in a circle.
"""

from __future__ import annotations

from standfast.errors import ValidationError

PACK_SECTIONS = ("hires", "invoices", "inspections", "requests", "balance", "contracts")


def parse_sections(text: str) -> list[str]:
    """Comma-separated section names, closed list, order preserved."""
    names = [part.strip().lower() for part in text.split(",") if part.strip()]
    if not names:
        raise ValidationError("a pack needs at least one section", code="portal_sections_empty")
    unknown = [name for name in names if name not in PACK_SECTIONS]
    if unknown:
        raise ValidationError(
            f"unknown pack section(s) {', '.join(unknown)}; choose from {', '.join(PACK_SECTIONS)}",
            code="portal_section_unknown",
        )
    if len(set(names)) != len(names):
        raise ValidationError("pack sections must not repeat", code="portal_section_duplicate")
    return names
