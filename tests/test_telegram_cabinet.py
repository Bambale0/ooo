from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from aiogram import Bot
from pydantic import SecretStr
from sqlalchemy import func, select

from app.accounts.models import ApiKey, ConsentAcceptance, Partner, PartnerApplication
from app.infrastructure.config import get_settings
from app.payments.models import PaymentInvoice
from app.support.models import SupportAttachment, SupportMessage, SupportTicket
from app.telegram.app import create_dispatcher
from app.telegram.models import BotAction, BotDialog, BotNotification
from app.telegram.service import new_action


@pytest.fixture
async def cabinet(db_session, monkeypatch):
    @asynccontextmanager
    async def session():
        yield db_session

    monkeypatch.setattr("app.telegram.app.SessionLocal", session)
    monkeypatch.setattr(get_settings(), "admin_telegram_id", "999")
    monkeypatch.setattr(
        get_settings(),
        "argolink_registration_key_pool_json",
        SecretStr('["sk-registration-fixture-key-000000000001"]'),
    )

    async def valid_registration_key(self, api_key):
        return True

    monkeypatch.setattr("app.providers.argolink.ArgoLinkAdapter.validate_key", valid_registration_key)
    bot = Bot(token="123456:TEST_TOKEN")
    bot.session = AsyncMock()
    counter = 0

    async def feed(
        *, user=123, username=None, text=None, callback=None,
        document=None, reply_markup=None, language_code=None,
    ):
        nonlocal counter
        counter += 1
        sender = {"id": user, "is_bot": False, "first_name": "Test"}
        if language_code is not None:
            sender["language_code"] = language_code
        if username is not None:
            sender["username"] = username
        message = {
            "message_id": counter,
            "date": int(datetime.now(UTC).timestamp()),
            "chat": {"id": user, "type": "private"},
            "from": sender,
        }
        update = {"update_id": counter}
        if callback:
            if reply_markup is not None:
                message["reply_markup"] = reply_markup.model_dump(exclude_none=True)
            update["callback_query"] = {
                "id": str(counter),
                "from": sender,
                "chat_instance": "test",
                "data": callback,
                "message": message,
            }
        else:
            if text is not None:
                message["text"] = text
            if document:
                message["document"] = document
            update["message"] = message
        bot.session.reset_mock()
        # New dispatcher simulates a process restart: conversation is exclusively in SQL.
        await create_dispatcher().feed_raw_update(bot, update)
        for row in list(db_session.identity_map.values()):
            await db_session.refresh(row)
        return [call.args[1] for call in bot.session.call_args_list]

    yield feed, bot
    await bot.session.close()


async def partner(db, user="123"):
    row = Partner(telegram_id=user, company_name="Test", project_name="Test", balance_rub=Decimal("1000"))
    db.add(row)
    await db.commit()
    return row


async def test_balance_screen_distinguishes_cash_and_credit(cabinet, db_session):
    feed, _ = cabinet
    owner = await partner(db_session)
    owner.balance_rub = Decimal("-100")
    owner.credit_limit_rub = Decimal("5000")
    await db_session.commit()
    messages = await feed(callback="balance")
    text = messages[-1].text
    assert "Баланс: -100.00 ₽" in text
    assert "Кредитный лимит: 5000.00 ₽" in text
    assert "Порог для новых запросов: −5000.00 ₽" in text
    assert "Доступный баланс: 4900.00 ₽" in text


async def test_document_change_notice_dedup_and_explicit_acceptance(cabinet, db_session, monkeypatch):
    from app.telegram.legal import document_notices, needs_acceptance

    feed, _ = cabinet
    owner = await partner(db_session)
    monkeypatch.setattr(get_settings(), "terms_url", "https://example.org/terms")
    monkeypatch.setattr(get_settings(), "privacy_policy_url", "https://example.org/privacy")
    await document_notices(db_session)
    await document_notices(db_session)
    await db_session.commit()
    assert (await db_session.execute(select(func.count()).select_from(BotNotification))).scalar() == 1
    await feed(callback="legal_accept_current")
    assert await needs_acceptance(db_session, owner)
    await feed(callback="legal_documents")
    await feed(callback="legal_accept_current")
    assert not await needs_acceptance(db_session, owner)
    await feed(callback="legal_documents")
    monkeypatch.setattr(get_settings(), "legal_document_version", "new-version")
    await feed(callback="legal_accept_current")
    assert await needs_acceptance(db_session, owner)  # stale screen cannot accept unseen documents
    await document_notices(db_session)
    await db_session.commit()
    assert (await db_session.execute(select(func.count()).select_from(BotNotification))).scalar() == 2


