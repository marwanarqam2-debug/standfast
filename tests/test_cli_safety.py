"""CLI end-to-end: certification, training, permits, RAMS, incidents."""

from __future__ import annotations

import json

import pytest

from standfast.cli import main


@pytest.fixture
def cli(tmp_path, capsys):
    db_path = str(tmp_path / "yard.db")

    def run(*argv: str, actor: str | None = "sam", as_json: bool = False):
        args = ["--db", db_path]
        if actor is not None:
            args += ["--actor", actor]
        if as_json:
            args.append("--json")
        code = main([*args, *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def seed(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme Builders")[0] == 0
    assert cli("site", "add", "--customer-id", "1", "--name", "Depot")[0] == 0
    code, out, _ = cli(
        "crew",
        "add",
        "--name",
        "Alpha",
        "--member",
        "Jo Mercer:supervisor",
        "--member",
        "Pat Doyle:scaffolder",
        as_json=True,
    )
    assert code == 0, out


def test_job_schedule_permit_and_rams_flags(cli) -> None:
    seed(cli)
    code, out, _ = cli(
        "job",
        "schedule",
        "--kind",
        "repair",
        "--date",
        "2026-02-02",
        "--start",
        "08:00",
        "--end",
        "12:00",
        "--customer-id",
        "1",
        "--site-id",
        "1",
        "--crew-id",
        "1",
        "--permit-required",
        "--rams-required",
        as_json=True,
    )
    assert code == 0, out
    job = json.loads(out)
    assert job["permit_required"] == 1
    assert job["rams_required"] == 1
    code, _, err = cli("job", "start", "1")
    assert code == 1
    assert "job_permit_required" in err


def test_certification_cli_flow(cli) -> None:
    seed(cli)
    code, out, _ = cli("certification-type", "list", as_json=True)
    assert code == 0
    assert "SCAFFOLDER" in {row["code"] for row in json.loads(out)}
    code, out, _ = cli(
        "certification-type",
        "add",
        "--code",
        "confined-space",
        "--name",
        "Confined space",
        "--validity-months",
        "24",
        as_json=True,
    )
    assert code == 0, out
    assert json.loads(out)["code"] == "CONFINED-SPACE"
    code, out, _ = cli("certification-requirement", "install-standard", as_json=True)
    assert json.loads(out)["installed"] == 22
    code, out, _ = cli(
        "certification",
        "eligibility",
        "--crew-id",
        "1",
        "--job-kind",
        "erect",
        "--date",
        "2026-02-02",
        as_json=True,
    )
    assert code == 0
    result = json.loads(out)
    assert result["eligible"] is False
    assert len(result["gaps"]) == 4
    # Grant both cards to both members (member ids 1 and 2).
    for member_id in ("1", "2"):
        for code_name in ("SCAFFOLDER", "WORKING_AT_HEIGHT"):
            code, out, err = cli(
                "certification",
                "grant",
                "--member-id",
                member_id,
                "--code",
                code_name,
                "--issued-on",
                "2026-01-01",
                as_json=True,
            )
            assert code == 0, err
    code, out, _ = cli(
        "certification",
        "eligibility",
        "--crew-id",
        "1",
        "--job-kind",
        "erect",
        "--date",
        "2026-02-02",
        as_json=True,
    )
    assert json.loads(out)["eligible"] is True
    code, out, _ = cli("certification", "list", "--crew-id", "1", as_json=True)
    assert len(json.loads(out)) == 4
    code, out, _ = cli("certification", "renew", "1", "--issued-on", "2026-06-01", as_json=True)
    assert json.loads(out)["renewed_from_id"] == 1
    code, _, err = cli(
        "certification",
        "revoke",
        "2",
        "--date",
        "2026-06-02",
        "--reason",
        "withdrawn",
    )
    assert code == 0, err
    code, out, _ = cli(
        "report",
        "expiring-certifications",
        "--as-of",
        "2031-01-01",
        "--within-days",
        "90",
        as_json=True,
    )
    assert code == 0
    assert json.loads(out)  # cards from 2026 expire by 2031


def test_training_cli_flow(cli) -> None:
    seed(cli)
    code, out, err = cli(
        "training",
        "record",
        "--member-id",
        "1",
        "--title",
        "Height refresher",
        "--completed-on",
        "2026-01-10",
        "--result",
        "pass",
        "--code",
        "WORKING_AT_HEIGHT",
        "--expires-on",
        "2029-01-09",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["type_code"] == "WORKING_AT_HEIGHT"
    code, out, _ = cli("training", "list", "--member-id", "1", as_json=True)
    assert len(json.loads(out)) == 1
    code, out, _ = cli(
        "training",
        "expiring",
        "--as-of",
        "2029-01-01",
        "--within-days",
        "30",
        as_json=True,
    )
    assert json.loads(out)[0]["status"] == "expiring"
    # Text output works too.
    code, out, _ = cli("training", "list")
    assert code == 0 and "Height refresher" in out


def test_permit_cli_flow_and_job_start(cli) -> None:
    seed(cli)
    code, out, err = cli(
        "job",
        "schedule",
        "--kind",
        "repair",
        "--date",
        "2026-02-02",
        "--start",
        "08:00",
        "--end",
        "12:00",
        "--customer-id",
        "1",
        "--site-id",
        "1",
        "--permit-required",
        as_json=True,
    )
    assert code == 0, err
    code, out, err = cli(
        "permit",
        "create",
        "--kind",
        "working_at_height",
        "--issued-on",
        "2026-01-20",
        "--expires-on",
        "2026-02-20",
        "--job-id",
        "1",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["reference"] == "PERMIT-000001"
    code, _, err = cli("job", "start", "1")
    assert code == 1 and "pending" in err
    code, out, _ = cli("permit", "approve", "1", "--date", "2026-01-21", as_json=True)
    assert json.loads(out)["status"] == "approved"
    code, out, _ = cli("job", "start", "1", as_json=True)
    assert code == 0
    assert json.loads(out)["status"] == "in_progress"
    code, out, _ = cli("report", "permit-expiry", "--as-of", "2026-02-01", as_json=True)
    assert json.loads(out)[0]["derived_status"] == "expiring"
    code, out, _ = cli(
        "permit", "list", "--status", "approved", "--as-of", "2026-02-01", as_json=True
    )
    assert len(json.loads(out)) == 1


def test_rams_cli_flow_and_segregation(cli) -> None:
    seed(cli)
    code, out, err = cli(
        "risk-assessment",
        "create",
        "--title",
        "Erect facade",
        "--assessor",
        "Jo Mercer",
        "--assessed-on",
        "2026-01-20",
        "--site-id",
        "1",
        "--hazard",
        "Fall from height:3:5:1:5:Harness clipped to ledger",
        "--hazard",
        "Dropped fitting:3:4:2:3:Exclusion zone",
        as_json=True,
    )
    assert code == 0, err
    assessment = json.loads(out)
    assert assessment["residual_risk_score"] == 6
    assert assessment["hazard_count"] == 2
    # The assessor cannot approve their own assessment.
    code, _, err = cli("risk-assessment", "approve", "1", actor="Jo Mercer")
    assert code == 1 and "rams_approver_is_assessor" in err
    code, out, _ = cli(
        "risk-assessment",
        "approve",
        "1",
        "--date",
        "2026-01-21",
        actor="Pat Doyle",
        as_json=True,
    )
    assert json.loads(out)["status"] == "approved"
    code, out, _ = cli("risk-assessment", "show", "1")
    assert code == 0 and "Fall from height" in out
    code, _, err = cli(
        "risk-assessment",
        "create",
        "--title",
        "Bad",
        "--assessor",
        "Jo",
        "--assessed-on",
        "2026-01-20",
        "--hazard",
        "nonsense",
    )
    assert code == 2 and "hazard_format_invalid" in err


def test_incident_cli_flow(cli) -> None:
    seed(cli)
    code, out, err = cli(
        "incident",
        "record",
        "--occurred-on",
        "2026-02-02",
        "--severity",
        "moderate",
        "--description",
        "Sprained ankle",
        "--reported-by",
        "Jo Mercer",
        "--reported-on",
        "2026-02-02",
        "--site-id",
        "1",
        "--injured-member-id",
        "2",
        "--lost-time",
        "--lost-days",
        "3",
        as_json=True,
    )
    assert code == 0, err
    incident = json.loads(out)
    assert incident["reference"] == "INC-000001"
    assert incident["injured_member_name"] == "Pat Doyle"
    code, out, err = cli(
        "corrective-action",
        "add",
        "--incident-id",
        "1",
        "--description",
        "Ladder briefing",
        "--owner",
        "Jo Mercer",
        "--due-on",
        "2026-02-09",
        as_json=True,
    )
    assert code == 0, err
    code, _, err = cli("incident", "status", "1", "closed", "--root-cause", "Wet rungs")
    assert code == 1 and "incident_open_actions" in err
    code, out, _ = cli("report", "overdue-actions", "--as-of", "2026-02-15", as_json=True)
    assert json.loads(out)[0]["days_overdue"] == 6
    code, _, _ = cli("corrective-action", "complete", "1", "--date", "2026-02-08")
    assert code == 0
    code, out, _ = cli(
        "incident",
        "status",
        "1",
        "closed",
        "--root-cause",
        "Wet rungs",
        "--date",
        "2026-02-10",
        as_json=True,
    )
    assert json.loads(out)["status"] == "closed"
    code, out, _ = cli(
        "report",
        "incident-rate",
        "--from",
        "2026-02-01",
        "--to",
        "2026-02-28",
        as_json=True,
    )
    report = json.loads(out)
    assert report["total_incidents"] == 1
    assert report["lost_time_incidents"] == 1
    # No completed jobs, so no fabricated rate.
    assert report["all_incidents_per_100k_crew_hours"] is None
    code, out, _ = cli("incident", "list", "--severity", "moderate")
    assert code == 0 and "INC-000001" in out
