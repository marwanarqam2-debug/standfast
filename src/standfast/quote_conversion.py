"""Quote conversion to hires and the conversion-rate funnel.

Split from :mod:`standfast.quotes` at the conversion seam: turning an
accepted quote into a draft hire is the one place quotes touch the
hire lifecycle, and it is atomic and once-only. The funnel report
reads the same statuses conversion writes.
"""

from __future__ import annotations

from datetime import date

from standfast.errors import ConflictError, StateError, ValidationError
from standfast.hires import add_line, create_hire, get_hire
from standfast.quotes import QUOTE_STATUSES, _apply_transition, load_quote
from standfast.store import Database, Row, fetch_all
from standfast.validate import require_actor


def convert_quote(
    db: Database, *, actor: str, quote_id: int, converted_on: date | None = None
) -> Row:
    """Convert an accepted quote into a draft hire, atomically.

    The hire takes the quote's customer, site, period and deposit, and
    one hire line per quoted component at the quoted weekly rate
    (duplicate component lines aggregate, provided they agree on rate
    and weeks). Transport and labour lines stay on the quote as the
    agreed record; they hold no stock and do not become hire lines.
    Everything -- hire, lines, quote status, audit rows -- commits or
    rolls back together: if a component was retired after acceptance,
    no hire is left behind and the quote stays accepted. Converting
    twice is a state error. The hire is a *draft*: reserving it still
    runs the stock and credit checks, exactly as for a hand-made hire.
    """
    actor = require_actor(actor)
    converted = converted_on or date.today()
    with db.transaction() as conn:
        quote = load_quote(conn, quote_id)
        if quote["status"] != "accepted":
            raise StateError(
                f"quote {quote['reference']} is {quote['status']} and cannot be converted; "
                "only an accepted quote becomes a hire",
                code="quote_transition_invalid",
            )
        if converted < date.fromisoformat(str(quote["accepted_on"])):
            raise ValidationError(
                f"conversion date {converted.isoformat()} is before acceptance "
                f"({quote['accepted_on']})",
                code="quote_date_before_accepted",
            )
        component_lines = [line for line in quote["lines"] if line["kind"] == "component"]
        if not component_lines:
            raise ValidationError(
                f"quote {quote['reference']} has no component lines to hire",
                code="quote_no_component_lines",
            )
        aggregated: dict[str, dict[str, int]] = {}
        for line in component_lines:
            sku = str(line["sku"])
            if int(line["weeks"]) != int(quote["hire_weeks"]):
                raise ConflictError(
                    f"line for {sku} is priced for {line['weeks']} week(s) but the "
                    f"hire period is {quote['hire_weeks']} week(s); converting would "
                    "change the agreed price",
                    code="quote_conversion_weeks_mismatch",
                )
            existing = aggregated.get(sku)
            if existing is None:
                aggregated[sku] = {
                    "quantity": int(line["quantity"]),
                    "weekly_rate_cents": int(line["weekly_rate_cents"]),
                }
            elif existing["weekly_rate_cents"] != int(line["weekly_rate_cents"]):
                raise ConflictError(
                    f"quote {quote['reference']} prices {sku} at two different "
                    "weekly rates; converting would change the agreed price",
                    code="quote_conversion_rate_conflict",
                )
            else:
                existing["quantity"] += int(line["quantity"])
        hire = create_hire(
            db,
            actor=actor,
            customer_id=int(quote["customer_id"]),
            site_id=int(quote["site_id"]) if quote["site_id"] is not None else None,
            start_date=date.fromisoformat(str(quote["hire_start_date"])),
            expected_end_date=date.fromisoformat(str(quote["hire_end_date"])),
            deposit_cents=int(quote["deposit_cents"]),
            notes=f"Converted from quote {quote['reference']}",
            contract_id=int(quote["contract_id"]) if quote["contract_id"] is not None else None,
            design_id=int(quote["design_id"]) if quote["design_id"] is not None else None,
        )
        hire_id = int(hire["id"])
        for sku in sorted(aggregated):
            add_line(
                db,
                actor=actor,
                hire_id=hire_id,
                sku=sku,
                quantity=aggregated[sku]["quantity"],
                weekly_rate_cents=aggregated[sku]["weekly_rate_cents"],
            )
        updated = _apply_transition(
            db,
            conn,
            actor=actor,
            quote_id=quote_id,
            action="quote.convert",
            updates={
                "status": "converted",
                "converted_on": converted.isoformat(),
                "converted_hire_id": hire_id,
            },
            detail={
                "converted_on": converted.isoformat(),
                "hire_id": hire_id,
                "hire_reference": hire["reference"],
            },
        )
    # Read the hire back after commit: a separate read connection cannot
    # see the uncommitted hire inside the conversion transaction.
    updated["hire"] = get_hire(db, hire_id)
    return updated


def conversion_report(db: Database) -> Row:
    """Quote funnel: how many quotes are accepted and become hires.

    Definitions, stated so the percentages can be trusted:

    * ``decided`` quotes are accepted, converted, rejected or expired --
      every quote the customer (or the calendar) has answered. Drafts
      and still-sent quotes are undecided and excluded from rates.
    * ``acceptance_rate_percent`` is accepted-or-converted over decided:
      of the quotes that got an answer, how many were yes.
    * ``conversion_rate_percent`` is converted over accepted-or-converted:
      of the quotes customers accepted, how many became hires.
    * Values are quote totals (excluding deposit) in cents. A rate with
      a zero denominator is ``None``, never a fabricated zero.
    """
    with db.read() as conn:
        rows = fetch_all(
            conn,
            "SELECT status, COUNT(*) AS n, COALESCE(SUM(total_cents), 0) AS value"
            " FROM quotes GROUP BY status",
        )
    by_status = {status: 0 for status in QUOTE_STATUSES}
    value_by_status = {status: 0 for status in QUOTE_STATUSES}
    for row in rows:
        by_status[str(row["status"])] = int(row["n"])
        value_by_status[str(row["status"])] = int(row["value"])
    accepted_or_converted = by_status["accepted"] + by_status["converted"]
    decided = accepted_or_converted + by_status["rejected"] + by_status["expired"]

    def rate(numerator: int, denominator: int) -> float | None:
        return round(100.0 * numerator / denominator, 1) if denominator else None

    return {
        "quotes_total": sum(by_status.values()),
        "by_status": by_status,
        "decided": decided,
        "accepted_or_converted": accepted_or_converted,
        "converted": by_status["converted"],
        "acceptance_rate_percent": rate(accepted_or_converted, decided),
        "conversion_rate_percent": rate(by_status["converted"], accepted_or_converted),
        "quoted_value_cents": sum(value_by_status.values()),
        "accepted_value_cents": value_by_status["accepted"] + value_by_status["converted"],
        "converted_value_cents": value_by_status["converted"],
    }
