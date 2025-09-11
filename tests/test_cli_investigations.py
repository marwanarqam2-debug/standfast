"""Investigation CLI: text, JSON, exit codes through the real entry point."""

from __future__ import annotations

import json

from tests.conftest import CliRunner


def _seed(cli: CliRunner) -> None:
    code, _, err = cli("init")
    assert code == 0, err
    code, out, err = cli(
        "incident",
        "record",
        "--occurred-on",
        "2026-12-20",
        "--severity",
        "moderate",
        "--description",
        "Board slipped",
        "--reported-by",
        "Jo Mercer",
        "--reported-on",
        "2026-12-20",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["id"] == 1


def test_investigation_cli_flow(cli: CliRunner) -> None:
    _seed(cli)
    code, out, err = cli(
        "investigation",
        "open",
        "--incident-id",
        "1",
        "--title",
        "Board slip investigation",
        "--lead-investigator",
        "lee",
        "--opened-on",
        "2026-12-21",
        "--due-on",
        "2027-01-04",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["reference"] == "INVG-000001"
    code, out, err = cli(
        "investigation",
        "evidence",
        "1",
        "--kind",
        "photo",
        "--description",
        "Toe boards missing",
        "--collected-by",
        "lee",
        "--collected-on",
        "2026-12-21",
        as_json=True,
    )
    assert code == 0, err
    code, out, err = cli(
        "investigation",
        "recommend",
        "1",
        "--description",
        "Fit toe boards before access",
        "--owner",
        "pat",
        "--due-on",
        "2027-01-10",
        "--priority",
        "high",
        as_json=True,
    )
    assert code == 0, err
    recommendation_id = json.loads(out)["id"]
    code, _, err = cli(
        "investigation",
        "action",
        str(recommendation_id),
        "--actioned-on",
        "2026-12-28",
        as_json=True,
    )
    assert code == 0, err
    code, _, err = cli(
        "investigation",
        "conclude",
        "1",
        "--root-cause-category",
        "procedure",
        "--root-cause-detail",
        "Toe boards not fitted",
        "--findings-summary",
        "Lift 3 lacked toe boards",
        "--concluded-on",
        "2026-12-28",
        actor="lee",
        as_json=True,
    )
    assert code == 0, err
    # lead investigator cannot sign off: conflict, exit 1
    code, _, err = cli(
        "investigation",
        "sign-off",
        "1",
        "--signed-off-on",
        "2026-12-29",
        actor="lee",
        as_json=True,
    )
    assert code == 1
    assert "investigation_signoff_segregation" in err
    code, out, err = cli(
        "investigation",
        "sign-off",
        "1",
        "--signed-off-on",
        "2026-12-29",
        actor="pat",
        as_json=True,
    )
    assert code == 0, err
    assert json.loads(out)["status"] == "signed_off"
    code, out, err = cli("investigation", "show", "1")
    assert code == 0, err
    assert "INVG-000001" in out
    code, out, err = cli("report", "root-causes", as_json=True)
    assert code == 0, err
    assert json.loads(out)["total"] == 1
    code, out, err = cli("report", "investigations", "--as-of", "2027-01-01", as_json=True)
    assert code == 0, err
    assert json.loads(out)["signoff_rate_bp"] == 10000


def test_investigation_cli_unknown_id(cli: CliRunner) -> None:
    _seed(cli)
    code, _, err = cli("investigation", "show", "99", as_json=True)
    assert code == 1
    assert "investigation_not_found" in err
