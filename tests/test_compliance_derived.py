"""Derived obligations: sync, idempotence, retirement."""

from __future__ import annotations

from datetime import date

from standfast.compliance import complete_obligation, list_obligations
from standfast.compliance_derived import sync_derived_obligations
from standfast.store import Database

AS_OF = date(2026, 12, 25)
NOW = "2026-12-25T00:00:00+00:00"


def _seed(db: Database) -> None:
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO insurance_policies (reference, kind, insurer, policy_number,"
            " cover_limit_cents, valid_from, valid_to, created_by, created_at)"
            " VALUES ('POL-000001', 'plant', 'Acme Mutual', 'P-1', 1000000,"
            " '2026-01-01', '2027-01-01', 'sam', ?)",
            (NOW,),
        )
        conn.execute("INSERT INTO crews (name, created_at) VALUES ('Crew A', ?)", (NOW,))
        conn.execute(
            "INSERT INTO crew_members (crew_id, name, created_at) VALUES (1, 'Jo', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO certification_types (code, name, created_at)"
            " VALUES ('CISRS', 'CISRS scaffolder', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO crew_certifications (member_id, certification_type_id,"
            " issued_on, expires_on, created_by, created_at)"
            " VALUES (1, 1, '2022-03-01', '2027-02-28', 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO maintenance_schedules (asset_kind, equipment_name,"
            " service_kind, interval_days, next_due_on, created_by, created_at)"
            " VALUES ('equipment', 'Hoist 2', 'thorough examination', 180,"
            " '2027-01-15', 'sam', ?)",
            (NOW,),
        )
        conn.execute("INSERT INTO customers (name, created_at) VALUES ('Acme', ?)", (NOW,))
        conn.execute(
            "INSERT INTO hires (reference, customer_id, status, start_date,"
            " expected_end_date, created_by, created_at)"
            " VALUES ('HIRE-000001', 1, 'on_hire', '2026-12-01', '2027-02-01',"
            " 'sam', ?)",
            (NOW,),
        )
        conn.execute(
            "INSERT INTO inspections (hire_id, inspector, inspected_on, result,"
            " next_due_date, created_at)"
            " VALUES (1, 'Jo', '2026-12-20', 'pass', '2026-12-27', ?)",
            (NOW,),
        )


def test_sync_creates_then_is_idempotent(db: Database, actor: str) -> None:
    _seed(db)
    first = sync_derived_obligations(db, actor=actor)
    assert first["created"] == 4
    second = sync_derived_obligations(db, actor=actor)
    assert second == {
        "owner": "ops",
        "created": 0,
        "updated": 0,
        "unchanged": 4,
        "skipped_closed": 0,
        "retired": 0,
    }
    rows = list_obligations(db, status="open", as_of=AS_OF)
    assert [row["kind"] for row in rows] == [
        "inspection",
        "insurance",
        "maintenance",
        "certification",
    ]
    assert all(row["source_type"] == "derived" for row in rows)


def test_sync_updates_moved_due_and_retires_vanished(db: Database, actor: str) -> None:
    _seed(db)
    sync_derived_obligations(db, actor=actor)
    with db.transaction() as conn:
        conn.execute("UPDATE insurance_policies SET valid_to = '2027-06-01' WHERE id = 1")
        conn.execute("UPDATE maintenance_schedules SET status = 'inactive' WHERE id = 1")
    result = sync_derived_obligations(db, actor=actor)
    assert result["updated"] == 1
    assert result["retired"] == 1
    insurance = list_obligations(db, kind="insurance", as_of=AS_OF)
    assert insurance[0]["due_on"] == "2027-06-01"
    maintenance = list_obligations(db, kind="maintenance", as_of=AS_OF)
    assert maintenance[0]["status"] == "cancelled"
    assert maintenance[0]["cancel_reason"] == "source no longer current"


def test_sync_never_resurrects_completed(db: Database, actor: str) -> None:
    _seed(db)
    sync_derived_obligations(db, actor=actor)
    insurance = list_obligations(db, kind="insurance", as_of=AS_OF)[0]
    complete_obligation(db, actor=actor, obligation_id=insurance["id"], as_of=AS_OF)
    result = sync_derived_obligations(db, actor=actor)
    assert result["created"] == 0
    assert result["skipped_closed"] == 1
    assert list_obligations(db, kind="insurance", status="open", as_of=AS_OF) == []
