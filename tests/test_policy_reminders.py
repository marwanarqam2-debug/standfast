"""Policy expiry reminders: stages, idempotency, lapsed cover."""

from __future__ import annotations

from datetime import date

from standfast.insurance import create_policy, renew_policy
from standfast.notification_generators import run_policy_reminders
from standfast.notification_templates import install_default_templates
from standfast.settings import set_setting
from standfast.store import Database


def _policy(db: Database, actor: str) -> dict:
    return create_policy(
        db,
        actor=actor,
        kind="plant",
        insurer="Acme Mutual",
        policy_number="PN-1",
        cover_limit_cents=100_000,
        valid_from=date(2026, 1, 1),
        valid_to=date(2026, 12, 31),
    )


def test_policy_reminders_stages_and_idempotency(db: Database, actor: str) -> None:
    policy = _policy(db, actor)
    install_default_templates(db, actor=actor)
    # No company email yet: counted, not queued.
    skipped = run_policy_reminders(db, actor=actor, as_of=date(2026, 12, 6))
    assert skipped["queued"] == 0
    assert skipped["skipped_no_recipient"] == 1
    set_setting(db, actor=actor, key="company.email", value="ops@example.com")
    early = run_policy_reminders(db, actor=actor, as_of=date(2026, 6, 1))
    assert early["queued"] == 0
    result = run_policy_reminders(db, actor=actor, as_of=date(2026, 12, 6))
    assert result["queued"] == 2  # 90- and 30-day stages at 25 days out
    again = run_policy_reminders(db, actor=actor, as_of=date(2026, 12, 6))
    assert again["queued"] == 0 and again["already_queued"] == 2
    final = run_policy_reminders(db, actor=actor, as_of=date(2026, 12, 28))
    assert final["queued"] == 1
    lapsed = run_policy_reminders(db, actor=actor, as_of=date(2027, 1, 15))
    assert lapsed["queued"] == 1
    assert run_policy_reminders(db, actor=actor, as_of=date(2027, 1, 16))["queued"] == 0
    renew_policy(
        db,
        actor=actor,
        policy_id=policy["id"],
        valid_from=date(2027, 1, 1),
        valid_to=date(2027, 12, 31),
    )
    assert run_policy_reminders(db, actor=actor, as_of=date(2027, 2, 1))["queued"] == 0
