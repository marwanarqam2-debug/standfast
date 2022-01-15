"""Input validation helpers shared by the domain services.

The rule throughout Standfast is that invalid input fails loudly with a
typed error. Nothing is clamped, defaulted, truncated or skipped, so these
helpers raise :class:`ValidationError` instead of returning a corrected
value.
"""

from __future__ import annotations

import re
from datetime import date

from standfast.errors import ValidationError

_SKU_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,63}$")


def require_text(value: str, *, field: str, max_length: int = 200) -> str:
    """Return ``value`` stripped, refusing blanks and overlong text."""
    cleaned = value.strip()
    if not cleaned:
        raise ValidationError(f"{field} must not be blank", code="text_blank")
    if len(cleaned) > max_length:
        raise ValidationError(
            f"{field} must be at most {max_length} characters", code="text_too_long"
        )
    return cleaned


def optional_text(value: str | None, *, field: str, max_length: int = 500) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        raise ValidationError(
            f"{field} must be at most {max_length} characters", code="text_too_long"
        )
    return cleaned


def require_actor(actor: str | None) -> str:
    """Every mutation needs a named actor for the audit trail."""
    if actor is None or not actor.strip():
        raise ValidationError(
            "an actor is required for every change (use --actor)", code="actor_required"
        )
    return require_text(actor, field="actor", max_length=100)


def require_sku(value: str) -> str:
    """Component SKUs are uppercase, speakable, and stable once printed."""
    cleaned = value.strip().upper()
    if not _SKU_PATTERN.match(cleaned):
        raise ValidationError(
            f"sku must be 1-64 characters of A-Z, 0-9, dot, dash or underscore: {value!r}",
            code="sku_invalid",
        )
    return cleaned


def require_positive_int(value: int, *, field: str) -> int:
    if value <= 0:
        raise ValidationError(f"{field} must be a positive whole number", code="int_not_positive")
    return value


def require_non_negative_int(value: int, *, field: str) -> int:
    if value < 0:
        raise ValidationError(f"{field} must not be negative", code="int_negative")
    return value


def parse_date(text: str, *, field: str = "date") -> date:
    """Parse an ISO ``YYYY-MM-DD`` date, refusing anything else."""
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise ValidationError(
            f"{field} must be an ISO date (YYYY-MM-DD): {text!r}", code="date_invalid"
        ) from None


def require_date_range(start: date, end: date, *, start_field: str, end_field: str) -> None:
    if end < start:
        raise ValidationError(
            f"{end_field} ({end.isoformat()}) is before {start_field} ({start.isoformat()})",
            code="date_range_invalid",
        )
