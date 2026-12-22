import pytest

from app.infrastructure.config import get_settings
from tests.test_telegram_cabinet import cabinet as cabinet
from tests.test_telegram_cabinet import partner


@pytest.fixture(autouse=True)
def english_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_english_enabled", True)


def labels(message):
    return {button.callback_data: button.text for row in message.reply_markup.inline_keyboard for button in row}


async def test_english_home_balance_and_russian_fallback(cabinet, db_session):
    feed, _ = cabinet
    await partner(db_session)
    en = (await feed(text="/start", language_code="en-US"))[-1]
    assert "Welcome to Neuronych" in en.text
    assert "Balance: 1000.00 ₽" in en.text
    assert labels(en)["balance"] == "Balance"
    assert labels(en)["docs"] == "Documentation"
    balance = (await feed(callback="balance", language_code="en"))[-1]
    assert "Available balance: 1000.00 ₽" in balance.text
    assert labels(balance)["topup"] == "Top up"
    assert labels(balance)["main_menu"] == "← Back"
    ru = (await feed(text="/start"))[-1]
    assert "Баланс" in ru.text
    assert labels(ru)["balance"] == "Баланс"


async def test_english_registration_consent_and_same_callbacks(cabinet, monkeypatch):
    feed, _ = cabinet
    settings = get_settings()
    monkeypatch.setattr(settings, "terms_url", "https://example.test/terms")
    monkeypatch.setattr(settings, "privacy_policy_url", "https://example.test/privacy")
    welcome = (await feed(text="/start", language_code="en"))[-1]
    assert "Welcome to Neuronych" in welcome.text
    assert labels(welcome)["accept_legal"] == "I accept both documents"
    remaining = (await feed(callback="accept_legal", language_code="en"))[-1]
    assert "Step 1 of 2" in remaining.text
    assert labels(remaining)["registration_skip"] == "Skip questionnaire"


async def test_admin_stays_russian_even_with_english_telegram(cabinet, db_session):
    feed, _ = cabinet
    await partner(db_session, user="999")
    msg = (await feed(text="/start", user=999, language_code="en"))[-1]
    assert labels(msg)["admin_menu"] == "Администратор"
    assert labels(msg)["balance"] == "Баланс"


def test_catalogs_use_same_keys_and_placeholders():
    from string import Formatter

    from app.telegram.locales import en, ru

    assert en.STRINGS.keys() == ru.STRINGS.keys()
    def fields(value):
        return {field for _, field, _, _ in Formatter().parse(value) if field is not None}

    for key in ru.STRINGS:
        assert fields(ru.STRINGS[key]) == fields(en.STRINGS[key]), key


async def test_english_customer_key_creation_and_support_preserve_user_input(cabinet, db_session):
    feed, _ = cabinet
    await partner(db_session)
    await feed(callback="key_create", language_code="en")
    confirmation = (await feed(text="Команда клиента", language_code="en"))[-1]
    assert "Create API key" in confirmation.text
    assert "Команда клиента" in confirmation.text
    apply = next(key for key, label in labels(confirmation).items() if label == "Confirm")
    result = (await feed(callback=apply, language_code="en"))[-1]
    assert "API key created." in result.text
    support = (await feed(callback="support", language_code="en"))[-1]
    assert "No support tickets yet." in support.text
    assert "Do not send API keys" in support.text


async def test_english_development_choices_keep_canonical_answers(cabinet, db_session):
    from app.telegram.models import BotDialog

    feed, _ = cabinet
    start = (await feed(callback="dev:start", language_code="en"))[-1]
    assert "What kind of bot do you need?" in start.text
    assert labels(start)["dev:choose:automation"] == "⚙️ Automation"
    next_step = (await feed(callback="dev:choose:automation", language_code="en"))[-1]
    assert "Where should the bot run?" in next_step.text
    dialog = await db_session.get(BotDialog, "123")
    assert dialog.data["answers"]["kind"] == "Автоматизация"


async def test_default_off_keeps_english_client_on_existing_russian_flow(cabinet, db_session, monkeypatch):
    feed, _ = cabinet
    await partner(db_session)
    monkeypatch.setattr(get_settings(), "telegram_english_enabled", False)
    result = (await feed(text="/start", language_code="en"))[-1]
    assert labels(result)["balance"] == "Баланс"


async def test_development_invoice_screen_translates_payment_copy(cabinet, db_session):
    from decimal import Decimal

    from app.telegram.models import DevelopmentInvoice, DevelopmentRequest

    feed, _ = cabinet
    request = DevelopmentRequest(
        telegram_id="123", answers={"goal": "Мой собственный текст"}, quoted_price_rub=Decimal("1000"),
    )
    db_session.add(request)
    await db_session.flush()
    request_id = request.id
    url = "https://checkout.example.test/invoice"
    db_session.add(DevelopmentInvoice(
        development_request_id=request_id, installment="advance", idempotency_key="test-advance",
        requested_rub=Decimal("300"), total_price_snapshot_rub=Decimal("1000"),
        buyer_email="buyer@example.test", invoice_url=url, status="pending",
    ))
    await db_session.commit()

    en = (await feed(callback=f"dev:view:{request_id}", language_code="en"))[-1]
    assert "30% deposit: 300.00 ₽" in en.text
    assert "Мой собственный текст" in en.text
    en_urls = {b.url: b.text for row in en.reply_markup.inline_keyboard for b in row if b.url}
    assert en_urls[url] == "Pay · 30% deposit"

    ru = (await feed(callback=f"dev:view:{request_id}", language_code="ru"))[-1]
    assert "Аванс 30%: 300.00 ₽" in ru.text
    ru_urls = {b.url: b.text for row in ru.reply_markup.inline_keyboard for b in row if b.url}
    assert ru_urls[url] == "Оплатить · Аванс 30%"


async def test_english_missing_support_ticket_has_actionable_message(cabinet, db_session):
    from uuid import uuid4

    feed, _ = cabinet
    await partner(db_session)
    result = (await feed(callback=f"ticket:{uuid4()}:0", language_code="en"))[-1]
    assert "Open Support to see your current tickets." in result.text


@pytest.mark.parametrize(
    ("locale", "suffix", "label"),
    [
        ("ru", "", "Помощник миграции"),
        ("en-US", "?lang=en", "Migration guide"),
    ],
)
async def test_docs_menu_links_to_localized_public_migration_guide(cabinet, db_session, monkeypatch,
                                                                  locale, suffix, label):
    monkeypatch.setattr(get_settings(), "public_docs_url", "https://docs.example.test/docs")
    feed, _ = cabinet
    await partner(db_session)
    message = (await feed(callback="docs", language_code=locale))[-1]
    buttons = [button for row in message.reply_markup.inline_keyboard for button in row]
    urls = {button.text: str(button.url) for button in buttons if button.url}
    root = f"https://docs.example.test/docs{suffix}"
    assert root in urls.values()
    assert urls[label] == f"{root}#migration"
    assert {"docs_models:0", "main_menu"} <= {button.callback_data for button in buttons}
