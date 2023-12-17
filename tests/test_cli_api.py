"""API CLI: methods listing and serve validation (never binds)."""

from __future__ import annotations

import json

import pytest
from tests.conftest import CliRunner
from tests.test_cli_intake import seed_cli


def test_api_methods_cli(cli: CliRunner) -> None:
    seed_cli(cli)
    code, out, _ = cli("api", "methods", as_json=True)
    assert code == 0
    methods = {row["method"] for row in json.loads(out)}
    assert {"health.get", "hires.create", "invoices.get"} <= methods


def test_api_serve_requires_token(cli: CliRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    seed_cli(cli)
    monkeypatch.delenv("STANDFAST_API_TOKEN", raising=False)
    code, _, err = cli("api", "serve")
    assert code == 2 and "api_token_missing" in err


def test_api_serve_refuses_non_loopback(cli: CliRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    seed_cli(cli)
    monkeypatch.setenv("STANDFAST_API_TOKEN", "cli-token-0123456789")
    code, _, err = cli("api", "serve", "--host", "0.0.0.0")  # noqa: S104
    assert code == 2 and "api_bind_refused" in err
