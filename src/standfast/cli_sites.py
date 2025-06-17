"""CLI commands for site operations: inductions, access, talks,
diary, weather delays and snags."""

from __future__ import annotations

from standfast.cli_args import (
    Handler,
    bind,
    make_dispatch,
)
from standfast.cli_sites_register import register, register_reports
from standfast.errors import ValidationError
from standfast.site_access import (
    access_overdue_report,
    get_access_item,
    issue_access_item,
    list_access_items,
    register_access_item,
    report_access_lost,
    return_access_item,
)
from standfast.site_ops import (
    check_crew_inducted,
    get_induction,
    induction_expiry_report,
    list_inductions,
    record_induction,
    renew_induction,
    revoke_induction,
)
from standfast.site_snags import (
    apply_weather_reschedule,
    get_snag,
    list_snags,
    list_weather_delays,
    raise_snag,
    record_weather_delay,
    rectify_snag,
    reject_snag,
    reopen_snag,
    snag_report,
    start_snag,
    verify_snag,
    weather_delay_report,
)
from standfast.site_talks import (
    add_diary_entry,
    get_toolbox_talk,
    list_diary_entries,
    list_toolbox_talks,
    record_toolbox_talk,
    toolbox_attendance_report,
)

__all__ = ["dispatch", "register", "register_reports"]


def _parse_attendees(text: str) -> list[int]:
    try:
        return [int(part) for part in text.split(",") if part.strip()]
    except ValueError:
        raise ValidationError(
            f"attendees must be comma-separated member ids: {text!r}",
            code="toolbox_attendees_invalid",
        ) from None


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("induction", "record"): bind(
        record_induction,
        required_dates=("inducted_on", "expires_on"),
        rename={"inducted_on": "inducted", "expires_on": "expires", "inducted_by": "by"},
    ),
    ("induction", "show"): bind(get_induction, dates=("as_of",)),
    ("induction", "list"): bind(list_inductions, dates=("as_of",)),
    ("induction", "revoke"): bind(
        revoke_induction, required_dates=("revoked_on",), rename={"revoked_on": "on"}
    ),
    ("induction", "renew"): bind(
        renew_induction,
        required_dates=("expires_on",),
        rename={"expires_on": "expires", "inducted_by": "by"},
    ),
    ("induction", "check-crew"): bind(
        check_crew_inducted, today_dates=("on_date",), rename={"on_date": "date"}
    ),
    ("access", "register"): bind(register_access_item),
    ("access", "show"): bind(get_access_item),
    ("access", "list"): bind(list_access_items, dates=("as_of",)),
    ("access", "issue"): bind(
        issue_access_item,
        dates=("due_back_on",),
        required_dates=("issued_on",),
        rename={"issued_on": "on", "due_back_on": "due_back"},
    ),
    ("access", "return"): bind(
        return_access_item, required_dates=("returned_on",), rename={"returned_on": "on"}
    ),
    ("access", "lost"): bind(
        report_access_lost, required_dates=("lost_on",), rename={"lost_on": "on"}
    ),
    ("toolbox", "record"): bind(
        record_toolbox_talk,
        required_dates=("held_on",),
        rename={"held_on": "date", "attendee_member_ids": "attendees"},
        transforms={"attendee_member_ids": _parse_attendees},
    ),
    ("toolbox", "show"): bind(get_toolbox_talk),
    ("toolbox", "list"): bind(list_toolbox_talks),
    ("diary", "add"): bind(
        add_diary_entry, required_dates=("entry_date",), rename={"entry_date": "date"}
    ),
    ("diary", "list"): bind(list_diary_entries),
    ("weather", "record"): bind(
        record_weather_delay, required_dates=("delay_date",), rename={"delay_date": "date"}
    ),
    ("weather", "list"): bind(list_weather_delays),
    ("weather", "apply"): bind(apply_weather_reschedule),
    ("snag", "raise"): bind(
        raise_snag,
        dates=("due_on",),
        required_dates=("raised_on",),
        rename={"raised_on": "on", "due_on": "due"},
    ),
    ("snag", "show"): bind(get_snag),
    ("snag", "list"): bind(list_snags, dates=("as_of",)),
    ("snag", "start"): bind(start_snag, required_dates=("on_date",), rename={"on_date": "on"}),
    ("snag", "rectify"): bind(rectify_snag, required_dates=("on_date",), rename={"on_date": "on"}),
    ("snag", "verify"): bind(verify_snag, required_dates=("on_date",), rename={"on_date": "on"}),
    ("snag", "reopen"): bind(reopen_snag, required_dates=("on_date",), rename={"on_date": "on"}),
    ("snag", "reject"): bind(reject_snag, required_dates=("on_date",), rename={"on_date": "on"}),
    ("report", "induction-expiry"): bind(induction_expiry_report, today_dates=("as_of",)),
    ("report", "access-overdue"): bind(access_overdue_report, today_dates=("as_of",)),
    ("report", "weather-delays"): bind(
        weather_delay_report, required_dates=("date_from", "date_to")
    ),
    ("report", "toolbox-attendance"): bind(
        toolbox_attendance_report, required_dates=("date_from", "date_to")
    ),
    ("report", "snags"): bind(snag_report, today_dates=("as_of",)),
}

dispatch = make_dispatch(_HANDLERS)
