"""One PostgreSQL-backed setting, read by each web referral entry point."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.referrals.models import WebReferralSwitch


async def web_referrals_enabled(db: AsyncSession) -> bool:
    return bool(await db.scalar(select(WebReferralSwitch.enabled).where(WebReferralSwitch.id == 1)))


async def set_web_referrals(db: AsyncSession, *, enabled: bool, actor_id: str | None) -> None:
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    values = {"enabled": enabled, "updated_by": actor_id, "updated_at": datetime.now(UTC)}
    await db.execute(insert(WebReferralSwitch).values(id=1, **values).on_conflict_do_update(
        index_elements=[WebReferralSwitch.id], set_=values,
        where=WebReferralSwitch.enabled != enabled,
    ))
