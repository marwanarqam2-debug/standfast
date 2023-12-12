"""Training planning CLI through the real entry point."""

from __future__ import annotations

import json
from datetime import date, timedelta

from tests.conftest import CliRunner
from tests.test_cli_safety import seed


def test_training_planning_cli_flow(cli: CliRunner) -> None:
    seed(cli)
    assert cli("certification-requirement", "install-standard")[0] == 0
    code, out, _ = cli(
        "training",
        "course-add",
        "--code",
        "WAH-REF",
        "--title",
        "Working at height refresher",
        "--duration-minutes",
        "480",
        "--certification-code",
        "working_at_height",
        "--validity-months",
        "36",
        as_json=True,
    )
    assert code == 0, out
    starts = (date.today() + timedelta(days=14)).isoformat()
    code, out, _ = cli(
        "training",
        "session-add",
        "--course-code",
        "WAH-REF",
        "--starts-on",
        starts,
        "--start-time",
        "09:00",
        "--end-time",
        "17:00",
        "--capacity",
        "1",
        as_json=True,
    )
    assert code == 0, out
    session_id = json.loads(out)["id"]

    code, out, _ = cli(
        "training",
        "book",
        "--session-id",
        str(session_id),
        "--member-id",
        "1",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["status"] == "booked"
    code, out, _ = cli(
        "training",
        "book",
        "--session-id",
        str(session_id),
        "--member-id",
        "2",
        as_json=True,
    )
    assert code == 0 and json.loads(out)["status"] == "waitlisted"

    code, out, _ = cli("report", "training-sessions", as_json=True)
    assert code == 0 and json.loads(out)["sessions"][0]["fill_basis_points"] == 10000

    code, out, _ = cli(
        "training",
        "complete",
        str(session_id),
        "--result",
        "1:pass",
        "--grant-certifications",
        as_json=True,
    )
    assert code == 0, out
    completed = json.loads(out)
    assert completed["outcomes"][0]["certification_id"] is not None
    assert completed["waitlist_not_admitted"] == 1

    code, out, _ = cli("training", "matrix", "--as-of", starts, as_json=True)
    assert code == 0
    matrix = json.loads(out)
    jo = next(m for m in matrix["members"] if m["member_name"] == "Jo Mercer")
    cell = next(c for c in jo["cells"] if c["code"] == "WORKING_AT_HEIGHT")
    assert cell["state"] == "valid"
    code, out, _ = cli("report", "training-matrix", "--as-of", starts, as_json=True)
    assert code == 0 and json.loads(out)["summary"]["valid"] >= 1

    code, out, _ = cli("training", "courses", as_json=True)
    assert code == 0 and json.loads(out)[0]["code"] == "WAH-REF"
    code, out, _ = cli("training", "sessions", "--status", "completed", as_json=True)
    assert code == 0 and len(json.loads(out)) == 1
    code, out, _ = cli("training", "bookings", "--member-id", "1", as_json=True)
    assert code == 0 and json.loads(out)[0]["status"] == "attended"


def test_training_cli_errors(cli: CliRunner) -> None:
    seed(cli)
    code, _, err = cli("training", "course", "999")
    assert code == 1 and "training_course_not_found" in err
    code, _, err = cli("training", "complete", "999", "--result", "bogus")
    assert code == 2 and "training_result_invalid" in err
    code, _, err = cli("training", "book", "--session-id", "999", "--member-id", "1")
    assert code == 1 and "training_session_not_found" in err