async def test_admin_financial_form_is_role_bound_confirmed_and_idempotent(cabinet, db_session):
    from app.billing.models import LedgerEntry

    feed, _ = cabinet
    owner = await partner(db_session)
    await feed(callback="admin_form:adjustment")
    assert (await db_session.execute(select(func.count()).select_from(BotAction))).scalar() == 0
    await feed(user=999, callback="admin_form:adjustment")
    for value in (owner.id, "25.30", "Подтверждённая ручная корректировка"):
        await feed(user=999, text=value)
    action = (await db_session.execute(select(BotAction))).scalar_one()
    assert owner.balance_rub == Decimal(1000)
    await feed(user=123, callback=f"confirm:{action.id}")
    assert owner.balance_rub == Decimal(1000)
    await feed(user=999, callback=f"confirm:{action.id}")
    await feed(user=999, callback=f"confirm:{action.id}")
    assert owner.balance_rub == Decimal("1025.30")
    assert (await db_session.execute(select(func.count()).select_from(LedgerEntry))).scalar() == 1


async def test_admin_provider_key_form_never_persists_or_echoes_plaintext(cabinet, db_session, monkeypatch):
    import json

    from app.providers.models import ProviderCredential

    feed, _ = cabinet
    owner = await partner(db_session)
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr("app.providers.argolink.ArgoLinkAdapter.validate_key", probe)
    await feed(user=999, callback="admin_form:credential")
    value = "synthetic-upstream-secret-for-cabinet-test"
    for text in ("partner", owner.id, "Основной", value):
        methods = await feed(user=999, text=text)
    action = (await db_session.execute(select(BotAction))).scalar_one()
    assert value not in json.dumps(action.payload)
    assert all(value not in str(getattr(method, "text", "")) for method in methods)
    assert value not in json.dumps((await db_session.get(BotDialog, "999")).data)
    await feed(user=999, callback=f"confirm:{action.id}")
    await feed(user=999, callback=f"confirm:{action.id}")
    credential = (await db_session.execute(select(ProviderCredential))).scalar_one()
    assert credential.partner_id == owner.id and credential.encrypted_api_key != value
    assert probe.await_count == 1


async def test_trial_bot_confirmation_is_durable_and_does_not_create_api_key(cabinet, db_session, monkeypatch):
    from test_native_inference import setup

    from app.catalog.models import Model
    from app.generations.models import Generation
    from app.telegram.models import TrialEntitlement

    feed, _ = cabinet
    owner, _, upstream = await setup(
        db_session,
        monkeypatch,
        lambda r: None,
        model="grok-imagine-video-1.5",
        category="video",
        rates=[("default", "720p", "second", Decimal(10), Decimal(".05"))],
    )
    owner.telegram_id, owner.balance_rub = "123", Decimal(0)
    await db_session.commit()
    model = (await db_session.execute(select(Model))).scalar_one()
    keys_before = (await db_session.execute(select(func.count()).select_from(ApiKey))).scalar()
    await feed(callback=f"trial_model:{model.id}")
    await feed(text="Спокойная анимация с плавным движением камеры")
    action = (await db_session.execute(select(BotAction))).scalar_one()
    await feed(callback=f"confirm:{action.id}")
    await feed(callback=f"confirm:{action.id}")
    generation = (await db_session.execute(select(Generation))).scalar_one()
    assert generation.partner_price_rub == 0 and generation.status == "queued"
    assert (await db_session.get(TrialEntitlement, "123")).used == 1
    assert (await db_session.execute(select(func.count()).select_from(ApiKey))).scalar() == keys_before
    await upstream.aclose()


