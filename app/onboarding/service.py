"""Server-side state for an already authenticated Partner. No signup or side effects."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import literal, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.models import Partner
from app.infrastructure.config import get_settings
from app.onboarding.models import OnboardingProgress
from app.reporting.growth import partner_growth_milestone_flags

DEFINITION_VERSION = 1
OnboardingStatus = Literal["not_started", "active", "skipped"]


class OnboardingIntent(StrEnum):
    EXISTING_PROJECT = "existing_project"
    MIGRATION = "migration"
    NEW_SERVICE = "new_service"
    PARTNERSHIP = "partnership"
    DEVELOPMENT = "development"


class OnboardingCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action: Literal["select_intent", "skip", "resume"]
    expected_revision: int = Field(strict=True, ge=0)
    intent: OnboardingIntent | None = None

    @model_validator(mode="after")
    def require_intent_only_for_selection(self) -> Self:
        if (self.action == "select_intent") != (self.intent is not None):
            raise ValueError("intent is required only for select_intent")
        return self


class OnboardingMilestones(BaseModel):
    model_config = ConfigDict(frozen=True)
    first_api_key_created: bool
    first_topup_credited: bool
    first_api_success: bool
    first_paid_api_success: bool


class OnboardingSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)
    definition_version: Literal[1] = DEFINITION_VERSION
    revision: int
    status: OnboardingStatus
    intent: OnboardingIntent | None
    milestones: OnboardingMilestones


class OnboardingVersionConflict(Exception):
    """Client must reread state; never overwrite a newer different choice."""


def _eligible_accounts(actor_partner_id: str | None):
    cfg = get_settings()
    cutoff = cfg.onboarding_cohort_from
    if not cfg.onboarding_enabled or cutoff is None or cutoff.utcoffset() is None or not actor_partner_id:
        return None
    return select(Partner.id).where(
        Partner.id == actor_partner_id,
        Partner.status == "active",
        Partner.is_admin.is_(False),
        Partner.created_at >= cutoff,
    )


async def can_access_onboarding(db: AsyncSession, actor_partner_id: str | None) -> bool:
    eligible = _eligible_accounts(actor_partner_id)
    return eligible is not None and await db.scalar(eligible) is not None


async def _progress(db: AsyncSession, eligible) -> tuple[int, str, str | None] | None:
    authorized = eligible.subquery()
    # Read eligibility even when no progress exists. Never query another tenant.
    row = (await db.execute(
        select(OnboardingProgress.revision, OnboardingProgress.status, OnboardingProgress.intent)
        .select_from(authorized)
        .outerjoin(OnboardingProgress, OnboardingProgress.partner_id == authorized.c.id)
    )).one_or_none()
    if row is None:
        return None
    return (row.revision or 0, row.status or "not_started", row.intent)


async def _snapshot(db: AsyncSession, actor_partner_id: str, progress) -> OnboardingSnapshot:
    revision, status, intent = progress
    return OnboardingSnapshot(
        revision=revision, status=status, intent=intent,
        milestones=OnboardingMilestones.model_validate(
            await partner_growth_milestone_flags(db, actor_partner_id, datetime.now(UTC))
        ),
    )


async def read_onboarding(db: AsyncSession, *, actor_partner_id: str | None) -> OnboardingSnapshot | None:
    """Only call with canonical Partner.id from an authenticated transport, never request JSON."""
    eligible = _eligible_accounts(actor_partner_id)
    if eligible is None or actor_partner_id is None:
        return None
    progress = await _progress(db, eligible)
    return await _snapshot(db, actor_partner_id, progress) if progress is not None else None


def _desired(progress, command: OnboardingCommand) -> tuple[str, str | None]:
    _, status, intent = progress
    if command.action == "select_intent":
        assert command.intent is not None
        return "active", command.intent.value
    if command.action == "skip":
        return "skipped", intent
    if status == "skipped":
        return ("active" if intent is not None else "not_started"), intent
    return status, intent


async def transition_onboarding(
    db: AsyncSession, *, actor_partner_id: str | None, command: OnboardingCommand,
) -> OnboardingSnapshot | None:
    """A transaction-scoped compare-and-set. Caller commits or rolls back."""
    eligible = _eligible_accounts(actor_partner_id)
    if eligible is None or actor_partner_id is None:
        return None
    before = await _progress(db, eligible)
    if before is None:
        return None
    revision, previous_status, previous_intent = before
    status, intent = _desired(before, command)
    if command.expected_revision > revision:
        raise OnboardingVersionConflict
    if (previous_status, previous_intent) == (status, intent):
        return await _snapshot(db, actor_partner_id, before)
    if command.expected_revision != revision:
        raise OnboardingVersionConflict
    values = {"status": status, "intent": intent, "revision": revision + 1}
    authorization = eligible.exists()
    if revision == 0:
        dialect = db.get_bind().dialect.name
        insert = {"postgresql": postgresql_insert, "sqlite": sqlite_insert}[dialect]
        # Use SELECT behind authorization on the write itself; bind values are
        # closed vocabularies and the only key comes from the authenticated actor.
        actor = eligible.subquery()
        statement = insert(OnboardingProgress).from_select(
            ["partner_id", "definition_version", "revision", "status", "intent"],
            select(actor.c.id, literal(DEFINITION_VERSION), literal(1), literal(status), literal(intent))
            .where(actor.c.id == actor_partner_id),
        ).on_conflict_do_nothing(index_elements=["partner_id"])
    else:
        statement = update(OnboardingProgress).where(
            OnboardingProgress.partner_id == actor_partner_id,
            OnboardingProgress.definition_version == DEFINITION_VERSION,
            OnboardingProgress.revision == revision,
            authorization,
        ).values(**values)
    changed = (await db.execute(statement.returning(OnboardingProgress.revision))).scalar_one_or_none()
    if changed is not None:
        return await _snapshot(db, actor_partner_id, (changed, status, intent))
    current = await _progress(db, eligible)
    if current is None:
        return None
    if current[1:] != _desired(current, command):
        raise OnboardingVersionConflict
    return await _snapshot(db, actor_partner_id, current)
