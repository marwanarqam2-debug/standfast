"""CLI commands for training records, courses, sessions and matrix.

Split from cli_certifications when training grew its own planning
half; the record/list/expiring commands keep their exact arguments.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable

from standfast.cli_args import (
    CommandSpec,
    Handler,
    as_of_arg,
    bind,
    cli_module,
    id_arg,
    int_arg,
    optional_date,
    reason_arg,
    text_arg,
)
from standfast.errors import ValidationError
from standfast.store import Database
from standfast.training import expiring_training, list_training, record_training
from standfast.training_bookings import book_member, cancel_booking, list_bookings
from standfast.training_completion import complete_session
from standfast.training_courses import (
    cancel_session,
    create_course,
    get_course,
    get_session,
    list_courses,
    list_sessions,
    publish_session,
    reschedule_session,
    schedule_session,
    set_course_status,
)
from standfast.training_matrix import expiry_forecast, session_fill_report, training_matrix

_COMMANDS: tuple[CommandSpec, ...] = (
    (
        "record",
        "record completed training",
        (
            int_arg("--member-id", required=True),
            text_arg("--title", required=True),
            ("--completed-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--provider", {}),
            ("--expires-on", {"help": "refresher expiry, ISO date"}),
            ("--result", {"choices": ["pass", "fail", "attended"], "default": "attended"}),
            ("--code", {"help": "certification type this training supports"}),
            ("--reference", {}),
            ("--notes", {}),
        ),
    ),
    (
        "list",
        "list training records",
        (
            int_arg("--member-id"),
            int_arg("--crew-id"),
            ("--result", {"choices": ["pass", "fail", "attended"]}),
        ),
    ),
    (
        "expiring",
        "training expired or expiring soon",
        (
            as_of_arg(),
            int_arg("--within-days", default=90),
        ),
    ),
    (
        "course-add",
        "add a training course to the catalogue",
        (
            text_arg("--code", required=True),
            text_arg("--title", required=True),
            int_arg("--duration-minutes", required=True),
            ("--provider", {}),
            ("--certification-code", {"help": "card type a pass can lead to"}),
            int_arg("--validity-months"),
            ("--notes", {}),
        ),
    ),
    ("courses", "list training courses", (("--status", {"choices": ["active", "inactive"]}),)),
    ("course", "show one training course", (id_arg("course_id"),)),
    (
        "course-status",
        "activate or deactivate a course",
        (id_arg("course_id"), ("status", {"choices": ["active", "inactive"]})),
    ),
    (
        "session-add",
        "schedule a training session",
        (
            text_arg("--course-code", required=True),
            ("--starts-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--start-time", {"required": True, "help": "HH:MM"}),
            ("--end-time", {"required": True, "help": "HH:MM"}),
            int_arg("--capacity", required=True),
            ("--location", {}),
            ("--trainer", {}),
            ("--notes", {}),
            ("--draft", {"action": "store_true", "help": "plan as draft; publish to confirm"}),
        ),
    ),
    (
        "session-publish",
        "publish a draft session (confirm the date)",
        (id_arg("session_id"),),
    ),
    (
        "sessions",
        "list training sessions",
        (
            ("--status", {"choices": ["draft", "scheduled", "completed", "cancelled"]}),
            ("--course-code", {}),
            ("--from", {"dest": "from_date"}),
            ("--to", {"dest": "to_date"}),
        ),
    ),
    ("session", "show one session with bookings", (id_arg("session_id"),)),
    (
        "session-cancel",
        "cancel a session and its live bookings",
        (id_arg("session_id"), reason_arg()),
    ),
    (
        "session-reschedule",
        "move a session, re-checking booked members for clashes",
        (
            id_arg("session_id"),
            ("--starts-on", {"required": True, "help": "ISO date YYYY-MM-DD"}),
            ("--start-time", {"required": True, "help": "HH:MM"}),
            ("--end-time", {"required": True, "help": "HH:MM"}),
            reason_arg(),
        ),
    ),
    (
        "book",
        "book a member onto a session (waitlists when full)",
        (
            int_arg("--session-id", required=True),
            int_arg("--member-id", required=True),
        ),
    ),
    (
        "bookings",
        "list bookings",
        (
            int_arg("--session-id"),
            int_arg("--member-id"),
            ("--status", {}),
        ),
    ),
    (
        "booking-cancel",
        "cancel a booking (promotes the waitlist head)",
        (id_arg("booking_id"), reason_arg()),
    ),
    (
        "complete",
        "complete a session with a result per booked member",
        (
            id_arg("session_id"),
            (
                "--result",
                {
                    "action": "append",
                    "dest": "results",
                    "metavar": "MEMBER:RESULT",
                    "help": "repeatable; RESULT is pass, fail, attended or no_show",
                },
            ),
            (
                "--grant-certifications",
                {
                    "action": "store_true",
                    "help": "grant the course's card type to members who passed",
                },
            ),
        ),
    ),
    (
        "matrix",
        "member x required-card training matrix",
        (
            as_of_arg(),
            int_arg("--warning-days"),
            int_arg("--crew-id"),
        ),
    ),
)

_REPORTS: tuple[CommandSpec, ...] = (
    (
        "training-matrix",
        "member x required-card training matrix",
        (
            as_of_arg(),
            int_arg("--warning-days"),
            int_arg("--crew-id"),
        ),
    ),
    (
        "training-expiry",
        "required cards expiring soon, booked or not",
        (
            as_of_arg(),
            int_arg("--within-days", default=180),
        ),
    ),
    (
        "training-sessions",
        "upcoming sessions with fill ratio",
        (("--from", {"dest": "from_date", "help": "ISO date (default: today)"}),),
    ),
)


def _parse_results(raw: list[str] | None) -> dict[int, str]:
    results: dict[int, str] = {}
    for item in raw or []:
        member, separator, result = item.partition(":")
        if not separator or not member.isdigit():
            raise ValidationError(
                f"result must be MEMBER:RESULT: {item!r}", code="training_result_invalid"
            )
        member_id = int(member)
        if member_id in results:
            raise ValidationError(
                f"duplicate result for member {member_id}", code="training_result_duplicate"
            )
        results[member_id] = result.strip().lower()
    return results


def _complete(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> object:
    return complete_session(
        db,
        actor=actor(args),
        session_id=args.session_id,
        results=_parse_results(args.results),
        grant_certifications=args.grant_certifications,
    )


def _matrix(
    db: Database, args: argparse.Namespace, actor: Callable[[argparse.Namespace], str]
) -> object:
    return training_matrix(
        db,
        as_of=optional_date(args.as_of, "as-of date"),
        warning_days=args.warning_days,
        crew_id=args.crew_id,
    )


_HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("training", "record"): bind(
        record_training, dates=("expires_on",), required_dates=("completed_on",)
    ),
    ("training", "list"): bind(list_training),
    ("training", "expiring"): bind(expiring_training, dates=("as_of",)),
    ("training", "course-add"): bind(create_course),
    ("training", "courses"): bind(list_courses),
    ("training", "course"): bind(get_course),
    ("training", "course-status"): bind(set_course_status),
    ("training", "session-add"): bind(schedule_session, required_dates=("starts_on",)),
    ("training", "sessions"): bind(list_sessions, dates=("from_date", "to_date")),
    ("training", "session"): bind(get_session),
    ("training", "session-publish"): bind(publish_session),
    ("training", "session-cancel"): bind(cancel_session),
    ("training", "session-reschedule"): bind(reschedule_session, required_dates=("starts_on",)),
    ("training", "book"): bind(book_member),
    ("training", "bookings"): bind(list_bookings),
    ("training", "booking-cancel"): bind(cancel_booking),
    ("training", "complete"): _complete,
    ("training", "matrix"): _matrix,
    ("report", "training-matrix"): _matrix,
    ("report", "training-expiry"): bind(expiry_forecast, dates=("as_of",)),
    ("report", "training-sessions"): bind(session_fill_report, dates=("from_date",)),
}


register, register_reports, dispatch = cli_module(
    groups=(("training", "training records, courses and sessions", _COMMANDS),),
    reports=_REPORTS,
    handlers=_HANDLERS,
)