async def test_registration_survives_restart_and_records_consents(cabinet, db_session, monkeypatch):
    feed, _ = cabinet
    monkeypatch.setattr(get_settings(), "terms_url", "https://example.org/terms")
    monkeypatch.setattr(get_settings(), "privacy_policy_url", "https://example.org/privacy")
    await feed(callback="register")
    await feed(callback="accept_legal")
    await feed(text="Компания")
    methods = await feed(text="Проект API")
    assert "активирован автоматически" in methods[-1].text
    assert "nrn_" in methods[-1].text
    row = (await db_session.execute(select(PartnerApplication))).scalar_one()
    assert row.telegram_id == "123" and row.status == "approved"
    assert (await db_session.execute(select(func.count()).select_from(Partner))).scalar() == 1
    assert (await db_session.execute(select(func.count()).select_from(ApiKey))).scalar() == 1
    assert (await db_session.execute(select(func.count()).select_from(ConsentAcceptance))).scalar() == 2
    assert (await db_session.execute(select(func.count()).select_from(BotNotification))).scalar() == 1
    assert (await db_session.get(BotDialog, "123")).state == "menu"


async def test_stale_consent_callback_cannot_register(cabinet, db_session):
    feed, _ = cabinet
    await feed(callback="accept_legal")
    await feed(text="Компания")
    await feed(text="Проект")
    assert (await db_session.execute(select(func.count()).select_from(PartnerApplication))).scalar() == 0


async def test_key_confirmation_cannot_be_stolen_or_replayed(cabinet, db_session):
    feed, _ = cabinet
    owner = await partner(db_session)
    await partner(db_session, "456")
    await feed(callback="key_create")
    await feed(text="Основной")
    action = (await db_session.execute(select(BotAction))).scalar_one()
    await feed(user=456, callback=f"confirm:{action.id}")
    assert (await db_session.execute(select(func.count()).select_from(ApiKey))).scalar() == 0
    first = await feed(callback=f"confirm:{action.id}")
    assert "Сохраните" in first[-1].text
    again = await feed(callback=f"confirm:{action.id}")
    assert "уже выполнено" in again[-1].text
    key = (await db_session.execute(select(ApiKey))).scalar_one()
    assert key.partner_id == owner.id
    assert "api_key" not in action.payload
    await feed(callback=f"key_revoke:{key.id}")
    revoke = (await db_session.execute(select(BotAction).where(BotAction.kind == "key_revoke"))).scalar_one()
    await feed(callback=f"confirm:{revoke.id}")
    assert key.is_active is False


async def test_search_is_tenant_scoped_and_cancel_clears_state(cabinet, db_session):
    feed, _ = cabinet
    owner = await partner(db_session)
    other = await partner(db_session, "456")
    payment = PaymentInvoice(
        partner_id=other.id, idempotency_key="search", requested_rub=Decimal(1000), status="active"
    )
    db_session.add(payment)
    await db_session.commit()
    await feed(callback="search_prompt")
    methods = await feed(text=payment.id)
    assert "такой операции нет" in methods[-1].text
    payment.partner_id = owner.id
    await db_session.commit()
    methods = await feed(text=payment.id)
    assert "1000.00" in methods[-1].text
    await feed(text="/cancel")
    assert (await db_session.get(BotDialog, "123")).state == "menu"


async def test_admin_confirmation_rechecks_role(cabinet, db_session, monkeypatch):
    feed, _ = cabinet
    owner = await partner(db_session)
    action = await new_action(
        db_session, "999", "admin_status", {"partner_id": owner.id, "enabled": False, "reason": "Проверка"}
    )
    await db_session.commit()
    monkeypatch.setattr(get_settings(), "admin_telegram_id", "888")
    await feed(user=999, callback=f"confirm:{action.id}")
    assert owner.status == "active"
    assert action.status == "pending"


