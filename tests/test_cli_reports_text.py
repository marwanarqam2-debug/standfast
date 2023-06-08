"""Text-mode CLI output for dispatch and site reports."""

from __future__ import annotations

from tests.test_cli_dispatch_sites import seed

from standfast.cli import main


def run_text(capsys, db_path: str, *argv: str) -> tuple[int, str]:
    code = main(["--db", db_path, "--actor", "sam", *argv])
    return code, capsys.readouterr().out


def test_dispatch_reports_text(capsys, tmp_path) -> None:
    db_path = str(tmp_path / "yard.db")
    ids = seed(db_path)
    code, out = run_text(
        capsys,
        db_path,
        "route",
        "plan",
        "--date",
        "2026-03-02",
        "--yard-id",
        str(ids["yard_id"]),
        "--deliveries",
        str(ids["delivery_id"]),
        "--vehicle-id",
        str(ids["vehicle_id"]),
    )
    assert code == 0 and "RTE-000001" in out
    code, out = run_text(capsys, db_path, "route", "board", "--date", "2026-03-02")
    assert code == 0 and "routes" in out
    code, out = run_text(capsys, db_path, "report", "driver-hours", "--date", "2026-03-02")
    assert code == 0
    code, out = run_text(capsys, db_path, "report", "fuel")
    assert code == 0


def test_site_reports_text(capsys, tmp_path) -> None:
    db_path = str(tmp_path / "yard.db")
    seed(db_path)
    for argv in (
        ("report", "induction-expiry", "--as-of", "2026-03-02"),
        ("report", "access-overdue", "--as-of", "2026-03-02"),
        ("report", "weather-delays", "--from", "2026-03-01", "--to", "2026-03-31"),
        ("report", "snags", "--as-of", "2026-03-02"),
        ("induction", "list"),
        ("access", "list"),
        ("toolbox", "list"),
        ("diary", "list"),
        ("weather", "list"),
        ("snag", "list"),
        ("fuel", "list"),
        ("route", "list"),
    ):
        code, _out = run_text(capsys, db_path, *argv)
        assert code == 0, argv
