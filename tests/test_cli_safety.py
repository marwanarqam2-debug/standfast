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
