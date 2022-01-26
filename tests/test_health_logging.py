from __future__ import annotations

import json
import logging

import pytest

from standfast import __version__
from standfast.cli import main
from standfast.errors import ValidationError
from standfast.health import health_check
from standfast.logsetup import JsonFormatter, configure_logging, get_logger
from standfast.store import MIGRATIONS, Database


def test_health_ok_on_initialised_database(db: Database) -> None:
    report = health_check(db)
    assert report["status"] == "ok"
    assert report["version"] == __version__
    assert report["schema_version"] == MIGRATIONS[-1][0]
    assert report["integrity"] == "ok"
    assert report["foreign_key_violations"] == 0


def test_health_reports_missing_database_without_raising(tmp_path) -> None:
    report = health_check(Database(tmp_path / "nope.db"))
    assert report["status"] == "error"
    assert "does not exist" in report["detail"]


def test_health_flags_pending_migrations(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute("DELETE FROM schema_migrations WHERE version = ?", (MIGRATIONS[-1][0],))
    report = health_check(db)
    assert report["status"] == "error"
    assert "standfast init" in report["detail"]


def test_health_cli_exit_codes(tmp_path, capsys) -> None:
    db_path = str(tmp_path / "yard.db")
    assert main(["--db", db_path, "--json", "health"]) == 2
    unhealthy = json.loads(capsys.readouterr().out)
    assert unhealthy["status"] == "error"
    assert main(["--db", db_path, "init"]) == 0
    capsys.readouterr()
    assert main(["--db", db_path, "--json", "health"]) == 0
    healthy = json.loads(capsys.readouterr().out)
    assert healthy["status"] == "ok"
    assert healthy["schema_version"] == MIGRATIONS[-1][0]


def test_json_formatter_includes_structured_fields() -> None:
    record = logging.LogRecord(
        "standfast.cli", logging.INFO, __file__, 1, "command completed", (), None
    )
    record.command = "job"
    record.actor = "sam"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["level"] == "INFO"
    assert payload["logger"] == "standfast.cli"
    assert payload["message"] == "command completed"
    assert payload["command"] == "job"
    assert payload["actor"] == "sam"
    assert "time" in payload


def test_configure_logging_rejects_bad_env() -> None:
    with pytest.raises(ValidationError) as raised:
        configure_logging({"STANDFAST_LOG_FORMAT": "yaml"})
    assert raised.value.code == "log_format_invalid"
    with pytest.raises(ValidationError) as raised:
        configure_logging({"STANDFAST_LOG_LEVEL": "chatty"})
    assert raised.value.code == "log_level_invalid"


def test_cli_logs_mutations_as_json_to_stderr(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("STANDFAST_LOG_FORMAT", "json")
    monkeypatch.setenv("STANDFAST_LOG_LEVEL", "INFO")
    db_path = str(tmp_path / "yard.db")
    assert main(["--db", db_path, "init"]) == 0
    capsys.readouterr()
    code = main(
        ["--db", db_path, "--actor", "sam", "--json", "customer", "add", "--name", "Acme Builders"]
    )
    captured = capsys.readouterr()
    assert code == 0
    # stdout stays clean JSON; the log line is on stderr.
    assert json.loads(captured.out)["name"] == "Acme Builders"
    log_line = json.loads(captured.err.strip().splitlines()[-1])
    assert log_line["message"] == "command completed"
    assert log_line["command"] == "customer"
    assert log_line["actor"] == "sam"
    # Argument values (customer details) are never logged.
    assert "Acme" not in captured.err


def test_cli_logs_failures_with_error_code(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setenv("STANDFAST_LOG_FORMAT", "json")
    monkeypatch.setenv("STANDFAST_LOG_LEVEL", "INFO")
    db_path = str(tmp_path / "yard.db")
    assert main(["--db", db_path, "init"]) == 0
    capsys.readouterr()
    code = main(["--db", db_path, "--json", "customer", "show", "999"])
    captured = capsys.readouterr()
    assert code == 1
    lines = captured.err.strip().splitlines()
    log_line = json.loads(lines[0])
    assert log_line["level"] == "INFO"
    assert log_line["error_code"] == "customer_not_found"
    assert json.loads(lines[-1])["error"]["code"] == "customer_not_found"


def test_get_logger_namespaces_under_standfast() -> None:
    assert get_logger("cli").name == "standfast.cli"


def test_health_flags_foreign_key_violations(db: Database) -> None:
    import sqlite3

    conn = sqlite3.connect(db.path)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        "INSERT INTO inspection_defects (inspection_id, description, severity,"
        " created_at) VALUES (999, 'orphan defect', 'minor', '2026-01-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()
    report = health_check(db)
    assert report["status"] == "error"
    assert report["foreign_key_violations"] == 1