async def test_support_attachments_limit_and_cross_tenant_access(cabinet, db_session, monkeypatch, tmp_path):
    feed, bot = cabinet
    await partner(db_session)
    await partner(db_session, "456")
    monkeypatch.setattr(get_settings(), "support_storage_dir", str(tmp_path))
    await feed(callback="support_new")
    await feed(text="Не проходит запрос")
    ticket = (await db_session.execute(select(SupportTicket))).scalar_one()
    await feed(text="Проверьте UUID")
    large = {"file_id": "test", "file_unique_id": "unique", "file_size": 20 * 1024 * 1024 + 1, "file_name": "large.dat"}
    result = await feed(document=large)
    assert "20 МБ" in result[-1].text

    async def download(file, destination):
        destination.write(b"attachment")

    monkeypatch.setattr(Bot, "download", AsyncMock(side_effect=download))
    await feed(document={**large, "file_size": 10, "file_name": "../../secret.txt"})
    attachment = (await db_session.execute(select(SupportAttachment))).scalar_one()
    assert str(tmp_path) in attachment.storage_path and "secret.txt" not in attachment.storage_path
    result = await feed(user=456, callback=f"attachment:{attachment.id}")
    assert not any(type(m).__name__ == "SendDocument" for m in result)
    await feed(user=999, callback=f"admin_ticket:{ticket.id}:0")
    await feed(user=999, text="Ответ поддержки")
    assert (await db_session.execute(select(func.count()).select_from(SupportMessage))).scalar() == 3
    await feed(user=999, callback=f"admin_ticket_close:{ticket.id}")
    action = (await db_session.execute(select(BotAction).where(BotAction.kind == "admin_ticket_close"))).scalar_one()
    await feed(user=999, callback=f"confirm:{action.id}")
    assert ticket.status == "closed"
    await feed(text="Ещё вопрос")
    assert (await db_session.execute(select(func.count()).select_from(SupportMessage))).scalar() == 3


async def test_topup_requires_confirmation_and_duplicate_does_not_recreate(cabinet, db_session, monkeypatch):
    from tests.test_crypto_payments import FakeCryptoPayClient

    feed, _ = cabinet
    await partner(db_session)
    fake = FakeCryptoPayClient()
    monkeypatch.setattr("app.telegram.actions.get_crypto_pay_client", lambda: fake)
    await feed(callback="topup")
    await feed(text="999")
    assert not fake.created
    await feed(text="1500")
    action = (await db_session.execute(select(BotAction))).scalar_one()
    await feed(callback=f"confirm:{action.id}")
    await feed(callback=f"confirm:{action.id}")
    assert len(fake.created) == 1
    assert (await db_session.execute(select(func.count()).select_from(PaymentInvoice))).scalar() == 1


async def test_lava_top_payment_email_is_saved_reused_and_changeable(cabinet, db_session, monkeypatch):
    from tests.test_lava_top_payments import FakeLavaTopClient

    feed, _ = cabinet
    owner = await partner(db_session)
    monkeypatch.setattr(get_settings(), "payment_provider", "lava_top")
    fake = FakeLavaTopClient()
    monkeypatch.setattr("app.payments.service.get_lava_top_client", lambda: fake)

    screen = (await feed(callback="topup"))[-1]
    assert "Укажите email" in screen.text
    await feed(text="Buyer@Example.org")
    await db_session.refresh(owner)
    assert owner.payment_email == "buyer@example.org"
    confirmation = (await feed(text="1500"))[-1]
    assert "Создать счёт на 1,500 ₽" in confirmation.text
    assert "На баланс зачислится 1,500 ₽" in confirmation.text
    action = (
        await db_session.execute(
            select(BotAction).where(BotAction.kind == "invoice_create", BotAction.status == "pending")
        )
    ).scalar_one()
    await feed(callback=f"confirm:{action.id}")

    screen = (await feed(callback="topup"))[-1]
    assert "buyer@example.org" in screen.text
    assert (await db_session.get(BotDialog, "123")).state == "topup"
    await feed(text="1600")
    action = (
        await db_session.execute(
            select(BotAction).where(BotAction.kind == "invoice_create", BotAction.status == "pending")
        )
    ).scalar_one()
    await feed(callback=f"confirm:{action.id}")
    assert fake.created == [(1500, "buyer@example.org"), (1600, "buyer@example.org")]

    await feed(callback="payment_email")
    await feed(text="new@example.org")
    await db_session.refresh(owner)
    assert owner.payment_email == "new@example.org"


async def test_delete_allows_new_registration_and_transfer_preserves_account(cabinet, db_session):
    from app.accounts.router import transfer_telegram
    from app.accounts.schemas import TransferTelegramCreate

    feed, _ = cabinet
    owner = await partner(db_session)
    owner.payment_email = "buyer@example.org"
    await db_session.commit()
    old_id = owner.id
    await transfer_telegram(owner.id, TransferTelegramCreate(telegram_id="456", reason="Identity verified"), db_session)
    await db_session.commit()
    assert owner.id == old_id and owner.balance_rub == Decimal("1000")
    result = await feed(callback="balance")
    assert "1000.00" not in result[-1].text
    await feed(user=456, callback="delete")
    action = (await db_session.execute(select(BotAction))).scalar_one()
    await feed(user=456, callback=f"confirm:{action.id}")
    assert owner.status == "deleted" and owner.telegram_id.startswith("deleted:")
    assert owner.payment_email is None
    replacement = await partner(db_session, "456")
    assert replacement.id != old_id


