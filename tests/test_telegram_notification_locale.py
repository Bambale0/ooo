import pytest
from sqlalchemy import select

from app.infrastructure.config import get_settings
from app.telegram.i18n import locale_scope
from app.telegram.models import BotDialog, BotNotification
from app.telegram.service import notify


@pytest.mark.parametrize(("enabled", "recipient", "expected"), [
    (True, "101", "Added 10.00 ₽ to your balance. Payment abc."),
    (True, "102", "Русский текст"),
    (True, "103", "Русский текст"),
    (False, "101", "Русский текст"),
])
async def test_background_notice_uses_recipient_locale(db_session, monkeypatch, enabled, recipient, expected):
    monkeypatch.setattr(get_settings(), "telegram_english_enabled", enabled)
    monkeypatch.setattr(get_settings(), "admin_telegram_id", "102")
    db_session.add_all([BotDialog(telegram_id=tid, telegram_locale="en") for tid in ("101", "102")])
    await db_session.flush()
    with locale_scope("en"):
        for _ in range(2):
            await notify(
                db_session, recipient, "Русский текст", "payment:abc",
                translation=("notice.payment_credited", 10, "abc"),
            )
    rows = (await db_session.scalars(select(BotNotification))).all()
    assert [(row.telegram_id, row.text) for row in rows] == [(recipient, expected)]
