"""CLI commands for site operations: inductions, access, talks,
diary, weather delays and snags."""

from __future__ import annotations

import argparse

from standfast.cli_args import Handler, date_or_today, make_dispatch, optional_date
from standfast.site_access import (
    ACCESS_KINDS,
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
    SNAG_SEVERITIES,
    SNAG_STATUSES,
    WEATHER_CONDITIONS,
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
    DIARY_CATEGORIES,
    add_diary_entry,
    get_toolbox_talk,
    list_diary_entries,
    list_toolbox_talks,
    record_toolbox_talk,
    toolbox_attendance_report,
)
from standfast.validate import parse_date


def register(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    induction = sub.add_parser("induction", help="site inductions for crew members").add_subparsers(
        dest="subcommand", required=True
    )
    record = induction.add_parser("record", help="record a site induction")
    record.add_argument("--site-id", type=int, required=True)
    record.add_argument("--member-id", type=int, required=True)
    record.add_argument("--inducted", required=True, help="ISO YYYY-MM-DD")
    record.add_argument("--expires", required=True, help="ISO YYYY-MM-DD")
    record.add_argument("--by", required=True, help="who gave the induction")
    record.add_argument("--reference")
    show = induction.add_parser("show", help="show an induction")
    show.add_argument("induction_id", type=int)
    show.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    listing = induction.add_parser("list", help="list inductions")
    listing.add_argument("--site-id", type=int)
    listing.add_argument("--member-id", type=int)
    listing.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    revoke = induction.add_parser("revoke", help="revoke an induction")
    revoke.add_argument("induction_id", type=int)
    revoke.add_argument("--on", required=True, help="ISO YYYY-MM-DD")
    revoke.add_argument("--reason", required=True)
    renew = induction.add_parser("renew", help="renew an induction without a gap")
    renew.add_argument("induction_id", type=int)
    renew.add_argument("--expires", required=True, help="ISO YYYY-MM-DD")
    renew.add_argument("--by", required=True, help="who gave the induction")
    check = induction.add_parser("check-crew", help="is a crew inducted for a site?")
    check.add_argument("--site-id", type=int, required=True)
    check.add_argument("--crew-id", type=int, required=True)
    check.add_argument("--date", help="ISO YYYY-MM-DD (default: today)")

    access = sub.add_parser("access", help="site keys, fobs and passes").add_subparsers(
        dest="subcommand", required=True
    )
    register_cmd = access.add_parser("register", help="register an access item")
    register_cmd.add_argument("--site-id", type=int, required=True)
    register_cmd.add_argument("--kind", choices=list(ACCESS_KINDS), required=True)
    register_cmd.add_argument("--label", required=True)
    register_cmd.add_argument("--reference")
    register_cmd.add_argument("--notes")
    access_show = access.add_parser("show", help="show an access item")
    access_show.add_argument("item_id", type=int)
    access_list = access.add_parser("list", help="list access items")
    access_list.add_argument("--site-id", type=int)
    access_list.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    issue = access.add_parser("issue", help="issue an item to a crew member")
    issue.add_argument("item_id", type=int)
    issue.add_argument("--member-id", type=int, required=True)
    issue.add_argument("--on", required=True, help="ISO YYYY-MM-DD")
    issue.add_argument("--due-back", help="ISO YYYY-MM-DD")
    returned = access.add_parser("return", help="record an item returned")
    returned.add_argument("item_id", type=int)
    returned.add_argument("--on", required=True, help="ISO YYYY-MM-DD")
    lost = access.add_parser("lost", help="record an item lost")
    lost.add_argument("item_id", type=int)
    lost.add_argument("--on", required=True, help="ISO YYYY-MM-DD")
    lost.add_argument("--reason", required=True)

    toolbox = sub.add_parser("toolbox", help="toolbox talks").add_subparsers(
        dest="subcommand", required=True
    )
    talk = toolbox.add_parser("record", help="record a toolbox talk")
    talk.add_argument("--date", required=True, help="ISO YYYY-MM-DD")
    talk.add_argument("--topic", required=True)
    talk.add_argument("--presenter", required=True)
    talk.add_argument("--attendees", required=True, help="comma-separated member ids")
    talk.add_argument("--site-id", type=int)
    talk.add_argument("--job-id", type=int)
    talk.add_argument("--notes")
    talk_show = toolbox.add_parser("show", help="show a toolbox talk")
    talk_show.add_argument("talk_id", type=int)
    talk_list = toolbox.add_parser("list", help="list toolbox talks")
    talk_list.add_argument("--site-id", type=int)
    talk_list.add_argument("--member-id", type=int)

    diary = sub.add_parser("diary", help="site diary entries").add_subparsers(
        dest="subcommand", required=True
    )
    add = diary.add_parser("add", help="add a diary entry")
    add.add_argument("--site-id", type=int, required=True)
    add.add_argument("--date", required=True, help="ISO YYYY-MM-DD")
    add.add_argument("--entry", required=True)
    add.add_argument("--category", choices=list(DIARY_CATEGORIES), default="general")
    add.add_argument("--hire-id", type=int)
    add.add_argument("--job-id", type=int)
    diary_list = diary.add_parser("list", help="list diary entries")
    diary_list.add_argument("--site-id", type=int)
    diary_list.add_argument("--hire-id", type=int)
    diary_list.add_argument("--category", choices=list(DIARY_CATEGORIES))

    weather = sub.add_parser("weather", help="weather delays").add_subparsers(
        dest="subcommand", required=True
    )
    delay = weather.add_parser("record", help="record time lost to weather")
    delay.add_argument("--job-id", type=int, required=True)
    delay.add_argument("--date", required=True, help="ISO YYYY-MM-DD")
    delay.add_argument("--condition", choices=list(WEATHER_CONDITIONS), required=True)
    delay.add_argument("--lost-minutes", type=int, required=True)
    delay.add_argument("--notes")
    weather_list = weather.add_parser("list", help="list weather delays")
    weather_list.add_argument("--job-id", type=int)
    apply_cmd = weather.add_parser("apply", help="move the job by the lost time")
    apply_cmd.add_argument("delay_id", type=int)

    snag = sub.add_parser("snag", help="snagging / punch list").add_subparsers(
        dest="subcommand", required=True
    )
    raise_cmd = snag.add_parser("raise", help="raise a snag on a hire")
    raise_cmd.add_argument("--hire-id", type=int, required=True)
    raise_cmd.add_argument("--title", required=True)
    raise_cmd.add_argument("--on", required=True, help="ISO YYYY-MM-DD")
    raise_cmd.add_argument("--severity", choices=list(SNAG_SEVERITIES), default="minor")
    raise_cmd.add_argument("--description")
    raise_cmd.add_argument("--due", help="ISO YYYY-MM-DD")
    raise_cmd.add_argument("--assigned-to")
    snag_show = snag.add_parser("show", help="show a snag")
    snag_show.add_argument("snag_id", type=int)
    snag_list = snag.add_parser("list", help="list snags")
    snag_list.add_argument("--hire-id", type=int)
    snag_list.add_argument("--status", choices=list(SNAG_STATUSES))
    snag_list.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    for name, help_text in (
        ("start", "start rectifying a snag"),
        ("rectify", "mark a snag rectified"),
        ("verify", "verify a rectified snag (not the rectifier)"),
        ("reopen", "reopen a snag"),
    ):
        cmd = snag.add_parser(name, help=help_text)
        cmd.add_argument("snag_id", type=int)
        cmd.add_argument("--on", required=True, help="ISO YYYY-MM-DD")
        if name == "rectify":
            cmd.add_argument("--notes")
    reject = snag.add_parser("reject", help="reject a snag with a reason")
    reject.add_argument("snag_id", type=int)
    reject.add_argument("--on", required=True, help="ISO YYYY-MM-DD")
    reject.add_argument("--reason", required=True)


def register_reports(report: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    expiry = report.add_parser("induction-expiry", help="inductions expiring soon")
    expiry.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    expiry.add_argument("--within-days", type=int, default=30)
    overdue = report.add_parser("access-overdue", help="access items overdue back")
    overdue.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")
    weather = report.add_parser("weather-delays", help="time lost to weather")
    weather.add_argument("--from", dest="date_from", required=True, help="ISO YYYY-MM-DD")
    weather.add_argument("--to", dest="date_to", required=True, help="ISO YYYY-MM-DD")
    attendance = report.add_parser("toolbox-attendance", help="talks attended per crew member")
    attendance.add_argument("--from", dest="date_from", required=True, help="ISO YYYY-MM-DD")
    attendance.add_argument("--to", dest="date_to", required=True, help="ISO YYYY-MM-DD")
    snags = report.add_parser("snags", help="snag counts and overdue list")
    snags.add_argument("--as-of", help="ISO YYYY-MM-DD (default: today)")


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
