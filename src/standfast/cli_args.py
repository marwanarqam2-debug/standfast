"""Shared CLI argument parsing helpers.

Every command group used to carry its own copy of "parse this optional
ISO date argument, or None" -- three identical ``_date`` helpers and
dozens of inline ``parse_date(x) if x else None`` expressions. They
live here now, so the optional-date rule (blank means absent, anything
present must be a real ISO date) is stated once.
"""

from __future__ import annotations

from datetime import date

from standfast.validate import parse_date

NOT_HANDLED = object()
"""Sentinel a command group's dispatch returns for other groups' commands.

One shared object: cli.py identity-checks it, so every group must
return this exact instance, not a private copy.
"""


def optional_date(value: str | None, field: str) -> date | None:
    """Parse an optional ISO date argument; ``None`` when absent."""
    return parse_date(value, field=field) if value else None


def date_or_today(value: str | None, field: str) -> date:
    """Parse an optional ISO date argument, defaulting to today."""
    return optional_date(value, field) or date.today()
