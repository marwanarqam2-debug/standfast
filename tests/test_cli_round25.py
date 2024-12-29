"""Round-25 CLI: optimise, checklist and portal through the entry point."""

from __future__ import annotations

import json


def seed_cli(cli) -> None:
    assert cli("init")[0] == 0
    assert cli("customer", "add", "--name", "Acme", "--credit-limit", "100000")[0] == 0
    code, _out, err = cli(
        "component",
        "add",
        "--sku",
        "TUBE-1",
        "--name",
        "Tube",
        "--category",
        "tube",
        "--stock",
        "10",
        "--weekly-rate",
        "10.00",
    )
    assert code == 0, err


def test_optimise_cli(cli) -> None:
    seed_cli(cli)
    code, out, err = cli("optimise", "run", "--as-of", "2026-03-02", as_json=True)
    assert code == 0, err
    run = json.loads(out)
    assert run["reference"].startswith("OPT-")
    assert run["status"] == "draft"
    code, out, _err = cli("optimise", "list", as_json=True)
    assert code == 0
    assert len(json.loads(out)) == 1
    code, out, _err = cli("optimise", "summary", "1", as_json=True)
    assert code == 0
    assert json.loads(out)["components"] >= 1
    code, _out, _err = cli("optimise", "capital", "1")
    assert code == 0
    code, _out, _err = cli("optimise", "exposed", "1")
    assert code == 0
    code, out, err = cli("optimise", "apply", "1", as_json=True)
    assert code == 0, err
    applied = json.loads(out)
    assert applied["status"] == "applied"
    code, _out, err = cli("optimise", "apply", "1")
    assert code == 1
    assert "applied" in err
    code, _out, _err = cli("optimise", "archive", "1")
    assert code == 1
    code, _out, _err = cli("optimise", "show", "999")
    assert code == 1


def test_optimise_run_validation_cli(cli) -> None:
    seed_cli(cli)
    code, _out, err = cli("optimise", "run", "--as-of", "2026-03-02", "--service-level-bp", "100")
    assert code == 2
    assert err


def test_checklist_cli(cli) -> None:
    seed_cli(cli)
    code, out, err = cli("checklist", "template-standard", as_json=True)
    assert code == 0, err
    template = json.loads(out)
    assert template["code"] == "STANDARD"
    assert len(template["items"]) == 10
    code, out, _err = cli("checklist", "template-list", as_json=True)
    assert code == 0
    assert len(json.loads(out)) == 1
    code, _out, _err = cli("checklist", "template-show", "1")
    assert code == 0
    # No on-hire hire exists, so starting must refuse loudly.
    code, _out, err = cli(
        "checklist",
        "start",
        "--template-id",
        "1",
        "--hire-id",
        "1",
        "--started-on",
        "2026-12-20",
    )
    assert code == 1
    assert err
    code, out, _err = cli("checklist", "trend-items", as_json=True)
    assert code == 0
    assert json.loads(out)["items"] == []
    code, _out, _err = cli("checklist", "trend-customers")
    assert code == 0
    code, _out, _err = cli("checklist", "trend-sites")
    assert code == 0


def test_checklist_template_cli(cli) -> None:
    seed_cli(cli)
    code, out, err = cli(
        "checklist", "template-add", "--code", "MINI", "--name", "Mini", as_json=True
    )
    assert code == 0, err
    assert json.loads(out)["code"] == "MINI"
    code, _out, err = cli(
        "checklist",
        "item-add",
        "1",
        "--prompt",
        "Ties secure",
        "--severity",
        "critical",
    )
    assert code == 0, err
    code, _out, _err = cli("checklist", "template-retire", "1")
    assert code == 0
    code, _out, _err = cli("checklist", "item-add", "1", "--prompt", "More", "--severity", "minor")
    assert code == 1


def test_portal_cli(cli) -> None:
    seed_cli(cli)
    code, out, err = cli(
        "portal",
        "add",
        "--customer-id",
        "1",
        "--name",
        "Monthly",
        "--sections",
        "hires,balance",
        "--cadence",
        "monthly",
        "--first-due-on",
        "2026-12-01",
        as_json=True,
    )
    assert code == 0, err
    pack = json.loads(out)
    assert pack["reference"].startswith("PPACK-")
    code, out, _err = cli("portal", "due", "--as-of", "2026-12-02", as_json=True)
    assert code == 0
    assert len(json.loads(out)) == 1
    code, out, err = cli("portal", "generate", "1", "--generated-on", "2026-12-02", as_json=True)
    assert code == 0, err
    generated = json.loads(out)
    assert generated["sent"] is False
    assert generated["manifest_sha256"]
    code, out, _err = cli("portal", "show", "1", as_json=True)
    assert code == 0
    shown = json.loads(out)
    assert len(shown["generations"]) == 1
    assert shown["next_due_on"] == "2027-01-01"
    code, _out, _err = cli("portal", "pause", "1")
    assert code == 0
    code, _out, _err = cli("portal", "generate", "1", "--generated-on", "2026-12-03")
    assert code == 1
    code, _out, _err = cli("portal", "resume", "1")
    assert code == 0
    code, _out, _err = cli("portal", "archive", "1")
    assert code == 0
    code, out, _err = cli("portal", "list", "--status", "archived", as_json=True)
    assert code == 0
    assert len(json.loads(out)) == 1


def test_portal_validation_cli(cli) -> None:
    seed_cli(cli)
    code, _out, err = cli(
        "portal",
        "add",
        "--customer-id",
        "1",
        "--name",
        "Bad",
        "--sections",
        "hires,secrets",
        "--cadence",
        "monthly",
        "--first-due-on",
        "2026-12-01",
    )
    assert code == 2
    assert "secrets" in err


def test_notify_round25_cli(cli) -> None:
    seed_cli(cli)
    assert cli("notify", "install-defaults")[0] == 0
    code, out, err = cli("notify", "portal-reminders", "--as-of", "2026-12-02", as_json=True)
    assert code == 0, err
    assert json.loads(out)["queued"] == 0
    code, out, err = cli("notify", "checklist-reminders", "--as-of", "2026-12-02", as_json=True)
    assert code == 0, err
    assert json.loads(out)["queued"] == 0
