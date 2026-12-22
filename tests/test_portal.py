"""Full partner portal workflows: tenant isolation, forms, billing and no-store secrets."""

import hashlib
import hmac
import os
import re
import time
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.accounts.models import ApiKey, Partner
from app.billing.models import LedgerEntry
from app.catalog.models import Model, PartnerPrice
from app.dashboard import web as cabinet
from app.generations.models import Generation
from app.infrastructure.config import get_settings
from app.infrastructure.security import create_api_key
from app.main import app
from app.payments.models import PaymentInvoice


@pytest.fixture
async def portal_browser(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_bot_token", "test-portal-telegram-token")
    monkeypatch.setattr(get_settings(), "telegram_bot_username", "apineurobrobot")
    sessions = {}

    async def store(token, partner_id):
        sessions[token] = partner_id

    async def read(token):
        return sessions.get(token)

    async def destroy(token):
        sessions.pop(token, None)

    monkeypatch.setattr(cabinet, "_store_session", store)
    monkeypatch.setattr(cabinet, "_read_session", read)
    monkeypatch.setattr(cabinet, "_destroy_session", destroy)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver") as browser:
        yield browser


@pytest.fixture
async def portal_accounts(db_session):
    own = Partner(
        telegram_id="602340101", company_name="North Cloud", project_name="Neironych Studio",
        status="active", balance_rub=Decimal("420.75"), payment_email="owner@example.org",
    )
    other = Partner(
        telegram_id="602340102", company_name="Foreign Tenant Secret", project_name="Foreign Tenant Studio",
        status="active", balance_rub=Decimal("999999.00"),
    )
    db_session.add_all([own, other])
    await db_session.flush()

    own_token, own_hash = create_api_key()
    other_token, other_hash = create_api_key()
    own_key = ApiKey(
        partner_id=own.id, name="My production key", key_hash=own_hash,
        key_prefix=own_token[:8], is_active=True,
    )
    other_key = ApiKey(
        partner_id=other.id, name="foreign-key-hidden", key_hash=other_hash,
        key_prefix=other_token[:8], is_active=True,
    )
    db_session.add_all([own_key, other_key])
    db_session.add_all([
        Generation(
            partner_id=own.id, model_id="own-model-id", model_slug="gemini-own",
            mode="text-to-video", resolution="720p", duration_seconds=4,
            idempotency_key="portal-own-gen", partner_price_rub=Decimal("21.00"),
            prompt="Visible own prompt", status="completed", actual_charge_rub=Decimal("18.50"),
        ),
        Generation(
            partner_id=other.id, model_id="other-model-id", model_slug="foreign-model-hidden",
            mode="text-to-video", resolution="720p", duration_seconds=4,
            idempotency_key="portal-other-gen", partner_price_rub=Decimal("900.00"),
            prompt="Foreign Tenant Secret prompt", status="completed",
            actual_charge_rub=Decimal("800.00"),
        ),
    ])
    db_session.add_all([
        LedgerEntry(
            partner_id=own.id, operation_type="generation_charge",
            amount_rub=Decimal("-18.50"), balance_after_rub=Decimal("420.75"),
            idempotency_key="portal-own-ledger",
        ),
        LedgerEntry(
            partner_id=other.id, operation_type="generation_charge",
            amount_rub=Decimal("-800"), balance_after_rub=Decimal("999999"),
            idempotency_key="portal-foreign-ledger",
        ),
    ])
    db_session.add_all([
        PaymentInvoice(
            partner_id=own.id, provider="crypto_pay", idempotency_key="portal-own-invoice",
            requested_rub=Decimal("1000.00"), status="creating",
        ),
        PaymentInvoice(
            partner_id=other.id, provider="crypto_pay", idempotency_key="portal-foreign-invoice",
            requested_rub=Decimal("90000.00"), status="creating",
        ),
    ])
    await db_session.commit()
    return own, other, own_key, other_key, own_token


def _telegram_data(telegram_id: str) -> dict:
    fields = {"id": int(telegram_id), "first_name": "Portal", "auth_date": int(time.time())}
    message = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    digest = hashlib.sha256(get_settings().telegram_bot_token.encode()).digest()
    fields["hash"] = hmac.new(digest, message.encode(), hashlib.sha256).hexdigest()
    return fields


async def _authenticate(browser, partner):
    response = await browser.get("/cabinet")
    csrf = re.search(r'<meta name="tg-login-csrf" content="([^"]+)"', response.text).group(1)
    payload = {**_telegram_data(partner.telegram_id), "csrf": csrf}
    login = await browser.post(
        "/cabinet/telegram", json=payload,
        headers={"Origin": get_settings().public_api_base_url.rstrip("/")},
    )
    assert login.status_code == 200, login.text
    session = browser.cookies.get(cabinet._SESSION_COOKIE)
    assert session
    return cabinet._csrf_for_session(session, get_settings().telegram_bot_token)


def _form(csrf, action, **fields):
    return {"csrf": csrf, "action": action, **fields}


async def _post(browser, csrf, action, **fields):
    return await browser.post(
        "/cabinet/action", data=_form(csrf, action, **fields),
        headers={"Origin": get_settings().public_api_base_url.rstrip("/")},
        follow_redirects=False,
    )


async def test_portal_sections_and_assets_are_real_and_private(portal_browser, portal_accounts):
    own, _, _, _, raw_secret = portal_accounts
    assert (await portal_browser.get("/cabinet/export/logs")).status_code == 401
    without_login = await portal_browser.post(
        "/cabinet/action", data={"action": "create_key", "csrf": "x"}
    )
    assert without_login.status_code == 401
    csrf = await _authenticate(portal_browser, own)
    assert len(csrf) == 64
    for section, expected in (
        ("overview", "Обзор использования"),
        ("activity", "Аналитика"),
        ("logs", "Журнал запросов"),
        ("models", "Модели и тарифы"),
        ("keys", "Создать новый ключ"),
        ("credits", "Пополнить баланс"),
        ("invoices", "Счета"),
        ("ledger", "Операции по балансу"),
        ("settings", "Настройки"),
    ):
        response = await portal_browser.get("/cabinet", params={"section": section})
        assert response.status_code == 200, (section, response.text)
        assert expected in response.text
        assert "Foreign Tenant Secret" not in response.text
        assert raw_secret not in response.text
        assert response.headers["cache-control"].startswith("private, no-store")
    assert (await portal_browser.get("/ui/portal.css")).status_code == 200
    assert (await portal_browser.get("/ui/portal.js")).status_code == 200


async def test_key_creation_is_one_time_and_revoke_tenant_scoped(
    portal_browser, db_session, portal_accounts
):
    own, _, _, foreign_key, _ = portal_accounts
    csrf = await _authenticate(portal_browser, own)
    denied = await _post(portal_browser, csrf, "revoke_key", key_id=foreign_key.id)
    assert denied.status_code == 404
    # A handled 404 rolls back the request transaction; reload the ORM object
    # explicitly instead of triggering an implicit async lazy DB round-trip.
    await db_session.refresh(foreign_key)
    assert foreign_key.is_active

    created = await _post(portal_browser, csrf, "create_key", name="Mobile backend")
    assert created.status_code == 200, created.text
    secret = re.search(r'<code id="new-api-key">([^<]+)</code>', created.text).group(1)
    assert secret.startswith("nrn_")
    assert created.headers["cache-control"].startswith("private, no-store")
    page = await portal_browser.get("/cabinet?section=keys")
    assert "Mobile backend" in page.text
    assert secret not in page.text

    new_key = (
        await db_session.execute(
            select(ApiKey).where(ApiKey.partner_id == own.id, ApiKey.name == "Mobile backend")
        )
    ).scalar_one()
    revoked = await _post(portal_browser, csrf, "revoke_key", key_id=new_key.id)
    assert revoked.status_code == 303
    await db_session.refresh(new_key)
    assert not new_key.is_active
    await db_session.refresh(foreign_key)
    assert foreign_key.is_active


async def test_csrf_and_origin_guard_all_browser_mutations(portal_browser, db_session, portal_accounts):
    own, _, _, _, _ = portal_accounts
    csrf = await _authenticate(portal_browser, own)
    bad_csrf = await _post(portal_browser, "f" * 64, "create_key", name="forged")
    assert bad_csrf.status_code == 403
    bad_origin = await portal_browser.post(
        "/cabinet/action",
        data=_form(csrf, "create_key", name="forged"),
        headers={"Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403
    count = (await db_session.execute(select(ApiKey).where(ApiKey.partner_id == own.id))).scalars().all()
    assert len(count) == 1


async def test_ledger_generations_exports_exclude_other_tenants(portal_browser, portal_accounts):
    own, _, _, _, _ = portal_accounts
    await _authenticate(portal_browser, own)
    for section in ("overview", "logs", "activity", "ledger", "invoices", "credits"):
        result = await portal_browser.get("/cabinet", params={"section": section})
        assert "foreign-model-hidden" not in result.text
        assert "999999" not in result.text
        assert "90000" not in result.text
    logs = (await portal_browser.get("/cabinet/export/logs")).text
    assert "gemini-own" in logs
    assert "foreign-model-hidden" not in logs
    ledger = (await portal_browser.get("/cabinet/export/ledger")).text
    assert "420.75" in ledger
    assert "999999" not in ledger
    invoices = (await portal_browser.get("/cabinet/export/invoices")).text
    assert "1000" in invoices
    assert "90000" not in invoices


async def test_catalog_shows_production_but_never_draft(portal_browser, db_session, portal_accounts):
    own, _, _, _, _ = portal_accounts
    public = Model(
        slug="public-portal-model", name="Public Example Model", modality="image", status="production",
        has_provider_integration=True, has_public_docs=True, has_successful_smoke=True,
    )
    draft = Model(slug="private-incomplete-draft", name="Draft Supplier Secret", modality="image", status="draft")
    db_session.add_all([public, draft])
    await db_session.flush()
    db_session.add_all([
        PartnerPrice(
            model_id=public.id, price_rub=Decimal("12.50"), provider_cost_usdt=Decimal("0.01"),
            mode="default", resolution="default", billing_unit="generation",
        ),
        PartnerPrice(
            model_id=draft.id, price_rub=Decimal("99.00"), provider_cost_usdt=Decimal("0.01"),
            mode="default", resolution="default", billing_unit="generation",
        ),
    ])
    await db_session.commit()
    await _authenticate(portal_browser, own)
    response = await portal_browser.get("/cabinet?section=models")
    assert response.status_code == 200, response.text
    assert "Public Example Model" in response.text
    assert "12.50" in response.text
    assert "Draft Supplier Secret" not in response.text
    projection = await portal_browser.get(
        "/cabinet/workspace-data", params={"section": "models", "q": "public-portal-model"},
    )
    assert projection.status_code == 200
    assert projection.headers["cache-control"].startswith("private, no-store")
    assert projection.json()["models"] == [{
        "id": "public-portal-model", "name": "Public Example Model", "category": "Изображение",
        "tariffs": [{"label": "Базовый тариф", "price": "12.50 ₽", "unit": "за результат"}],
    }]
    hidden = await portal_browser.get(
        "/cabinet/workspace-data", params={"section": "models", "q": "private-incomplete-draft"},
    )
    assert hidden.status_code == 200 and hidden.json()["models"] == []


async def test_payment_email_update_and_invalid_amount_do_not_create_invoice(
    portal_browser, db_session, portal_accounts
):
    own, _, _, _, _ = portal_accounts
    csrf = await _authenticate(portal_browser, own)
    invalid = await _post(
        portal_browser, csrf, "create_invoice",
        requested_rub="12", idempotency_key="invoice-portal-err", buyer_email="owner@example.org",
    )
    assert invalid.status_code == 422
    updated = await _post(portal_browser, csrf, "update_email", buyer_email="new@example.org")
    assert updated.status_code == 303
    await db_session.refresh(own)
    assert own.payment_email == "new@example.org"
    assert "new@example.org" in (await portal_browser.get("/cabinet?section=settings")).text
    old_invoices = (await db_session.execute(
        select(PaymentInvoice).where(PaymentInvoice.partner_id == own.id)
    )).scalars().all()
    assert len(old_invoices) == 1


async def test_invoice_creation_reuses_business_service(
    portal_browser, monkeypatch, portal_accounts
):
    own, _, _, _, _ = portal_accounts
    csrf = await _authenticate(portal_browser, own)
    observed = []

    async def fake_create(payload, db, partner):
        observed.append((payload, partner.id))
        return None

    monkeypatch.setattr("app.payments.router.create_invoice", fake_create)
    result = await _post(
        portal_browser, csrf, "create_invoice",
        requested_rub="1500", idempotency_key="invoice-browser-replay-1",
        buyer_email="owner@example.org",
    )
    assert result.status_code == 303, result.text
    assert result.headers["location"].startswith("/cabinet?section=invoices")
    assert observed[0][0].requested_rub == 1500
    assert observed[0][0].idempotency_key == "invoice-browser-replay-1"
    assert observed[0][1] == own.id


async def test_generation_detail_does_not_resolve_foreign_id(
    portal_browser, db_session, portal_accounts
):
    own, other, _, _, _ = portal_accounts
    target = (
        await db_session.execute(select(Generation).where(Generation.partner_id == other.id))
    ).scalar_one()
    await _authenticate(portal_browser, own)
    result = await portal_browser.get("/cabinet", params={"section": "logs", "generation": target.id})
    assert result.status_code == 200
    assert "Foreign Tenant Secret prompt" not in result.text
    assert "foreign-model-hidden" not in result.text


async def test_unknown_action_and_export_rejected(portal_browser, portal_accounts):
    own, _, _, _, _ = portal_accounts
    csrf = await _authenticate(portal_browser, own)
    response = await _post(portal_browser, csrf, "credit_balance", requested_rub="10000000")
    assert response.status_code == 422
    assert (await portal_browser.get("/cabinet/export/private-secrets")).status_code == 404


async def test_partner_pages_omit_internal_commercial_details(portal_browser, portal_accounts):
    own, _, _, _, _ = portal_accounts
    await _authenticate(portal_browser, own)
    for section in ('models', 'credits'):
        response = await portal_browser.get('/cabinet', params={'section': section})
        assert response.status_code == 200
        for phrase in ('Тарификация и валюта рассчитываются на сервере', 'Цены поставщика',
                       'закупочные лимиты', 'Покрытие себестоимости'):
            assert phrase not in response.text
    assert 'Фактическое списание отображается в журнале запросов' in (
        await portal_browser.get('/cabinet?section=models')
    ).text
    assert 'Кредитный лимит' in (await portal_browser.get('/cabinet?section=credits')).text


async def test_cabinet_links_to_configured_public_docs_origin(portal_browser, portal_accounts, monkeypatch):
    docs = "https://xn--e1aikcel5c5a.online/docs"
    monkeypatch.setattr(get_settings(), "public_docs_url", docs)
    login = await portal_browser.get("/cabinet")
    assert f'href="{docs}"' in login.text
    await _authenticate(portal_browser, portal_accounts[0])
    page = await portal_browser.get("/cabinet")
    assert f'href="{docs}?lang=ru"' in page.text
    assert 'href="/cabinet?section=integration"' in page.text


async def test_broadcast_admin_publish_upload_and_tenant_isolation(
    portal_browser, portal_accounts, db_session, monkeypatch, tmp_path,
):
    from app.broadcasts.models import Attachment, Recipient

    own, other, *_ = portal_accounts
    outsider = Partner(telegram_id="602340103", company_name="Outsider", project_name="Other", status="active")
    db_session.add(outsider)
    await db_session.commit()
    monkeypatch.setattr(get_settings(), "admin_telegram_id", own.telegram_id)
    monkeypatch.setattr(get_settings(), "broadcast_storage_dir", str(tmp_path))
    csrf = await _authenticate(portal_browser, own)
    origin = {"Origin": get_settings().public_api_base_url.rstrip("/")}
    response = await portal_browser.post(
        "/cabinet/broadcasts", headers=origin, data={
            "csrf": csrf, "title": "Новости API", "body": "See https://example.com/ <script>alert(1)</script>",
            "button_label": "Docs", "button_url": "https://example.com/docs",
        },
    )
    assert response.status_code == 303, response.text
    path = response.headers["location"]
    campaign_id = path.rsplit("/", 1)[-1]
    response = await portal_browser.post(
        path + "/upload", headers=origin, data={"csrf": csrf},
        files=[("files", ("fake.jpg", b"<script>bad</script>", "image/jpeg"))],
    )
    assert response.status_code == 422
    response = await portal_browser.post(
        path + "/upload", headers=origin, data={"csrf": csrf},
        files=[("files", ("report.pdf", b"%PDF-1.7\nbody", "application/pdf"))],
    )
    assert response.status_code == 303, response.text
    attachment = (await db_session.execute(
        select(Attachment).where(Attachment.broadcast_id == campaign_id)
    )).scalar_one()
    attachment_path = f"/cabinet/broadcast-files/{attachment.id}"
    preview = await portal_browser.get(path)
    assert preview.status_code == 200 and "&lt;script&gt;" in preview.text
    assert (await portal_browser.get(attachment_path)).status_code == 200
    assert (await portal_browser.post(
        path + "/publish", headers=origin, data={"csrf": csrf, "audience": "all"},
    )).status_code == 422
    for _ in range(2):
        response = await portal_browser.post(path + "/publish", headers=origin, data={
            "csrf": csrf, "confirm": "yes", "audience": "selected", "recipient_ids": other.id,
        })
        assert response.status_code == 303, response.text
    row = (await db_session.execute(select(Recipient).where(Recipient.broadcast_id == campaign_id))).scalar_one()
    assert row.partner_id == other.id
    recipient_id = row.id
    assert (await portal_browser.post(
        path + "/remove", headers=origin, data={"csrf": csrf, "attachment_id": attachment.id},
    )).status_code == 409

    portal_browser.cookies.clear()
    await db_session.refresh(outsider)
    outsider_csrf = await _authenticate(portal_browser, outsider)
    assert (await portal_browser.get(path)).status_code == 403
    assert (await portal_browser.get(attachment_path)).status_code == 404
    assert "Новости API" not in (await portal_browser.get("/cabinet?section=notifications")).text
    outsider_inbox = await portal_browser.get("/cabinet/workspace-data", params={"section": "notifications"})
    assert outsider_inbox.json()["rows"] == [] and not outsider_inbox.json()["canManageBroadcasts"]
    assert (await portal_browser.post(
        f"/cabinet/broadcast-read/{recipient_id}", headers=origin, data={"csrf": outsider_csrf},
    )).status_code == 404

    portal_browser.cookies.clear()
    await db_session.refresh(other)
    other_csrf = await _authenticate(portal_browser, other)
    inbox = await portal_browser.get("/cabinet?section=notifications")
    assert "Новости API" in inbox.text and "Уведомления (1)" in inbox.text
    assert "&lt;script&gt;" in inbox.text and "<script>alert(1)</script>" not in inbox.text
    projection = await portal_browser.get("/cabinet/workspace-data", params={"section": "notifications"})
    data = projection.json()
    assert data["unreadCount"] == 1 and data["rows"][0]["id"] == recipient_id
    assert data["rows"][0]["attachments"][0]["id"] == attachment.id
    assert {"text": "https://example.com/", "url": "https://example.com/"} in data["rows"][0]["parts"]
    assert data["rows"][0]["button"]["url"] == "https://example.com/docs"
    downloaded = await portal_browser.get(attachment_path)
    assert downloaded.status_code == 200 and downloaded.content == b"%PDF-1.7\nbody"
    assert downloaded.headers["content-disposition"].startswith("attachment")
    assert (await portal_browser.post(
        f"/cabinet/broadcast-read/{recipient_id}", headers=origin, data={"csrf": "bad"},
    )).status_code == 403
    assert (await portal_browser.post(
        f"/cabinet/broadcast-read/{recipient_id}", headers=origin, data={"csrf": other_csrf},
    )).status_code == 303
    inbox = await portal_browser.get("/cabinet?section=notifications")
    assert "Уведомления (1)" not in inbox.text and "Прочитано" in inbox.text
    projection = await portal_browser.get("/cabinet/workspace-data", params={"section": "notifications"})
    assert projection.json()["unreadCount"] == 0 and projection.json()["rows"][0]["read"]


async def test_web_cabinet_selects_lava_paypal(portal_browser, portal_accounts, monkeypatch):
    from pydantic import SecretStr

    from app.infrastructure.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "lava_top_api_key", SecretStr("test-lava"))
    monkeypatch.setattr(settings, "lava_top_offer_id", "11111111-1111-4111-8111-111111111111")
    monkeypatch.setattr(settings, "lava_top_webhook_secret", SecretStr("test-lava-webhook"))
    for flag in ("lava_top_card_enabled", "lava_top_visa_enabled", "lava_top_paypal_enabled"):
        monkeypatch.setattr(settings, flag, True)
    own, *_ = portal_accounts
    csrf = await _authenticate(portal_browser, own)
    response = await portal_browser.get("/cabinet?section=credits")
    assert response.status_code == 200
    assert all(f'value="{method}"' in response.text for method in ("lava_card", "lava_visa", "lava_paypal"))
    observed = []

    async def create(payload, db, partner):
        observed.append(payload.payment_method)

    monkeypatch.setattr("app.payments.router.create_invoice", create)
    response = await _post(portal_browser, csrf, "create_invoice", requested_rub="1500",
                           idempotency_key="web-paypal-test", buyer_email="buyer@example.org",
                           payment_method="lava_paypal")
    assert response.status_code == 303 and observed == ["lava_paypal"]


async def test_public_model_profile_and_authenticated_playground_entry(
    portal_browser, db_session, portal_accounts, monkeypatch
):
    from app.dashboard import react_ui

    monkeypatch.setattr(react_ui, "available", lambda: False)
    own, _, _, _, raw_secret = portal_accounts
    slug = "gpt-image-2.5-sunburst"
    model = (await db_session.execute(select(Model).where(Model.slug == slug))).scalar_one_or_none()
    if model is None:
        model = Model(
            slug=slug, name="GPT Image 2.5 Sunburst", modality="image", status="production",
            has_provider_integration=True, has_public_docs=True, has_successful_smoke=True,
        )
        db_session.add(model)
        await db_session.flush()
    model.status = "production"
    price = (await db_session.execute(
        select(PartnerPrice).where(PartnerPrice.model_id == model.id).limit(1)
    )).scalar_one_or_none()
    if price is None:
        db_session.add(PartnerPrice(
            model_id=model.id, price_rub=Decimal("3.50"), provider_cost_usdt=Decimal("0.01"),
            mode="default", resolution="default", billing_unit="generation",
        ))
    await db_session.commit()
    url = f"/models/{slug}"
    public = await portal_browser.get(url)
    assert public.status_code == 200, public.text
    assert "model-page" in public.text
    assert "Особенности и параметры API" in public.text
    assert "Примеры запросов" in public.text
    assert 'href="#playground"' in public.text
    assert "section=playground&amp;model=" + slug in public.text
    assert 'name="playground-csrf"' not in public.text
    assert "private, no-store" in public.headers["cache-control"]
    assert "cookie" in public.headers["vary"].lower()
    csrf = await _authenticate(portal_browser, own)
    signed_in = await portal_browser.get(url)
    assert signed_in.status_code == 200, signed_in.text
    assert f'data-model="{slug}"' in signed_in.text
    assert f'name="playground-csrf" content="{csrf}"' in signed_in.text
    assert "Отправить платный запрос" in signed_in.text
    assert raw_secret not in signed_in.text
    assert "private, no-store" in signed_in.headers["cache-control"]
    assert "cookie" in signed_in.headers["vary"].lower()
    direct = await portal_browser.get("/cabinet", params={"section": "playground", "model": slug})
    assert direct.status_code == 200
    assert f'data-model="{slug}"' in direct.text

    # With the packaged React application present, the public card must not mount
    # another legacy form. The selected model follows the authenticated entry.
    monkeypatch.setattr(react_ui, "available", lambda: True)
    current = await portal_browser.get(url)
    assert current.status_code == 200
    assert "Открыть песочницу" in current.text
    assert "section=playground&amp;model=" + slug in current.text
    assert 'id="pg-app"' not in current.text
    assert 'name="playground-csrf"' not in current.text
    assert "private, no-store" in current.headers["cache-control"]
    entry = await portal_browser.get(
        "/cabinet", params={"section": "playground", "model": slug}, follow_redirects=False,
    )
    assert entry.status_code == 303
    assert entry.headers["location"] == f"/cabinet-ui/?section=playground&model={slug}"


async def test_react_integration_data_uses_session_and_contracts(portal_browser, db_session, portal_accounts):
    own, _, own_key, _, raw_secret = portal_accounts
    slug = "gpt-image-2.5-sunburst"
    model = await db_session.scalar(select(Model).where(Model.slug == slug))
    if model is None:
        model = Model(slug=slug, name="GPT Image 2.5 Sunburst", modality="image", status="production")
        db_session.add(model)
    else:
        model.status = "production"
    await db_session.commit()
    url = "/cabinet/integration-data"
    anonymous = await portal_browser.get(url, params={"model": slug})
    assert anonymous.status_code == 401
    assert "no-store" in anonymous.headers["cache-control"]
    await _authenticate(portal_browser, own)
    response = await portal_browser.get(url, params={"model": slug})
    assert response.status_code == 200
    assert response.json()["balanceDisplay"] == "420.75 ₽"
    selected = response.json()["model"]
    assert selected["id"] == slug
    assert selected["endpoint"] == "/v1/images/generations"
    assert response.json()["quickStart"] == {
        "hasActiveKey": True, "availableBalance": "420.75 ₽", "hasAvailableBalance": True,
    }
    assert slug in selected["agentInstructions"]
    assert "Foreign Tenant Secret" not in response.text
    assert raw_secret not in response.text
    assert "no-store" in response.headers["cache-control"]
    assert "cookie" in response.headers["vary"].lower()
    missing = await portal_browser.get(url, params={"model": "not-a-public-model"})
    assert missing.status_code == 404
    assert "no-store" in missing.headers["cache-control"]
    assert "quickStart" not in missing.json()

    own_key.is_active = False
    own.balance_rub = Decimal("0.00")
    await db_session.commit()
    needs_setup = await portal_browser.get(url, params={"model": slug, "lang": "en"})
    assert needs_setup.json()["quickStart"] == {
        "hasActiveKey": False, "availableBalance": "0.00 ₽", "hasAvailableBalance": False,
    }
    assert own_key.key_prefix not in needs_setup.text
    assert raw_secret not in needs_setup.text
    assert "foreign-key-hidden" not in needs_setup.text

    model.status = "draft"
    await db_session.commit()
    draft = await portal_browser.get(url, params={"model": slug})
    assert draft.status_code == 404 and "quickStart" not in draft.json()



async def test_react_integration_directory_has_agent_installer(portal_browser, db_session, portal_accounts):
    own, _, _, _, raw_secret = portal_accounts
    for slug, status in (("claude-opus-5-5", "production"), ("claude-sonnet-5-5", "draft")):
        row = await db_session.scalar(select(Model).where(Model.slug == slug))
        if row is None:
            db_session.add(Model(slug=slug, name=slug, modality="chat", status=status))
        else:
            row.status = status
    await db_session.commit()
    await _authenticate(portal_browser, own)
    response = await portal_browser.get("/cabinet/integration-data", params={"lang": "ru"})
    assert response.status_code == 200
    html = response.json()["agentGuidesHtml"]
    assert 'id="agent-claude-code"' in html
    assert 'data-agent-filename="neuronych-claude.cmd"' in html
    assert 'data-agent-download-prefix=' in html
    assert "/cabinet?section=keys" in html
    assert '<option value="claude-opus-5-5">' in html
    assert '<option value="claude-sonnet-5-5">' not in html
    assert raw_secret not in response.text
    assert "no-store" in response.headers["cache-control"]
    english = await portal_browser.get("/cabinet/integration-data", params={"lang": "en"})
    assert "Connect an AI agent" in english.json()["agentGuidesHtml"]


async def test_packaged_react_shell_preserves_auth_and_classic_fallback(
    portal_browser, portal_accounts, monkeypatch, tmp_path,
):
    from app.dashboard import react_ui

    own, _, _, _, raw_secret = portal_accounts
    monkeypatch.setattr(react_ui, "_BUILD_ROOT", tmp_path)
    (tmp_path / "index.html").write_text("<html>React shell</html>", encoding="utf-8")
    assets = tmp_path / "_next" / "static"
    assets.mkdir(parents=True)
    (assets / "test.js").write_text("console.log('static')", encoding="utf-8")
    anonymous = await portal_browser.get("/cabinet-ui/", follow_redirects=False)
    assert anonymous.status_code == 303
    assert anonymous.headers["location"].startswith("/cabinet?section=integration")
    await _authenticate(portal_browser, own)
    entry = await portal_browser.get("/cabinet?section=integration", follow_redirects=False)
    assert entry.status_code == 303
    assert entry.headers["location"] == "/cabinet-ui/"
    for section in (
        "overview", "activity", "logs", "ledger", "models", "keys", "settings", "credits", "invoices",
        "referrals", "notifications", "playground",
    ):
        entry = await portal_browser.get("/cabinet", params={"section": section}, follow_redirects=False)
        assert entry.status_code == 303
        assert entry.headers["location"] == f"/cabinet-ui/?section={section}"
        fallback = await portal_browser.get("/cabinet", params={"section": section, "ui": "classic"})
        assert fallback.status_code == 200 and "React shell" not in fallback.text
    filtered = await portal_browser.get("/cabinet?section=activity&days=7", follow_redirects=False)
    assert filtered.headers["location"] == "/cabinet-ui/?section=activity&days=7"
    filtered_catalog = await portal_browser.get("/cabinet?section=models&q=example", follow_redirects=False)
    assert filtered_catalog.headers["location"] == "/cabinet-ui/?section=models&q=example"
    playground = await portal_browser.get(
        "/cabinet?section=playground&model=test&generation_id=abc", follow_redirects=False,
    )
    assert playground.headers["location"] == "/cabinet-ui/?section=playground&model=test&generation_id=abc"
    shell = await portal_browser.get("/cabinet-ui/")
    assert shell.status_code == 200 and "React shell" in shell.text
    assert raw_secret not in shell.text
    assert "no-store" in shell.headers["cache-control"]
    assert "cookie" in shell.headers["vary"].lower()
    classic = await portal_browser.get("/cabinet?section=integration&ui=classic")
    assert classic.status_code == 200
    assert 'id="integrations"' in classic.text
    static = await portal_browser.get("/cabinet-ui/_next/static/test.js")
    assert static.status_code == 200 and "console.log" in static.text
    assert (await portal_browser.get("/cabinet-ui/_next/static/%2e%2e/%2e%2e/index.html")).status_code == 404
    (tmp_path / "index.html").unlink()
    unavailable = await portal_browser.get("/cabinet-ui/", follow_redirects=False)
    assert unavailable.status_code == 303


async def test_telegram_studio_keeps_existing_signed_session_and_web_routes(
    portal_browser, portal_accounts, monkeypatch, tmp_path,
):
    from app.dashboard import react_ui

    own, _, _, _, raw_secret = portal_accounts
    monkeypatch.setattr(react_ui, "_BUILD_ROOT", tmp_path)
    (tmp_path / "index.html").write_text("<html>Ordinary React cabinet</html>", encoding="utf-8")
    (tmp_path / "_next" / "static").mkdir(parents=True)
    (tmp_path / "telegram").mkdir()
    (tmp_path / "telegram" / "index.html").write_text("<html>Telegram Studio shell</html>", encoding="utf-8")

    path = react_ui.TELEGRAM_STUDIO_PATH
    opening = await portal_browser.get(path)
    assert opening.status_code == 200 and "Telegram Studio shell" in opening.text
    assert 'name="tg-studio-login"' not in opening.text
    assert (await portal_browser.get("/cabinet/workspace-data?section=overview")).status_code == 401
    anon = await portal_browser.get(path + "login/?return_to=https://example.net/")
    assert anon.status_code == 200 and 'name="tg-studio-login"' in anon.text
    assert "Telegram Studio shell" not in anon.text and "https://example.net/" not in anon.text
    assert "no-store" in anon.headers["cache-control"] and anon.headers["vary"] == "Cookie"
    csrf = re.search(r'<meta name="tg-login-csrf" content="([^"]+)"', anon.text).group(1)
    payload = {**_telegram_data(own.telegram_id), "csrf": csrf}
    rejected = await portal_browser.post("/cabinet/telegram", json=payload, headers={"Origin": "https://example.net"})
    assert rejected.status_code == 403
    assert (await portal_browser.get("/cabinet/integration-data")).status_code == 401
    login = await portal_browser.post(
        "/cabinet/telegram", json=payload,
        headers={"Origin": get_settings().public_api_base_url.rstrip("/")},
    )
    assert login.status_code == 200 and login.json() == {"redirect": "/cabinet"}
    assert portal_browser.cookies.get(cabinet._SESSION_COOKIE)

    authenticated = await portal_browser.get(path)
    assert authenticated.status_code == 200 and "Telegram Studio shell" in authenticated.text
    assert "no-store" in authenticated.headers["cache-control"]
    integration_data = await portal_browser.get("/cabinet/integration-data")
    assert integration_data.status_code == 200
    assert "Foreign Tenant Secret" not in integration_data.text and raw_secret not in integration_data.text
    regular = await portal_browser.get("/cabinet-ui/")
    assert "Ordinary React cabinet" in regular.text and "Telegram Studio shell" not in regular.text
    regular_redirect = await portal_browser.get("/cabinet?section=activity", follow_redirects=False)
    assert regular_redirect.headers["location"] == "/cabinet-ui/?section=activity"


async def test_cult_theme_covers_all_html_surfaces(portal_browser, db_session, portal_accounts, monkeypatch):
    from app.contracts.registry import MODELS
    from app.dashboard.yandex import _failure
    from app.dashboard.yandex_signup import _form as signup_form

    own, _, _, _, raw_secret = portal_accounts
    selected = {
        "image": "gpt-image-2.5-sunburst",
        "text": next(slug for slug, entry in MODELS.items() if entry["category"] == "chat"),
        "video": next(slug for slug, entry in MODELS.items() if entry["category"] == "video"),
    }
    for category, slug in selected.items():
        modality = "llm" if category == "text" else category
        model = await db_session.scalar(select(Model).where(Model.slug == slug))
        if model is None:
            model = Model(slug=slug, name=slug, modality=modality, status="production")
            db_session.add(model)
            await db_session.flush()
        else:
            model.status = "production"
        price = await db_session.scalar(select(PartnerPrice).where(PartnerPrice.model_id == model.id).limit(1))
        if price is None:
            db_session.add(PartnerPrice(
                model_id=model.id, price_rub=Decimal("3.50"), provider_cost_usdt=Decimal("0.01"),
                mode="default", resolution="default", billing_unit="generation",
            ))
    await db_session.commit()
    monkeypatch.setattr(get_settings(), "admin_telegram_id", own.telegram_id)
    monkeypatch.setattr(get_settings(), "terms_url", "https://example.test/terms")
    monkeypatch.setattr(get_settings(), "privacy_policy_url", "https://example.test/privacy")
    output = os.environ.get("CULT_FIXTURES_DIR")
    directory = Path(output) if output else None
    if directory is not None:
        directory.mkdir(parents=True, exist_ok=True)

    def verify(name, html):
        assert '/ui/cult.css?v=1' in html, name
        assert raw_secret not in html, name
        assert "Foreign Tenant Secret" not in html, name
        if directory is not None:
            (directory / f"{name}.html").write_text(html, encoding="utf-8")

    async def capture(name, url, *, params=None):
        response = await portal_browser.get(url, params=params)
        assert response.status_code == 200, (name, response.status_code, response.text[:300])
        verify(name, response.text)

    await capture("home", "/")
    await capture("home-en", "/", params={"lang": "en"})
    await capture("docs", "/docs")
    await capture("docs-en", "/docs", params={"lang": "en"})
    await capture("guide", "/guide")
    await capture("partners", "/partners")
    for route in ("models", "price", "prices"):
        await capture(route, f"/{route}")
    for category, slug in selected.items():
        await capture(f"category-{category}", f"/models/{category}")
        await capture(f"profile-{category}", f"/models/{slug}")
    await capture("login", "/cabinet")
    signup = signup_form({"csrf": "test", "legal_version": get_settings().legal_document_version})
    assert signup.status_code == 200
    verify("signup", signup.body.decode())
    verify("auth-error", _failure(403, "invalid_or_expired_oauth_state").body.decode())
    await _authenticate(portal_browser, own)
    for section in (
        "overview", "playground", "activity", "logs", "models", "integration", "keys",
        "credits", "invoices", "ledger", "referrals", "notifications", "settings",
    ):
        params = {"section": section, "ui": "classic"}
        if section == "playground":
            params["model"] = selected["image"]
        await capture(f"cabinet-{section}", "/cabinet", params=params)
    await capture("cabinet-integration-model", "/cabinet", params={
        "section": "integration", "model": selected["image"], "ui": "classic",
    })
    await capture("profile-signed-in", f"/models/{selected['image']}")
    await capture("admin-broadcasts", "/cabinet/broadcasts")
    catalogue = await portal_browser.get("/cabinet/playground/catalog")
    assert catalogue.status_code == 200
    if directory is not None:
        (directory / "playground-catalog.json").write_text(catalogue.text, encoding="utf-8")
    css = await portal_browser.get("/ui/cult.css")
    assert css.status_code == 200
    assert "--acid: #ccff00" in css.text
    assert "--cult-black: #0a0a0a" in css.text
    assert "Cult Playfair" in css.text
    assert "prefers-reduced-motion" in css.text


async def test_payment_unavailable_returns_to_cabinet(portal_browser, portal_accounts, monkeypatch):
    from fastapi import HTTPException

    own, *_ = portal_accounts
    csrf = await _authenticate(portal_browser, own)

    async def create(payload, db, partner):
        raise HTTPException(503, "payment_provider_temporarily_unavailable")

    monkeypatch.setattr("app.payments.router.create_invoice", create)
    response = await _post(portal_browser, csrf, "create_invoice", requested_rub="1000",
                           idempotency_key="web-unavailable-test", buyer_email="buyer@example.org",
                           payment_method="lava_card")
    assert response.status_code == 303
    page = await portal_browser.get(response.headers["location"])
    assert page.status_code == 200 and "Не удалось создать счёт" in page.text
    assert "payment_provider_temporarily_unavailable" not in page.text


@pytest.mark.parametrize(
    ("method", "provider", "status", "payment_url", "should_redirect"),
    [
        ("lava_top", "lava_top", "active", "https://app.lava.top/pay/test", True),
        ("lava_card", "lava_top", "active", "https://app.lava.top/pay/test", True),
        ("lava_visa", "lava_top", "active", "https://app.lava.top/pay/test", True),
        ("lava_paypal", "lava_top", "active", "https://app.lava.top/pay/test", True),
        ("crypto_pay", "crypto_pay", "active", "https://t.me/CryptoBot?start=test", True),
        ("lava_card", "lava_top", "creation_unknown", "https://app.lava.top/pay/test", False),
        ("lava_card", "lava_top", "credited", "https://app.lava.top/pay/test", False),
        ("lava_card", "lava_top", "active", None, False),
        ("lava_card", "lava_top", "active", "http://app.lava.top/pay/test", False),
        ("lava_card", "lava_top", "active", "https://app.lava.top.evil.example/pay/test", False),
        ("lava_card", "lava_top", "active", "https://app.lava.top@evil.example/pay/test", False),
        ("lava_card", "lava_top", "active", "https://app.lava.top:444/pay/test", False),
        ("lava_card", "lava_top", "active", "https://app.lava.top\\@evil.example/pay/test", False),
    ],
)
async def test_invoice_creation_redirects_only_to_active_trusted_checkout(
    portal_browser, portal_accounts, monkeypatch, method, provider, status, payment_url, should_redirect,
):
    own, *_ = portal_accounts
    csrf = await _authenticate(portal_browser, own)

    async def create(payload, db, partner):
        return PaymentInvoice(
            partner_id=partner.id, provider=provider, status=status,
            invoice_url=payment_url, requested_rub=Decimal("1000"),
            idempotency_key=payload.idempotency_key,
        )

    monkeypatch.setattr("app.payments.router.create_invoice", create)
    response = await _post(portal_browser, csrf, "create_invoice", requested_rub="1000",
                           idempotency_key="web-checkout-redirect", buyer_email="buyer@example.org",
                           payment_method=method)
    assert response.status_code == 303
    if should_redirect:
        assert response.headers["location"] == payment_url
    else:
        assert response.headers["location"].startswith("/cabinet?section=invoices")


async def test_react_workspace_data_is_private_and_uses_real_tenant_data(portal_browser, portal_accounts):
    own, _, _, _, raw_secret = portal_accounts
    url = "/cabinet/workspace-data"
    assert (await portal_browser.get(url)).status_code == 401
    await _authenticate(portal_browser, own)
    for section in ("overview", "activity", "logs", "ledger"):
        response = await portal_browser.get(url, params={"section": section, "days": 7})
        assert response.status_code == 200
        assert response.headers["cache-control"].startswith("private, no-store")
        assert "Cookie" in response.headers["vary"]
        assert raw_secret not in response.text
        assert "foreign-model-hidden" not in response.text
        assert "999999" not in response.text
        data = response.json()
        assert data["section"] == section
        assert data["balanceDisplay"] == "420.75 ₽"
        if section == "overview":
            assert data["activeKeys"] == 1
            assert data["recent"][0]["model"] == "gemini-own"
        if section == "activity":
            assert data["usage"]["days"] == 7
            assert data["usage"]["requests"] == 1
        if section == "logs":
            assert data["total"] == 1 and data["rows"][0]["model"] == "gemini-own"
        if section == "ledger":
            assert data["total"] == 1 and data["rows"][0]["amount"] == "-18.50"
    empty = await portal_browser.get(url, params={"section": "logs", "model": "foreign-model-hidden"})
    assert empty.json()["rows"] == []
    assert (await portal_browser.get(url, params={"section": "unknown"})).status_code == 404



async def test_react_account_and_billing_projection_and_one_time_key(portal_browser, portal_accounts):
    own, _, _, foreign_key, raw_secret = portal_accounts
    url = "/cabinet/workspace-data"
    for section in ("keys", "settings", "credits", "invoices"):
        assert (await portal_browser.get(url, params={"section": section})).status_code == 401
    csrf = await _authenticate(portal_browser, own)
    for section in ("keys", "settings", "credits", "invoices"):
        response = await portal_browser.get(url, params={"section": section})
        assert response.status_code == 200
        assert response.headers["cache-control"].startswith("private, no-store")
        assert "Cookie" in response.headers["vary"]
        assert raw_secret not in response.text and foreign_key.id not in response.text
        assert "Foreign Tenant Secret" not in response.text and "90000" not in response.text
        data = response.json()
        assert data["section"] == section and data["csrf"] == csrf
        if section == "keys":
            assert len(data["keys"]) == 1 and data["keys"][0]["name"] == "My production key"
            assert "key_hash" not in response.text and "webhook_secret" not in response.text
        elif section == "settings":
            assert data["paymentEmail"] == "owner@example.org"
        elif section == "credits":
            assert data["idempotencyKey"] and data["rows"][0]["amount"] == "1000.00"
        else:
            assert data["total"] == 1 and data["rows"][0]["amount"] == "1000.00"
    headers = {"Origin": get_settings().public_api_base_url.rstrip("/"), "Accept": "application/json"}
    denied = await portal_browser.post(
        "/cabinet/action", data=_form("f" * 64, "create_key", name="React key"), headers=headers,
    )
    assert denied.status_code == 403
    created = await portal_browser.post(
        "/cabinet/action", data=_form(csrf, "create_key", name="React key"), headers=headers,
    )
    assert created.status_code == 200 and created.json()["apiKey"].startswith("nrn_")
    assert created.headers["cache-control"].startswith("private, no-store")
    keys = await portal_browser.get(url, params={"section": "keys"})
    assert "React key" in keys.text and created.json()["apiKey"] not in keys.text


async def test_react_referral_projection_is_session_scoped(portal_browser, portal_accounts):
    own, other, *_ = portal_accounts
    url = "/cabinet/workspace-data?section=referrals"
    assert (await portal_browser.get(url)).status_code == 401
    await _authenticate(portal_browser, own)
    first = await portal_browser.get(url)
    assert first.status_code == 200 and first.json()["code"]
    assert first.json()["rows"] == [] and first.json()["invited"] == 0
    assert (await portal_browser.get(url)).json()["code"] == first.json()["code"]
    portal_browser.cookies.clear()
    await _authenticate(portal_browser, other)
    assert (await portal_browser.get(url)).json()["code"] != first.json()["code"]


async def test_react_playground_bootstrap_is_private_and_preserves_deep_link(portal_browser, portal_accounts):
    own, *_ = portal_accounts
    url = "/cabinet/workspace-data?section=playground&model=test&generation_id=abc"
    assert (await portal_browser.get(url)).status_code == 401
    csrf = await _authenticate(portal_browser, own)
    response = await portal_browser.get(url)
    assert response.status_code == 200 and response.headers["cache-control"].startswith("private, no-store")
    data = response.json()
    assert data["csrf"] == csrf and data["scope"] == own.id
    assert data["modelId"] == "test" and data["generationId"] == "abc"


async def test_classic_account_locale_persists_without_tenant_or_money_change(portal_browser, portal_accounts):
    own, *_ = portal_accounts
    await _authenticate(portal_browser, own)
    page = await portal_browser.get("/cabinet?section=settings&ui=classic&lang=en")
    assert page.status_code == 200 and '<html lang="en">' in page.text
    assert "Organization profile" in page.text and "Receipt email" in page.text
    assert "North Cloud" in page.text and "Foreign Tenant Secret" not in page.text
    assert "420.75 ₽" in page.text
    next_page = await portal_browser.get("/cabinet?section=settings&ui=classic")
    assert '<html lang="en">' in next_page.text
    russian = await portal_browser.get("/cabinet?section=settings&ui=classic&lang=ru")
    assert '<html lang="ru">' in russian.text and "Профиль организации" in russian.text
    assert "420.75 ₽" in russian.text


async def test_react_entry_keeps_explicit_language_and_private_session(portal_browser, portal_accounts, monkeypatch):
    from app.dashboard import react_ui

    own, *_ = portal_accounts
    monkeypatch.setattr(react_ui, "available", lambda: True)
    await _authenticate(portal_browser, own)
    reply = await portal_browser.get("/cabinet?section=settings&lang=en", follow_redirects=False)
    assert reply.status_code == 303
    assert reply.headers["location"] == "/cabinet-ui/?section=settings&lang=en"
    data = await portal_browser.get("/cabinet/workspace-data?section=settings")
    assert data.status_code == 200 and data.json()["company"] == "North Cloud"
    assert "Foreign Tenant Secret" not in data.text


@pytest.mark.parametrize(("language", "method_label"), [
    ("en", "International cards"), ("ru", "Зарубежные карты"),
])
async def test_invoice_locale_preserves_payment_contract(
    portal_browser, portal_accounts, db_session, language, method_label,
):
    own, *_ = portal_accounts
    invoice = PaymentInvoice(
        partner_id=own.id, provider="lava_top", idempotency_key="locale-usd-invoice",
        requested_rub=Decimal("1200.00"), status="active", accepted_assets="USD:CARD",
        invoice_url="https://app.lava.top/pay/locale-check",
        fx_snapshot={"lava_checkout_amount": "14.29"},
    )
    db_session.add(invoice)
    await db_session.commit()
    await _authenticate(portal_browser, own)
    route = f"/cabinet?section=invoices&ui=classic&status=active&lang={language}"
    page = await portal_browser.get(route)
    assert page.status_code == 200 and method_label in page.text
    assert "1 200.00 ₽" in page.text and "$14.29 USD" in page.text
    assert 'href="https://app.lava.top/pay/locale-check"' in page.text
    assert 'value="active" selected' in page.text
    topup = await portal_browser.get(f"/cabinet?section=credits&ui=classic&lang={language}")
    assert 'action="/cabinet/action"' in topup.text and 'name="action" value="create_invoice"' in topup.text
    assert 'name="requested_rub"' in topup.text
    workspace = await portal_browser.get(f"/cabinet/workspace-data?section=invoices&lang={language}")
    row = next(item for item in workspace.json()["rows"] if item["id"] == invoice.id)
    assert row["amount"] == "1200.00" and row["checkout"] == "$14.29 USD" and row["status"] == "active"
    assert row["url"] == "https://app.lava.top/pay/locale-check" and method_label in row["method"]


async def test_classic_keys_locale_preserves_tenant_actions_and_once_only_secret(
    portal_browser, portal_accounts, monkeypatch,
):
    from app.dashboard import react_ui

    monkeypatch.setattr(react_ui, "available", lambda: False)
    own, other, own_key, foreign_key, raw_secret = portal_accounts
    csrf = await _authenticate(portal_browser, own)
    route = "/cabinet?section=keys&ui=classic"
    for language, buttons in (
        ("ru", ("Название ключа", "Отозвать", "Не настроен")),
        ("en", ("Key name", "Revoke", "Not configured")),
    ):
        result = await portal_browser.get(route + "&lang=" + language)
        assert result.status_code == 200 and f'<html lang="{language}">' in result.text
        assert all(button in result.text for button in buttons)
        assert "no-store" in result.headers["cache-control"]
        assert 'method="post" action="/cabinet/action"' in result.text
        for action in ("create_key", "revoke_key", "set_webhook"):
            assert f'name="action" value="{action}"' in result.text
        assert own_key.id in result.text and csrf in result.text
        assert foreign_key.id not in result.text and raw_secret not in result.text
    result = await _post(portal_browser, csrf, "create_key", name="Classic English key")
    assert result.status_code == 200
    assert "API key created" in result.text and "no-store" in result.headers["cache-control"]
    minted = re.search(r'<code id="new-api-key">([^<]+)</code>', result.text).group(1)
    result = await portal_browser.get(route + "&notice=updated")
    assert "Changes saved" in result.text and minted not in result.text
    portal_browser.cookies.clear()
    await _authenticate(portal_browser, other)
    result = await portal_browser.get(route + "&lang=en")
    assert own_key.id not in result.text and foreign_key.id in result.text


async def test_request_history_locale_preserves_tenant_amount_and_result_route(
    portal_browser, portal_accounts, db_session, monkeypatch,
):
    from app.dashboard import react_ui

    own, other, *_ = portal_accounts
    monkeypatch.setattr(react_ui, "available", lambda: False)
    await _authenticate(portal_browser, own)
    own_generation = await db_session.scalar(select(Generation).where(Generation.partner_id == own.id))
    other_generation = await db_session.scalar(select(Generation).where(Generation.partner_id == other.id))
    own_generation.prompt = '<script>synthetic()</script>'
    await db_session.commit()
    base = "/cabinet?section=logs&ui=classic"
    ru = await portal_browser.get(f"{base}&lang=ru&generation={own_generation.id}")
    assert "Журнал запросов" in ru.text and "Завершено" in ru.text
    en = await portal_browser.get(f"{base}&lang=en&generation={own_generation.id}&status=completed")
    assert en.status_code == 200 and '<html lang="en">' in en.text
    assert "Request history" in en.text and ">Completed<" in en.text and "18.50 ₽" in en.text
    assert 'value="completed" selected' in en.text and other_generation.id not in en.text
    assert "&lt;script&gt;synthetic()&lt;/script&gt;" in en.text and own_generation.prompt not in en.text
    assert f"/cabinet?section=playground&amp;generation_id={own_generation.id}&amp;lang=en" in en.text
    foreign = await portal_browser.get(f"{base}&lang=en&generation={other_generation.id}&status=failed")
    assert "No requests match these filters." in foreign.text and other_generation.id not in foreign.text
    projection = await portal_browser.get(
        f"/cabinet/workspace-data?section=logs&lang=en&generation={own_generation.id}",
    )
    detail = projection.json()["detail"]
    assert detail["id"] == own_generation.id and detail["status"] == "completed" and detail["amount"] == "18.50"
    result = await portal_browser.get(
        f"/cabinet?section=playground&ui=classic&lang=en&generation_id={own_generation.id}",
    )
    assert result.status_code == 200 and "<h2>Result</h2>" in result.text
    assert "JSON response" in result.text


async def test_classic_playground_composer_labels_change_not_form_contract(
    portal_browser, portal_accounts, monkeypatch,
):
    from app.dashboard import react_ui

    own, *_ = portal_accounts
    monkeypatch.setattr(react_ui, "available", lambda: False)
    csrf = await _authenticate(portal_browser, own)
    route = "/cabinet?section=playground&ui=classic&lang="
    for lang, labels in (
        ("ru", ("Рассчитать стоимость", "Отправить платный запрос", "Опишите задачу")),
        ("en", ("Calculate estimate", "Send paid request", "Describe what to generate")),
    ):
        result = await portal_browser.get(route + lang)
        assert result.status_code == 200 and "no-store" in result.headers["cache-control"]
        assert all(label in result.text for label in labels)
        assert f'<meta name="playground-csrf" content="{csrf}">' in result.text
        assert '<textarea id="pg-prompt" rows="4" required' in result.text
        assert '<button type="submit" id="pg-run" class="button button-primary" disabled>' in result.text


async def test_overview_and_activity_locale_keep_account_usage_and_rubles(
    portal_browser, portal_accounts, monkeypatch,
):
    from app.dashboard import react_ui

    own, *_ = portal_accounts
    monkeypatch.setattr(react_ui, "available", lambda: False)
    await _authenticate(portal_browser, own)
    route = "/cabinet?ui=classic&section="
    ru = await portal_browser.get(route + "overview&lang=ru")
    en = await portal_browser.get(route + "overview&lang=en")
    assert ru.status_code == en.status_code == 200 and '<html lang="en">' in en.text
    assert "Обзор использования" in ru.text and "API overview" in en.text
    assert "18.50 ₽" in ru.text and "18.50 ₽" in en.text
    assert "gemini-own" in en.text and "foreign-model-hidden" not in en.text
    assert "/cabinet?section=activity&amp;lang=en" in en.text
    activity = await portal_browser.get(route + "activity&days=7")
    assert activity.status_code == 200 and "Usage by model" in activity.text
    assert 'days=7&amp;lang=en" aria-current=page>7 days' in activity.text
    assert "gemini-own" in activity.text and "foreign-model-hidden" not in activity.text
    assert "18.50 ₽" in activity.text and "800.00 ₽" not in activity.text
    assert "/cabinet/export/logs" in activity.text
    endpoint = "/cabinet/workspace-data?section=activity&days=7"
    en_json = (await portal_browser.get(endpoint + "&lang=en")).json()
    ru_json = (await portal_browser.get(endpoint + "&lang=ru")).json()
    assert en_json == ru_json
    assert en_json["usage"]["days"] == 7
    assert en_json["usage"]["spent"] == "18.50"
    assert en_json["usage"]["models"] == [{"model": "gemini-own", "requests": 1, "spent": "18.50"}]


async def test_referral_totals_and_filter_are_tenant_scoped(portal_browser, portal_accounts, db_session):
    from app.referrals.models import ReferralCommission

    own, other, *_ = portal_accounts
    for index, owner in enumerate((own, other)):
        db_session.add(ReferralCommission(
            referrer_partner_id=owner.id, referred_telegram_id="123", kind="api_topup",
            event_key=f"test-proof-{index}", source_id="private-invoice",
            base_amount_rub=Decimal("100"), rate=Decimal("0.07"), amount_rub=Decimal("7"),
        ))
    await db_session.commit()
    await _authenticate(portal_browser, own)
    url = "/cabinet/workspace-data?section=referrals"
    result = (await portal_browser.get(url)).json()
    assert result["totals"]["api_topup"] == {"events": 1, "base": "100.00", "amount": "7.00"}
    assert "private-invoice" not in str(result)
    assert (await portal_browser.get(url + "&type=development_order")).json()["rows"] == []
