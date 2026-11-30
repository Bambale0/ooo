"""One Telegram message per durable claim; uncertain outcomes are never replayed."""

import logging
from datetime import UTC, datetime, timedelta

from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNotFound,
    TelegramRetryAfter,
    TelegramUnauthorizedError,
)
from aiogram.types import FSInputFile
from sqlalchemy import or_, select, update

from app.accounts.models import Partner
from app.broadcasts.models import Attachment, Broadcast, Recipient
from app.broadcasts.storage import materialize
from app.infrastructure.database import SessionLocal
from app.telegram.ui import keyboard

logger = logging.getLogger(__name__)
_CLAIM_TIMEOUT = timedelta(minutes=10)
_MAX_ATTEMPTS = 5


async def claim_next(db, now: datetime):
    await db.execute(
        update(Recipient)
        .where(Recipient.telegram_status == "sending", Recipient.next_attempt_at <= now)
        .values(telegram_status="unknown", next_attempt_at=None)
    )
    row = (
        await db.execute(
            select(Recipient)
            .join(Broadcast, Broadcast.id == Recipient.broadcast_id)
            .where(
                Recipient.telegram_status == "pending",
                Broadcast.published_at <= now,
                or_(Recipient.next_attempt_at.is_(None), Recipient.next_attempt_at <= now),
            )
            .order_by(Recipient.created_at, Recipient.id)
            .limit(1)
            .with_for_update(of=Recipient, skip_locked=True)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    partner = await db.get(Partner, row.partner_id)
    if partner is None or partner.status != "active" or partner.telegram_id != row.telegram_id:
        row.telegram_status = "skipped"
        return None
    row.telegram_status = "sending"
    row.attempts += 1
    row.next_attempt_at = now + _CLAIM_TIMEOUT
    return row


async def deliver_one(bot, *, session_factory=SessionLocal) -> bool:
    async with session_factory() as db:
        row = await claim_next(db, datetime.now(UTC))
        if row is None:
            await db.commit()
            return False
        campaign = await db.get(Broadcast, row.broadcast_id)
        files = (
            await db.execute(
                select(Attachment)
                .where(Attachment.broadcast_id == row.broadcast_id)
                .order_by(Attachment.position, Attachment.id)
            )
        ).scalars().all()
        await db.commit()  # Never perform external I/O before a durable claim.
        recipient_id, part, attempt = row.id, row.next_part, row.attempts

    status = "unknown"
    delay = None
    completed_part = False
    try:
        if part == 0:
            markup = keyboard((campaign.button_label, campaign.button_url), back=None) if campaign.button_url else None
            await bot.send_message(
                int(row.telegram_id), campaign.title + "\n\n" + campaign.body,
                parse_mode=None, reply_markup=markup,
            )
        else:
            attachment = files[part - 1]
            async with materialize(attachment.object_id or attachment.id) as path:
                upload = FSInputFile(path, filename=attachment.file_name)
                if attachment.content_type == "video/mp4":
                    await bot.send_video(int(row.telegram_id), upload, supports_streaming=True)
                elif attachment.content_type in {"image/jpeg", "image/png"} and attachment.size_bytes <= 10_000_000:
                    await bot.send_photo(int(row.telegram_id), upload)
                else:
                    await bot.send_document(int(row.telegram_id), upload)
        status = "sent" if part >= len(files) else "pending"
        delay = datetime.now(UTC) + timedelta(seconds=1) if status == "pending" else None
        completed_part = True
    except TelegramRetryAfter as exc:
        # Telegram explicitly rejected this request; a retry cannot duplicate it.
        status = "pending" if attempt < _MAX_ATTEMPTS else "failed"
        delay = datetime.now(UTC) + timedelta(seconds=max(1, exc.retry_after)) if status == "pending" else None
    except (TelegramBadRequest, TelegramForbiddenError, TelegramNotFound, TelegramUnauthorizedError):
        status = "failed"
    except Exception as exc:
        # No Telegram idempotency key exists. A timeout may mean the message was accepted.
        logger.warning(
            "broadcast_delivery_uncertain", extra={"recipient_id": recipient_id, "error_type": type(exc).__name__},
        )

    async with session_factory() as db:
        current = await db.get(Recipient, recipient_id, with_for_update=True)
        if current and current.telegram_status == "sending" and current.attempts == attempt:
            current.telegram_status = status
            current.next_attempt_at = delay
            if completed_part:
                current.next_part += 1
                current.attempts = 0
        await db.commit()
    return True