async def test_unknown_uuid_and_admin_dialog_do_not_leak(cabinet, db_session):
    feed, _ = cabinet
    await partner(db_session)
    dialog = BotDialog(telegram_id="123", state="admin_account", data={})
    db_session.add(dialog)
    await db_session.commit()
    result = await feed(text=str(uuid4()))
    assert "Действие недоступно" in result[-1].text



async def test_admin_can_switch_fx_between_manual_and_automatic(cabinet, db_session):
    from app.billing.models import FxFallbackSetting

    feed, _ = cabinet
    await feed(user=999, callback="admin_fx_manual")
    await feed(user=999, text="97.50")
    manual_action = (
        await db_session.execute(
            select(BotAction).where(BotAction.kind == "admin_fx").order_by(BotAction.created_at.desc())
        )
    ).scalars().first()
    assert manual_action.payload == {"automatic_enabled": False, "rate": "97.50"}
    await feed(user=999, callback=f"confirm:{manual_action.id}")
    manual = (
        await db_session.execute(
            select(FxFallbackSetting).order_by(FxFallbackSetting.created_at.desc())
        )
    ).scalars().first()
    assert manual.automatic_enabled is False
    assert manual.rate == Decimal("97.500000")

    await feed(user=999, callback="admin_fx_auto")
    auto_action = (
        await db_session.execute(
            select(BotAction)
            .where(BotAction.kind == "admin_fx", BotAction.status == "pending")
            .order_by(BotAction.created_at.desc())
        )
    ).scalars().first()
    assert auto_action.payload == {"automatic_enabled": True}
    await feed(user=999, callback=f"confirm:{auto_action.id}")
    automatic = (
        await db_session.execute(
            select(FxFallbackSetting).order_by(FxFallbackSetting.created_at.desc())
        )
    ).scalars().first()
    assert automatic.automatic_enabled is True
    assert automatic.rate == Decimal("97.500000")


async def test_legacy_lava_topup_exemption_hides_ten_percent_from_balance_and_confirmation(
    cabinet, db_session, monkeypatch,
):
    from tests.test_lava_top_payments import FakeLavaTopClient

    feed, _ = cabinet
    owner = await partner(db_session)
    owner.payment_email = "buyer@example.org"
    owner.lava_top_surcharge_exempt = True
    await db_session.commit()
    monkeypatch.setattr(get_settings(), "lava_top_surcharge_rate", Decimal("0.10"))
    monkeypatch.setattr(get_settings(), "payment_provider", "lava_top")
    fake = FakeLavaTopClient()
    monkeypatch.setattr("app.payments.service.get_lava_top_client", lambda: fake)

    balance = (await feed(callback="balance"))[-1]
    assert "надбавка Lava.top отключена" in balance.text
    assert "10%" not in balance.text
    await feed(callback="topup")
    preview = (await feed(text="3000"))[-1]
    assert "Создать счёт на 3,000 ₽" in preview.text
    assert "без дополнительной надбавки Lava.top" in preview.text
    action = (
        await db_session.execute(
            select(BotAction).where(BotAction.kind == "invoice_create", BotAction.status == "pending")
        )
    ).scalar_one()
    await feed(callback=f"confirm:{action.id}")
    assert fake.created == [(3000, "buyer@example.org")]


async def test_paid_invoice_queue_displays_full_uuid_in_message(cabinet, db_session):
    feed, _ = cabinet
    owner = await partner(db_session)
    payment = PaymentInvoice(
        partner_id=owner.id, requested_rub=Decimal("1000"),
        idempotency_key="admin-queue-full-uuid", status="paid_waiting_credit",
    )
    db_session.add(payment)
    await db_session.commit()
    messages = await feed(user=999, callback="admin_payments:0")
    assert payment.id in messages[-1].text
    buttons = [button for row in messages[-1].reply_markup.inline_keyboard for button in row]
    assert any(button.callback_data == f"admin_credit:{payment.id}" for button in buttons)
    assert all(len((button.callback_data or "").encode()) <= 64 for button in buttons)
