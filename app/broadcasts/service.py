"""Campaign state transitions; caller owns the transaction."""

import hashlib
import json
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import select

from app.accounts.models import Partner
from app.broadcasts.models import Attachment, Broadcast, Recipient


def validate_link(url: str) -> str:
    if len(url) > 2048 or any(c.isspace() or ord(c) < 32 or c == "\\" for c in url):
        raise ValueError("invalid_link")
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("invalid_link")
        if parts.port is not None and not 1 <= parts.port <= 65535:
            raise ValueError("invalid_link")
    except ValueError as exc:
        raise ValueError("invalid_link") from exc
    return url


async def draft_for(db, campaign_id: str, actor_id: str, *, lock: bool = False) -> Broadcast:
    campaign = await db.get(Broadcast, campaign_id, with_for_update=lock)
    if campaign is None or campaign.created_by != actor_id:
        raise HTTPException(404, "broadcast_not_found")
    return campaign


async def publish(
    db, campaign_id: str, actor_id: str, partner_ids: list[str] | None = None,
    *, scheduled_at: datetime | None = None, show_on_dashboard: bool = False,
) -> Broadcast:
    campaign = await draft_for(db, campaign_id, actor_id, lock=True)
    if campaign.published_at is not None:
        return campaign
    stmt = select(Partner).where(Partner.status == "active")
    if partner_ids is not None:
        stmt = stmt.where(Partner.id.in_(partner_ids))
    partners = (await db.execute(stmt)).scalars().all()
    if not partners:
        raise HTTPException(422, "broadcast_no_recipients")
    if partner_ids is not None and len(partners) != len(set(partner_ids)):
        raise HTTPException(422, "broadcast_invalid_recipients")
    for partner in partners:
        telegram_id = partner.telegram_id
        valid_chat = bool(telegram_id and telegram_id.isascii() and telegram_id.isdecimal())
        db.add(Recipient(
            broadcast_id=campaign.id, partner_id=partner.id,
            telegram_id=telegram_id if valid_chat else None,
            telegram_status="pending" if valid_chat else "skipped",
        ))
    campaign.show_on_dashboard = show_on_dashboard and campaign.test_of is None
    campaign.published_at = scheduled_at or datetime.now(UTC)
    await db.flush()
    return campaign


async def test_publication(db, campaign_id: str, actor_id: str) -> Broadcast:
    """Freeze a copy of the current draft and send only to its operator, once per revision."""
    campaign = await draft_for(db, campaign_id, actor_id, lock=True)
    if campaign.published_at:
        raise HTTPException(409, "broadcast_already_published")
    files = (await db.execute(
        select(Attachment).where(Attachment.broadcast_id == campaign.id).order_by(Attachment.position, Attachment.id)
    )).scalars().all()
    fingerprint = hashlib.sha256(json.dumps([
        campaign.title, campaign.body, campaign.button_label, campaign.button_url,
        [item.id for item in files],
    ], ensure_ascii=False).encode()).hexdigest()
    existing = (await db.execute(select(Broadcast).where(
        Broadcast.test_of == campaign.id, Broadcast.test_fingerprint == fingerprint
    ))).scalar_one_or_none()
    if existing is not None:
        return existing
    test = Broadcast(
        created_by=actor_id, title=campaign.title, body=campaign.body,
        button_label=campaign.button_label, button_url=campaign.button_url,
        test_of=campaign.id, test_fingerprint=fingerprint,
    )
    db.add(test)
    await db.flush()
    for item in files:
        db.add(Attachment(
            broadcast_id=test.id, file_name=item.file_name, content_type=item.content_type,
            size_bytes=item.size_bytes, position=item.position, object_id=item.object_id or item.id,
        ))
    return await publish(db, test.id, actor_id, [actor_id])
