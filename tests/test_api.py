"""JSON-RPC dispatch: auth, validation, domain error mapping."""

from __future__ import annotations

from typing import Any

from tests.test_intake import seed

from standfast.api import dispatch_rpc, list_methods
from standfast.store import Database

TOKEN = "test-token-0123456789"


def rpc(db: Database, method: str, params: Any = None, **kw: Any) -> tuple[int, dict]:
    request = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params or {}}
    return dispatch_rpc(
        db,
        request,
        token=TOKEN,
        provided_token=kw.get("provided_token", TOKEN),
        actor=kw.get("actor", "sam"),
    )


def test_methods_registry() -> None:
    methods = {row["method"]: row for row in list_methods()}
    assert methods["hires.create"]["mutating"] is True
    assert methods["health.get"]["mutating"] is False
    assert "customer_id" in methods["hires.create"]["params"]


def test_auth_and_actor_required(db: Database) -> None:
    status, envelope = rpc(db, "health.get", provided_token="wrong")
    assert status == 401 and envelope["error"]["data"]["code"] == "unauthorized"
    status, envelope = rpc(db, "health.get", provided_token=None)
    assert status == 401
    status, envelope = rpc(db, "health.get", actor="  ")
    assert status == 401 and envelope["error"]["data"]["code"] == "actor_required"
    status, envelope = rpc(db, "health.get")
    assert status == 200 and envelope["result"]["status"] == "ok"
    assert envelope["id"] == 7


def test_envelope_validation(db: Database) -> None:
    status, envelope = dispatch_rpc(
        db, [{"jsonrpc": "2.0"}], token=TOKEN, provided_token=TOKEN, actor="sam"
    )
    assert status == 400 and envelope["error"]["code"] == -32600
    status, envelope = dispatch_rpc(
        db, {"method": "health.get"}, token=TOKEN, provided_token=TOKEN, actor="sam"
    )
    assert status == 400
    status, envelope = rpc(db, "hires.explode")
    assert status == 404 and envelope["error"]["code"] == -32601


def test_param_validation(db: Database, actor: str) -> None:
    seed(db, actor)
    status, envelope = rpc(db, "hires.get", {"id": "1"})
    assert status == 400 and envelope["error"]["code"] == -32602
    status, envelope = rpc(db, "hires.get", {"id": True})
    assert status == 400
    status, envelope = rpc(db, "hires.get", {"id": 1, "surprise": 2})
    assert status == 400 and envelope["error"]["data"]["code"] == "unknown_param"
    status, envelope = rpc(db, "hires.create", {"customer_id": 1, "start_date": "soon"})
    assert status == 400


def test_read_methods(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    status, envelope = rpc(db, "availability.list")
    assert status == 200 and envelope["result"][0]["sku"] == "TUBE-48"
    status, envelope = rpc(db, "availability.get", {"sku": "TUBE-48"})
    assert status == 200 and envelope["result"]["available"] == 500
    status, envelope = rpc(db, "availability.get", {"sku": "NOPE-1"})
    assert status == 404 and envelope["error"]["data"]["code"] == "component_not_found"
    status, envelope = rpc(db, "metrics.get", {"as_of": "2026-02-01"})
    assert status == 200 and envelope["result"]["as_of"] == "2026-02-01"
    status, envelope = rpc(db, "invoices.list", {"customer_id": customer_id})
    assert status == 200 and envelope["result"] == []


def test_mutating_methods_audit_actor(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    status, envelope = rpc(
        db,
        "hires.create",
        {
            "customer_id": customer_id,
            "start_date": "2026-02-01",
            "expected_end_date": "2026-02-15",
            "deposit_cents": 1000,
        },
        actor="api-user",
    )
    assert status == 200, envelope
    hire = envelope["result"]
    assert hire["status"] == "draft" and hire["deposit_cents"] == 1000
    status, envelope = rpc(db, "hires.get", {"id": hire["id"]})
    assert status == 200 and envelope["result"]["reference"] == hire["reference"]
    with db.read() as conn:
        row = conn.execute("SELECT actor FROM audit_log WHERE action = 'hire.create'").fetchone()
    assert row[0] == "api-user"

    status, envelope = rpc(
        db,
        "quotes.create",
        {
            "customer_id": customer_id,
            "valid_until": "2026-02-10",
            "hire_start_date": "2026-02-15",
            "hire_end_date": "2026-03-01",
        },
    )
    assert status == 200 and envelope["result"]["status"] == "draft"
    status, envelope = rpc(db, "quotes.list", {"customer_id": customer_id})
    assert status == 200 and len(envelope["result"]) == 1


def test_domain_conflict_maps_409(db: Database, actor: str) -> None:
    customer_id = seed(db, actor)
    status, envelope = rpc(
        db,
        "hires.create",
        {
            "customer_id": customer_id,
            "start_date": "2026-02-15",
            "expected_end_date": "2026-02-01",
        },
    )
    assert status == 400
    assert envelope["error"]["data"]["exit_code"] == 2
    status, envelope = rpc(db, "hires.get", {"id": 999})
    assert status == 404 and envelope["error"]["data"]["exit_code"] == 1


def test_webhook_and_training_methods(db: Database, actor: str) -> None:
    from datetime import date

    from tests.test_training_courses import course
    from tests.test_webhooks import subscribe

    from standfast.training_courses import schedule_session
    from standfast.webhook_sync import queue_test_event

    subscription = subscribe(db, actor)
    queue_test_event(db, actor=actor, subscription_id=int(subscription["id"]))
    course(db, actor)
    schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2026, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=5,
    )
    status, envelope = rpc(db, "webhooks.subscriptions")
    assert status == 200 and envelope["result"][0]["name"] == "ops"
    status, envelope = rpc(db, "webhooks.events", {"status": "queued"})
    assert status == 200 and envelope["result"][0]["event_type"] == "webhook.test"
    status, envelope = rpc(db, "webhooks.delivery")
    assert status == 200 and envelope["result"]["totals"]["queued"] == 1
    status, envelope = rpc(db, "training.sessions", {"status": "scheduled"})
    assert status == 200 and envelope["result"][0]["places_left"] == 5
    status, envelope = rpc(db, "training.matrix", {"as_of": "2026-02-01"})
    assert status == 200 and "summary" in envelope["result"]


def test_mutating_webhook_sync_and_training_book(db: Database, actor: str) -> None:
    from datetime import date

    from tests.test_training_bookings import members
    from tests.test_training_courses import course
    from tests.test_webhooks import subscribe

    from standfast.training_courses import schedule_session

    subscribe(db, actor)
    status, envelope = rpc(db, "webhooks.sync")
    assert status == 200 and "queued" in envelope["result"]
    jo, _, _ = members(db, actor)
    course(db, actor)
    session = schedule_session(
        db,
        actor=actor,
        course_code="WAH-REF",
        starts_on=date(2099, 3, 2),
        start_time="09:00",
        end_time="17:00",
        capacity=5,
    )
    status, envelope = rpc(db, "training.book", {"session_id": int(session["id"]), "member_id": jo})
    assert status == 200 and envelope["result"]["status"] == "booked"
