import logging

from aiogram.types import User

from app.telegram.models import BotDialog
from tests.test_telegram_cabinet import cabinet as cabinet_fixture

cabinet = cabinet_fixture


async def test_start_audit_distinguishes_new_from_existing_dialog(cabinet, db_session, caplog):
    feed, bot = cabinet
    bot._me = User(id=bot.id, is_bot=True, first_name="Test", username="apineurobrobot")
    db_session.add(BotDialog(telegram_id="333", state="menu", data={}))
    await db_session.commit()
    with caplog.at_level(logging.INFO, logger="app.telegram.app"):
        await feed(user=123, text="/start@apineurobrobot ref_PRIVATE_PAYLOAD")
        first = (await db_session.get(BotDialog, "123")).first_start_at
        await feed(user=123, text="/start")
        await feed(user=333, text="/start")
    newcomer = await db_session.get(BotDialog, "123")
    existing = await db_session.get(BotDialog, "333")
    assert newcomer.first_seen_at is not None
    assert newcomer.first_start_at == first and first is not None
    assert existing.first_seen_at is None and existing.first_start_at is not None
    events = [r for r in caplog.records if r.getMessage() == "cabinet_interaction"]
    assert [(r.interaction_action, r.interaction_outcome, r.first_start) for r in events] == [
        ("start", "handled", True), ("start", "handled", False), ("start", "handled", False)
    ]
    assert len({r.telegram_update_id for r in events}) == 3
    assert all("PRIVATE_PAYLOAD" not in repr(r.__dict__) for r in events)


async def test_audit_never_records_arbitrary_callback_or_message_content(cabinet, caplog):
    feed, _ = cabinet
    with caplog.at_level(logging.INFO, logger="app.telegram.app"):
        await feed(text="synthetic-private-buyer@example.invalid")
        await feed(text="/synth_private_token")
        await feed(callback="synthetic_private_callback")
        await feed(callback="confirm:synthetic_private_arg")
        await feed(callback="main_menu")
    events = [r for r in caplog.records if r.getMessage() == "cabinet_interaction"]
    assert [(r.interaction_kind, r.interaction_action) for r in events] == [
        ("input", "text"), ("command", "other"), ("button", "other"),
        ("button", "confirm"), ("button", "main_menu"),
    ]
    assert all("synthetic" not in repr(r.__dict__) and "synth_private" not in repr(r.__dict__) for r in events)
    assert events[3].interaction_outcome == "rejected"


async def test_start_rolled_back_if_handler_fails(cabinet, db_session, monkeypatch, caplog):
    feed, _ = cabinet

    async def secret_failure(*args, **kwargs):
        raise RuntimeError("secret-failure-message")

    monkeypatch.setattr("app.telegram.app.handle_message", secret_failure)
    with caplog.at_level(logging.INFO, logger="app.telegram.app"):
        await feed(text="/start")
    assert await db_session.get(BotDialog, "123") is None
    event = next(r for r in caplog.records if r.getMessage() == "cabinet_interaction")
    assert event.interaction_action == "start" and event.interaction_outcome == "error"
    assert event.first_start is False
    assert "secret-failure-message" not in caplog.text
