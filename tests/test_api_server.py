"""API HTTP shell: token loading, bind rules, localhost integration."""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from standfast.api_server import load_token, make_server, require_bind_allowed
from standfast.errors import ValidationError
from standfast.store import Database

TOKEN = "integration-token-0123456789"


def test_load_token_from_env() -> None:
    assert load_token(environ={"STANDFAST_API_TOKEN": TOKEN}) == TOKEN
    with pytest.raises(ValidationError) as exc:
        load_token(environ={})
    assert exc.value.code == "api_token_missing"
    with pytest.raises(ValidationError) as exc:
        load_token(environ={"STANDFAST_API_TOKEN": "short"})
    assert exc.value.code == "api_token_too_short"


@pytest.mark.xfail(
    sys.platform == "win32",
    reason="POSIX file permissions not enforced on Windows",
    strict=False,
)
def test_load_token_file_permissions(tmp_path: Path) -> None:
    path = tmp_path / "token"
    path.write_text(TOKEN + "\n")
    os.chmod(path, 0o644)
    with pytest.raises(ValidationError) as exc:
        load_token(token_file=path)
    assert exc.value.code == "api_token_file_permissions"
    os.chmod(path, 0o600)
    assert load_token(token_file=path) == TOKEN
    with pytest.raises(ValidationError):
        load_token(token_file=tmp_path / "missing")


def test_bind_rules() -> None:
    require_bind_allowed("127.0.0.1", allow_non_loopback=False)
    require_bind_allowed("localhost", allow_non_loopback=False)
    with pytest.raises(ValidationError) as exc:
        require_bind_allowed("0.0.0.0", allow_non_loopback=False)  # noqa: S104
    assert exc.value.code == "api_bind_refused"
    require_bind_allowed("0.0.0.0", allow_non_loopback=True)  # noqa: S104


@pytest.fixture
def server(db: Database) -> Iterator[str]:
    httpd = make_server(db.path, token=TOKEN, host="127.0.0.1", port=0, max_body_bytes=1024)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def post(url: str, body: bytes, headers: dict[str, str]) -> tuple[int, dict]:
    request = urllib.request.Request(  # noqa: S310 - test localhost URL
        url, data=body, method="POST", headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            return int(response.status), json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return int(exc.code), json.loads(exc.read())


AUTH = {
    "Authorization": f"Bearer {TOKEN}",
    "X-Standfast-Actor": "sam",
    "Content-Type": "application/json",
}


def test_localhost_rpc_round_trip(server: str) -> None:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "health.get", "params": {}}).encode()
    status, envelope = post(server + "/rpc", body, AUTH)
    assert status == 200 and envelope["result"]["status"] == "ok"


def test_http_refusals(server: str) -> None:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "health.get"}).encode()
    status, envelope = post(server + "/rpc", body, {"Content-Type": "application/json"})
    assert status == 401 and envelope["error"]["data"]["code"] == "unauthorized"
    status, _ = post(server + "/elsewhere", body, AUTH)
    assert status == 404
    status, envelope = post(server + "/rpc", b"not json", AUTH)
    assert status == 400 and envelope["error"]["data"]["code"] == "parse_error"
    status, envelope = post(server + "/rpc", body, {**AUTH, "Content-Type": "text/plain"})
    assert status == 415
    status, envelope = post(server + "/rpc", b"x" * 2048, AUTH)
    assert status == 413 and envelope["error"]["data"]["code"] == "body_too_large"
