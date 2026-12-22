"""Shared onboarding: real persisted state and existing business evidence."""
import asyncio
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.accounts.models import ApiKey, Partner, PartnerApplication
from app.infrastructure.config import get_settings
from app.onboarding.models import OnboardingProgress
from app.onboarding.service import (
    OnboardingCommand,
    OnboardingIntent,
    OnboardingVersionConflict,
    read_onboarding,
    transition_onboarding,
)

START = datetime(2025, 12, 1, tzinfo=UTC)


@pytest.fixture
def rollout(monkeypatch):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "onboarding_enabled", True)
    monkeypatch.setattr(cfg, "onboarding_cohort_from", START)
    return cfg


async def partner(db, *, created_at=START, status="active", admin=False):
    account = Partner(company_name="Synthetic", project_name="Test", created_at=created_at,
                      status=status, is_admin=admin)
    db.add(account)
    await db.flush()
    return account


async def change(db, actor, action, version, intent=None):
    command = OnboardingCommand(action=action, expected_revision=version, intent=intent)
    return await transition_onboarding(db, actor_partner_id=actor, command=command)


@pytest.mark.parametrize("intent", list(OnboardingIntent))
async def test_exact_intent_round_trips_and_replays(db_session, rollout, intent):
    db = db_session
    a = await partner(db)
    baseline = await read_onboarding(db, actor_partner_id=a.id)
    assert (baseline.definition_version, baseline.revision, baseline.status, baseline.intent) == (
        1, 0, "not_started", None,
    )
    chosen = await change(db, a.id, "select_intent", 0, intent)
    assert (chosen.revision, chosen.status, chosen.intent) == (1, "active", intent)
    assert await change(db, a.id, "select_intent", 0, intent) == chosen
    skipped = await change(db, a.id, "skip", 1)
    assert (skipped.revision, skipped.status, skipped.intent) == (2, "skipped", intent)
    resumed = await change(db, a.id, "resume", 2)
    assert (resumed.revision, resumed.status, resumed.intent) == (3, "active", intent)
    assert await change(db, a.id, "resume", 2) == resumed
    with pytest.raises(OnboardingVersionConflict):
        await change(db, a.id, "skip", 1)
    await db.commit()
    assert await read_onboarding(db, actor_partner_id=a.id) == resumed
    assert await db.scalar(select(func.count()).select_from(Partner)) == 1
    assert await db.scalar(select(func.count()).select_from(PartnerApplication)) == 0
    assert await db.scalar(select(func.count()).select_from(ApiKey)) == 0


async def test_only_eligible_authenticated_owner_has_state(db_session, rollout):
    db = db_session
    a = await partner(db)
    b = await partner(db)
    old = await partner(db, created_at=START - timedelta(seconds=1))
    inactive = await partner(db, status="suspended")
    admin = await partner(db, admin=True)
    for denied in (None, str(uuid4()), old.id, inactive.id, admin.id):
        assert await read_onboarding(db, actor_partner_id=denied) is None
        assert await change(db, denied, "skip", 0) is None
    with pytest.raises(ValueError):
        OnboardingCommand(action="skip", expected_revision=0, partner_id=b.id)
    assert (await change(db, a.id, "skip", 0)).status == "skipped"
    assert (await read_onboarding(db, actor_partner_id=b.id)).revision == 0
    assert await db.scalar(select(func.count()).select_from(OnboardingProgress)) == 1
    rollout.onboarding_enabled = False
    assert await read_onboarding(db, actor_partner_id=a.id) is None
    rollout.onboarding_enabled = True
    rollout.onboarding_cohort_from = None
    assert await change(db, a.id, "resume", 1) is None
    rollout.onboarding_cohort_from = START
    assert (await change(db, a.id, "resume", 1)).status == "not_started"


async def test_milestones_use_existing_growth_proofs(db_session, rollout):
    from tests.test_growth_funnel import gen, invoice, key, ledger

    db = db_session
    a = await partner(db)
    other = await partner(db)
    await gen(db, a, "playground:excluded-onboarding", finalized=START)
    await invoice(db, a, "unverified-onboarding", proof=False)
    await key(db, other, "not-my-key")
    await db.commit()
    snap = await read_onboarding(db, actor_partner_id=a.id)
    assert set(snap.milestones.model_dump().values()) == {False}
    await key(db, a, "my-key")
    await invoice(db, a, "credited-onboarding")
    await gen(db, a, "unpaid-onboarding", finalized=START)
    snap = await read_onboarding(db, actor_partner_id=a.id)
    assert snap.milestones.model_dump() == {
        "first_api_key_created": True,
        "first_topup_credited": True,
        "first_api_success": True,
        "first_paid_api_success": False,
    }
    paid = await gen(db, a, "paid-onboarding", finalized=START, charge=Decimal("3.45"))
    assert not (await read_onboarding(db, actor_partner_id=a.id)).milestones.first_paid_api_success
    await ledger(db, a, "generation_usage_charge", f"generation-usage:{paid.id}", "-3.45", generation_id=paid.id)
    assert (await read_onboarding(db, actor_partner_id=a.id)).milestones.first_paid_api_success
    assert (await read_onboarding(db, actor_partner_id=other.id)).milestones.first_api_key_created


@pytest.mark.integration
async def test_postgres_concurrent_first_choice_does_not_duplicate_state_or_account(rollout):
    url = os.getenv("TEST_POSTGRES_DATABASE_URL")
    if not url:
        pytest.skip("local migrated PostgreSQL not configured")
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    account_id = None
    try:
        async with sessions.begin() as db:
            account_id = (await partner(db)).id

        async def submit(intent):
            try:
                async with sessions.begin() as db:
                    return await change(db, account_id, "select_intent", 0, intent)
            except OnboardingVersionConflict:
                return None

        first = await asyncio.gather(submit(OnboardingIntent.MIGRATION), submit(OnboardingIntent.NEW_SERVICE))
        winners = [item for item in first if item is not None]
        assert len(winners) == 1
        async with sessions.begin() as db:
            snap = await read_onboarding(db, actor_partner_id=account_id)
            assert snap == winners[0] and snap.revision == 1
            assert await db.scalar(select(func.count()).select_from(OnboardingProgress)
                                   .where(OnboardingProgress.partner_id == account_id)) == 1
            assert await db.scalar(select(func.count()).select_from(ApiKey).where(ApiKey.partner_id == account_id)) == 0
    finally:
        if account_id is not None:
            async with sessions.begin() as db:
                await db.execute(delete(Partner).where(Partner.id == account_id))
        await engine.dispose()
