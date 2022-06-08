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
