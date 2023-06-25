"""CLI commands for site operations: inductions, access, talks,
diary, weather delays and snags."""

from __future__ import annotations

from standfast.cli_args import (
    Handler,
    date_or_today,
    make_dispatch,
    optional_date,
)
from standfast.cli_sites_register import register, register_reports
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
from standfast.validate import parse_date

__all__ = ["dispatch", "register", "register_reports"]

_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("induction", "record"): lambda db, args, actor: record_induction(
        db,
        actor=actor(args),
        site_id=args.site_id,
        member_id=args.member_id,
        inducted_on=parse_date(args.inducted, field="inducted date"),
        expires_on=parse_date(args.expires, field="expiry date"),
        inducted_by=args.by,
        reference=args.reference,
    ),
    ("induction", "show"): lambda db, args, actor: get_induction(
        db, args.induction_id, as_of=optional_date(args.as_of, "as-of")
    ),
    ("induction", "list"): lambda db, args, actor: list_inductions(
        db,
        site_id=args.site_id,
        member_id=args.member_id,
        as_of=optional_date(args.as_of, "as-of"),
    ),
    ("induction", "revoke"): lambda db, args, actor: revoke_induction(
        db,
        actor=actor(args),
        induction_id=args.induction_id,
        revoked_on=parse_date(args.on, field="revoke date"),
        reason=args.reason,
    ),
    ("induction", "renew"): lambda db, args, actor: renew_induction(
        db,
        actor=actor(args),
        induction_id=args.induction_id,
        expires_on=parse_date(args.expires, field="expiry date"),
        inducted_by=args.by,
    ),
    ("induction", "check-crew"): lambda db, args, actor: check_crew_inducted(
        db,
        site_id=args.site_id,
        crew_id=args.crew_id,
        on_date=date_or_today(args.date, "date"),
    ),
    ("access", "register"): lambda db, args, actor: register_access_item(
        db,
        actor=actor(args),
        site_id=args.site_id,
        kind=args.kind,
        label=args.label,
        reference=args.reference,
        notes=args.notes,
    ),
    ("access", "show"): lambda db, args, actor: get_access_item(db, args.item_id),
    ("access", "list"): lambda db, args, actor: list_access_items(
        db, site_id=args.site_id, as_of=optional_date(args.as_of, "as-of")
    ),
    ("access", "issue"): lambda db, args, actor: issue_access_item(
        db,
        actor=actor(args),
        item_id=args.item_id,
        member_id=args.member_id,
        issued_on=parse_date(args.on, field="issued date"),
        due_back_on=optional_date(args.due_back, "due back date"),
    ),
    ("access", "return"): lambda db, args, actor: return_access_item(
        db,
        actor=actor(args),
        item_id=args.item_id,
        returned_on=parse_date(args.on, field="returned date"),
    ),
    ("access", "lost"): lambda db, args, actor: report_access_lost(
        db,
        actor=actor(args),
        item_id=args.item_id,
        lost_on=parse_date(args.on, field="lost date"),
        reason=args.reason,
    ),
    ("toolbox", "record"): lambda db, args, actor: record_toolbox_talk(
        db,
        actor=actor(args),
        held_on=parse_date(args.date, field="talk date"),
        topic=args.topic,
        presenter=args.presenter,
        attendee_member_ids=[int(p) for p in args.attendees.split(",") if p.strip()],
        site_id=args.site_id,
        job_id=args.job_id,
        notes=args.notes,
    ),
    ("toolbox", "show"): lambda db, args, actor: get_toolbox_talk(db, args.talk_id),
    ("toolbox", "list"): lambda db, args, actor: list_toolbox_talks(
        db, site_id=args.site_id, member_id=args.member_id
    ),
    ("diary", "add"): lambda db, args, actor: add_diary_entry(
        db,
        actor=actor(args),
        site_id=args.site_id,
        entry_date=parse_date(args.date, field="entry date"),
        entry=args.entry,
        category=args.category,
        hire_id=args.hire_id,
        job_id=args.job_id,
    ),
    ("diary", "list"): lambda db, args, actor: list_diary_entries(
        db, site_id=args.site_id, hire_id=args.hire_id, category=args.category
    ),
    ("weather", "record"): lambda db, args, actor: record_weather_delay(
        db,
        actor=actor(args),
        job_id=args.job_id,
        delay_date=parse_date(args.date, field="delay date"),
        condition=args.condition,
        lost_minutes=args.lost_minutes,
        notes=args.notes,
    ),
    ("weather", "list"): lambda db, args, actor: list_weather_delays(db, job_id=args.job_id),
    ("weather", "apply"): lambda db, args, actor: apply_weather_reschedule(
        db, actor=actor(args), delay_id=args.delay_id
    ),
    ("snag", "raise"): lambda db, args, actor: raise_snag(
        db,
        actor=actor(args),
        hire_id=args.hire_id,
        title=args.title,
        raised_on=parse_date(args.on, field="raised date"),
        severity=args.severity,
        description=args.description,
        due_on=optional_date(args.due, "due date"),
        assigned_to=args.assigned_to,
    ),
    ("snag", "show"): lambda db, args, actor: get_snag(db, args.snag_id),
    ("snag", "list"): lambda db, args, actor: list_snags(
        db,
        hire_id=args.hire_id,
        status=args.status,
        as_of=optional_date(args.as_of, "as-of"),
    ),
    ("snag", "start"): lambda db, args, actor: start_snag(
        db, actor=actor(args), snag_id=args.snag_id, on_date=parse_date(args.on, field="date")
    ),
    ("snag", "rectify"): lambda db, args, actor: rectify_snag(
        db,
        actor=actor(args),
        snag_id=args.snag_id,
        on_date=parse_date(args.on, field="date"),
        notes=args.notes,
    ),
    ("snag", "verify"): lambda db, args, actor: verify_snag(
        db, actor=actor(args), snag_id=args.snag_id, on_date=parse_date(args.on, field="date")
    ),
    ("snag", "reopen"): lambda db, args, actor: reopen_snag(
        db, actor=actor(args), snag_id=args.snag_id, on_date=parse_date(args.on, field="date")
    ),
    ("snag", "reject"): lambda db, args, actor: reject_snag(
        db,
        actor=actor(args),
        snag_id=args.snag_id,
        on_date=parse_date(args.on, field="date"),
        reason=args.reason,
    ),
    ("report", "induction-expiry"): lambda db, args, actor: induction_expiry_report(
        db, as_of=date_or_today(args.as_of, "as-of"), within_days=args.within_days
    ),
    ("report", "access-overdue"): lambda db, args, actor: access_overdue_report(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
    ("report", "weather-delays"): lambda db, args, actor: weather_delay_report(
        db,
        date_from=parse_date(args.date_from, field="from date"),
        date_to=parse_date(args.date_to, field="to date"),
    ),
    ("report", "toolbox-attendance"): lambda db, args, actor: toolbox_attendance_report(
        db,
        date_from=parse_date(args.date_from, field="from date"),
        date_to=parse_date(args.date_to, field="to date"),
    ),
    ("report", "snags"): lambda db, args, actor: snag_report(
        db, as_of=date_or_today(args.as_of, "as-of")
    ),
}

dispatch = make_dispatch(_HANDLERS)
