"""Input validation helpers shared by the domain services.

The rule throughout Standfast is that invalid input fails loudly with a
typed error. Nothing is clamped, defaulted, truncated or skipped, so these
helpers raise :class:`ValidationError` instead of returning a corrected
value.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from typing import Any

from standfast.errors import ConflictError, StandfastError, StateError, ValidationError

_SKU_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,63}$")
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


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


def iso_or_none(value: date | None) -> str | None:
    """ISO text for an optional date, ``None`` when absent."""
    return value.isoformat() if value else None


def optional_range_params(
    date_from: date | None, date_to: date | None
) -> tuple[str | None, str | None, str | None, str | None]:
    """Bound parameters for ``(? IS NULL OR col >= ?)`` range filters.

    Each bound appears twice -- once for the null check, once for
    the comparison -- so callers splice this tuple into their
    parameter list instead of repeating the isoformat dance.
    """
    start = iso_or_none(date_from)
    end = iso_or_none(date_to)
    return (start, start, end, end)


def require_date_range(start: date, end: date, *, start_field: str, end_field: str) -> None:
    if end < start:
        raise ValidationError(
            f"{end_field} ({end.isoformat()}) is before {start_field} ({start.isoformat()})",
            code="date_range_invalid",
        )


def require_optional_range(date_from: date | None, date_to: date | None) -> None:
    """Refuse an inverted optional report range; either end may be open."""
    if date_from is not None and date_to is not None and date_to < date_from:
        raise ValidationError(
            f"date-to ({date_to.isoformat()}) is before date-from ({date_from.isoformat()})",
            code="date_range_invalid",
        )


def annotate_due(
    rows: list[dict[str, Any]],
    when: date,
    *,
    live_statuses: Iterable[str],
) -> list[dict[str, Any]]:
    """Stamp derived ``overdue``/``days_overdue`` from each row's due date.

    Overdue is always derived, never stored: a row is overdue when
    its status is still live and its ``due_on`` is before ``when``.
    """
    live = tuple(live_statuses)
    for row in rows:
        due = date.fromisoformat(str(row["due_on"]))
        row["overdue"] = row["status"] in live and due < when
        row["days_overdue"] = (when - due).days if row["overdue"] else 0
    return rows


def require_choice(value: str, choices: tuple[str, ...], *, field: str) -> str:
    """Return ``value`` normalised to lower case if it is an allowed choice."""
    cleaned = value.strip().lower()
    if cleaned not in choices:
        raise ValidationError(
            f"{field} must be one of {', '.join(choices)}: {value!r}",
            code=f"{field.replace(' ', '_')}_invalid",
        )
    return cleaned


def require_upper_choice(value: str, choices: tuple[str, ...], *, field: str) -> str:
    """Like :func:`require_choice` for codes stored uppercase (licences)."""
    cleaned = value.strip().upper()
    if cleaned not in choices:
        raise ValidationError(
            f"{field} must be one of {', '.join(choices)}: {value!r}",
            code=f"{field.replace(' ', '_')}_invalid",
        )
    return cleaned


def choice_or_none(value: str | None, choices: tuple[str, ...], *, field: str) -> str | None:
    """Validate an optional choice filter: ``None`` stays ``None``."""
    return None if value is None else require_choice(value, choices, field=field)


_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def parse_time(text: str, *, field: str = "time") -> str:
    """Validate an ``HH:MM`` 24-hour time, returning it zero-padded.

    Times are stored and compared as zero-padded text, which sorts in
    chronological order within a day; anything looser (``9am``, ``9:00``)
    is refused rather than guessed at.
    """
    cleaned = text.strip()
    if not _TIME_PATTERN.match(cleaned):
        raise ValidationError(
            f"{field} must be a 24-hour time (HH:MM): {text!r}", code="time_invalid"
        )
    return cleaned


def require_time_range(start: str, end: str) -> None:
    if end <= start:
        raise ValidationError(
            f"end time ({end}) must be after start time ({start})",
            code="time_range_invalid",
        )


MAX_TAX_RATE_BASIS_POINTS = 10_000
MAX_PAYMENT_TERMS_DAYS = 365


def require_tax_rate_basis_points(value: int) -> int:
    """A tax rate in basis points: 2000 means 20%, 10000 means 100%."""
    if value < 0 or value > MAX_TAX_RATE_BASIS_POINTS:
        raise ValidationError(
            f"tax rate must be 0-{MAX_TAX_RATE_BASIS_POINTS} basis points (2000 = 20%): {value}",
            code="tax_rate_invalid",
        )
    return value


def require_payment_terms_days(value: int) -> int:
    """Payment terms in whole days from issue to due date."""
    if value < 0 or value > MAX_PAYMENT_TERMS_DAYS:
        raise ValidationError(
            f"payment terms must be 0-{MAX_PAYMENT_TERMS_DAYS} days: {value}",
            code="payment_terms_invalid",
        )
    return value


def contact_updates(
    *,
    contact_name: str | None,
    email: str | None,
    phone: str | None,
    address: str | None,
) -> dict[str, object]:
    """Validated partial-update fields shared by customers/suppliers.

    ``None`` means "leave unchanged"; an empty string clears the
    field. The rules (email shape, phone length) are stated once.
    """
    updates: dict[str, object] = {}
    if contact_name is not None:
        updates["contact_name"] = optional_text(contact_name, field="contact name")
    if email is not None:
        updates["email"] = clean_email(email)
    if phone is not None:
        updates["phone"] = optional_text(phone, field="phone", max_length=50)
    if address is not None:
        updates["address"] = optional_text(address, field="address")
    return updates


def clean_email(email: str | None) -> str | None:
    """Validate an optional email address; the one home for the rule.

    Customers and suppliers both store contact emails and must agree
    on what counts as one, so neither keeps its own copy.
    """
    cleaned = optional_text(email, field="email", max_length=254)
    if cleaned is not None and not _EMAIL_PATTERN.match(cleaned):
        raise ValidationError(f"email is not valid: {email!r}", code="email_invalid")
    return cleaned


def require_status(
    row: dict[str, object],
    allowed: tuple[str, ...],
    message: str | None = None,
    *,
    code: str,
    label: str | None = None,
    tail: str = "",
    error: type[StandfastError] = StateError,
) -> None:
    """Refuse a lifecycle transition from a status that forbids it.

    Every lifecycle used to repeat the same if/raise block with its
    own message and stable code; those stay with the caller, the
    mechanics live here. Most messages have one shape --
    ``hire H-0001 is closed and cannot be extended`` -- so a caller
    may state just ``label`` and ``tail`` and let the reference and
    status be filled in here; a caller whose message says more
    still passes it whole.
    """
    if row["status"] not in allowed:
        if message is None:
            if label is None:
                raise AssertionError("require_status needs a message or a label")
            message = f"{label} {row['reference']} is {row['status']}{tail}"
        raise error(message, code=code)


def require_date_not_before(
    value: date,
    floor: object,
    message: str,
    *,
    code: str,
) -> None:
    """Refuse a date earlier than a stored ISO date.

    Lifecycle dates may not run backwards (a settlement before
    the award, a closure before completion); every service used
    to repeat the same compare-and-raise with its own message
    and stable code. Those stay with the caller, the mechanics
    live here. ``floor`` is the stored ISO text (or ``None``,
    which never blocks).
    """
    if floor is not None and value.isoformat() < str(floor):
        raise ValidationError(message, code=code)


def require_segregated(
    actor: str,
    other: object,
    message: str,
    *,
    code: str,
    error: type[StateError] | type[ConflictError] = ConflictError,
) -> None:
    """Refuse the same actor on both sides of a segregated step.

    Approval, verification, award and closure are segregated
    from whoever opened, completed or created the record; the
    caller names both sides in its message and keeps its stable
    code, the comparison lives here.
    """
    if actor == str(other):
        raise error(message, code=code)
