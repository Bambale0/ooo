"""Card/PayPal payloads and immutable currency-specific credit validation."""
import json
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from app.infrastructure.config import get_settings
from app.payments.lava_top import LavaTopClient
from app.payments.service import create_or_resume_lava_invoice, sync_lava_provider_invoice
from tests.test_crypto_payments import _partner_with_api_key

pytestmark = pytest.mark.usefixtures("fixed_cbr_fx")


@pytest.mark.parametrize(
    ("method", "currency", "amount", "provider", "payment_method"),
    [
        ("lava_card", "RUB", Decimal("1500"), "SMART_GLOCAL", "CARD"),
        ("lava_paypal", "USD", Decimal("15.25"), "PAYPAL", None),
        ("lava_visa", "USD", Decimal("15.25"), "UNLIMIT", "CARD"),
    ],
)
async def test_checkout_contract(method, currency, amount, provider, payment_method):
    async def handler(request):
        body = json.loads(request.content, parse_float=Decimal)
        assert body["currency"] == currency and body["amount"] == amount
        assert body["paymentProvider"] == provider
        assert body.get("paymentMethod") == payment_method
        return httpx.Response(200, json={
            "id": str(uuid4()), "status": "NEW",
            "amountTotal": {"amount": str(amount), "currency": currency},
            "paymentUrl": "https://app.lava.top/pay/test",
        })

    async with httpx.AsyncClient(base_url="https://gate.lava.top", transport=httpx.MockTransport(handler)) as http:
        client = LavaTopClient(api_key="test-key", offer_id=str(uuid4()), base_url="https://gate.lava.top",
                               timeout_seconds=5, client=http)
        invoice = await client.create_checkout_invoice(method=method, amount=amount, buyer_email="buyer@example.org")
        assert invoice.currency == currency and Decimal(invoice.amount) == amount


async def test_paypal_snapshot_rejects_mismatch_and_credits_exact_rub_once(db_session, monkeypatch):
    from app.payments.lava_top import LavaTopInvoice

    partner, _ = await _partner_with_api_key(db_session, telegram_id="81472133")
    original_balance = partner.balance_rub
    monkeypatch.setattr(get_settings(), "lava_top_surcharge_rate", Decimal("0"))
    monkeypatch.setattr(get_settings(), "lava_top_paypal_enabled", True)
    calls = []

    class Provider:
        async def create_checkout_invoice(self, *, method, amount, buyer_email, payment_id):
            calls.append((method, amount, payment_id))
            return LavaTopInvoice(str(uuid4()), "active", str(amount), "USD",
                                  "https://app.lava.top/pay/test", None, buyer_email, payment_id)

    provider = Provider()
    invoice = await create_or_resume_lava_invoice(
        db_session, partner=partner, requested_rub=1500, idempotency_key="paypal-snapshot-test",
        buyer_email="buyer@example.org", client=provider, method="lava_paypal",
    )
    assert invoice.accepted_assets == "USD:PAYPAL"
    assert invoice.checkout_amount == Decimal("15.00")
    assert invoice.checkout_currency == "USD"
    assert invoice.amount_due_rub == Decimal("1500")
    assert len(calls) == 1

    async def changed_fx(db):
        return {"rate": Decimal("125"), "source": "manual", "automatic_at": None}

    monkeypatch.setattr("app.billing.fx.current_fx", changed_fx)
    replay = await create_or_resume_lava_invoice(
        db_session, partner=partner, requested_rub=1500, idempotency_key="paypal-snapshot-test",
        buyer_email="buyer@example.org", client=provider, method="lava_paypal",
    )
    assert replay.id == invoice.id and replay.checkout_amount == Decimal("15.00") and len(calls) == 1
    with pytest.raises(HTTPException) as conflict:
        await create_or_resume_lava_invoice(
            db_session, partner=partner, requested_rub=1500, idempotency_key="paypal-snapshot-test",
            buyer_email="buyer@example.org", client=provider, method="lava_top",
        )
    assert conflict.value.status_code == 409
    paid = LavaTopInvoice(invoice.provider_reference, "paid", "15.00", "USD", invoice.invoice_url,
                          None, "buyer@example.org", invoice.id)
    for invalid in [replace(paid, currency="RUB"), replace(paid, amount="14.99")]:
        with pytest.raises(HTTPException) as mismatch:
            await sync_lava_provider_invoice(db_session, provider_invoice=invalid, payment_id=invoice.id)
        assert mismatch.value.status_code == 409
    await sync_lava_provider_invoice(db_session, provider_invoice=paid, payment_id=invoice.id)
    await sync_lava_provider_invoice(db_session, provider_invoice=paid, payment_id=invoice.id)
    await db_session.refresh(partner)
    assert partner.balance_rub == original_balance + Decimal("1500")
    assert invoice.paid_asset == "USD" and invoice.paid_amount == Decimal("15.00")
    assert invoice.paid_usd_rate == Decimal("1")


@pytest.mark.parametrize(
    ("method", "flag", "currency", "assets", "due"),
    [
        ("lava_card", "lava_top_card_enabled", "RUB", "RUB:CARD", Decimal("1500")),
        ("lava_visa", "lava_top_visa_enabled", "USD", "USD:CARD", Decimal("15")),
        ("lava_paypal", "lava_top_paypal_enabled", "USD", "USD:PAYPAL", Decimal("15")),
    ],
)
async def test_public_invoice_selects_method_and_webhook_credits_once(
    client, db_session, monkeypatch, method, flag, currency, assets, due,
):
    from pydantic import SecretStr
    from sqlalchemy import func, select

    from app.billing.models import CoverageLedgerEntry, LedgerEntry
    from app.payments.lava_top import LavaTopInvoice
    from app.payments.models import PaymentInvoice

    settings = get_settings()
    monkeypatch.setattr(settings, "payment_provider", "crypto_pay")
    monkeypatch.setattr(settings, "lava_top_api_key", SecretStr("test-lava"))
    monkeypatch.setattr(settings, "lava_top_offer_id", str(uuid4()))
    monkeypatch.setattr(settings, "lava_top_webhook_secret", SecretStr("test-lava-webhook"))
    partner, token = await _partner_with_api_key(db_session, telegram_id="81472133")
    partner_id = partner.id

    class Provider:
        calls = 0
        invoice = None

        async def create_checkout_invoice(self, *, method, amount, buyer_email, payment_id):
            self.calls += 1
            self.invoice = LavaTopInvoice(
                str(uuid4()), "active", str(amount), currency, "https://app.lava.top/pay/test",
                None, buyer_email, payment_id,
            )
            return self.invoice

        async def get_invoice(self, invoice_id):
            assert invoice_id == self.invoice.invoice_id
            return self.invoice

    provider = Provider()
    monkeypatch.setattr("app.payments.router.get_lava_top_client", lambda: provider)
    headers = {"Authorization": f"Bearer {token}"}
    payload = {"requested_rub": 1500, "idempotency_key": "explicit-method-test",
               "buyer_email": "buyer@example.org", "payment_method": method}
    denied = await client.post("/api/v1/payments/invoices", headers=headers, json=payload)
    assert denied.status_code == 503 and provider.calls == 0
    assert await db_session.scalar(select(func.count()).select_from(PaymentInvoice)) == 0
    monkeypatch.setattr(settings, flag, True)
    created = await client.post("/api/v1/payments/invoices", headers=headers, json=payload)
    assert created.status_code == 202, created.text
    result = created.json()
    assert result["accepted_assets"] == assets and result["checkout_currency"] == currency
    assert Decimal(result["checkout_amount"]) == due
    repeated = await client.post("/api/v1/payments/invoices", headers=headers, json=payload)
    assert repeated.json()["id"] == result["id"] and provider.calls == 1
    provider.invoice = replace(provider.invoice, status="paid", currency="EUR")
    event = {"eventType": "payment.success", "contractId": provider.invoice.invoice_id}
    wh_headers = {"X-Api-Key": "test-lava-webhook"}
    bad = await client.post("/api/v1/payments/lava-top/webhook", json=event, headers=wh_headers)
    assert bad.status_code == 409
    assert (await db_session.get(PaymentInvoice, result["id"])).credited_at is None
    provider.invoice = replace(provider.invoice, currency=currency)
    unauth = await client.post("/api/v1/payments/lava-top/webhook", json=event, headers={"X-Api-Key": "wrong"})
    assert unauth.status_code == 401
    for _ in range(2):
        wh = await client.post("/api/v1/payments/lava-top/webhook", json=event, headers=wh_headers)
        assert wh.status_code == 200, wh.text
    row = await db_session.get(PaymentInvoice, result["id"])
    owner = await db_session.get(type(partner), partner_id)
    assert row.status == "credited" and row.paid_asset == currency and row.paid_amount == due
    assert owner.balance_rub == Decimal("1500")
    assert await db_session.scalar(select(func.count()).select_from(LedgerEntry)) == 1
    assert await db_session.scalar(select(func.count()).select_from(CoverageLedgerEntry)) == 1


@pytest.mark.parametrize("method", ["lava_visa", "lava_paypal"])
async def test_usd_checkout_fetches_original_rate_for_each_new_invoice(db_session, monkeypatch, method):
    from app.payments.lava_top import LavaTopInvoice

    partner, _ = await _partner_with_api_key(db_session, telegram_id="81472133")
    monkeypatch.setattr(get_settings(), "lava_top_surcharge_rate", Decimal("0"))
    requested_rates = []
    rate = Decimal("80")
    calls = []

    async def cbr(self, request):
        assert request.url.host == "www.cbr.ru"
        assert request.url.path == "/scripts/XML_daily.asp"
        requested_rates.append(rate)
        date = request.url.params["date_req"].replace("/", ".")
        xml = (
            f'<ValCurs Date="{date}"><Valute><CharCode>USD</CharCode>'
            f'<Nominal>1</Nominal><Value>{rate}</Value></Valute></ValCurs>'
        )
        return httpx.Response(200, content=xml.encode())

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", cbr)

    class Provider:
        async def create_checkout_invoice(self, *, method, amount, buyer_email, payment_id):
            calls.append(amount)
            return LavaTopInvoice(str(uuid4()), "active", str(amount), "USD",
                                  "https://app.lava.top/pay/test", None, buyer_email, payment_id)

    provider = Provider()

    async def create(key):
        return await create_or_resume_lava_invoice(
            db_session, partner=partner, requested_rub=1500, idempotency_key=key,
            buyer_email="buyer@example.org", client=provider, method=method,
        )

    first = await create("fresh-usd-1")
    assert first.checkout_amount == Decimal("18.75")
    assert first.fx_snapshot["lava_checkout_rub_per_usd"] == "80"
    assert first.fx_snapshot["lava_checkout_fx_source"] == "cbr"
    assert first.fx_snapshot["rate"] == str(get_settings().rub_per_usdt)
    assert first.fx_snapshot["lava_checkout_fx_effective_date"]
    assert first.fx_snapshot["lava_checkout_fx_fetched_at"]
    rate = Decimal("75")
    replay = await create("fresh-usd-1")
    assert replay.id == first.id and replay.checkout_amount == Decimal("18.75")
    second = await create("fresh-usd-2")
    assert second.checkout_amount == Decimal("20.00")
    assert requested_rates == [Decimal("80"), Decimal("75")]
    assert calls == [Decimal("18.75"), Decimal("20.00")]


@pytest.mark.parametrize("failure", ["timeout", "http", "invalid_xml", "invalid_rate", "future_date", "doctype"])
async def test_usd_checkout_failure_does_not_create_invoice(db_session, monkeypatch, failure):
    from sqlalchemy import func, select

    from app.payments.models import PaymentInvoice

    partner, _ = await _partner_with_api_key(db_session, telegram_id="81472133")

    async def unavailable(self, request):
        if failure == "timeout":
            raise httpx.ReadTimeout("timeout", request=request)
        if failure == "http":
            return httpx.Response(503)
        if failure == "invalid_xml":
            return httpx.Response(200, content=b"not xml")
        if failure == "doctype":
            return httpx.Response(200, content=b"<!DOCTYPE ValCurs [<!ENTITY x \"abc\">]><ValCurs>&x;</ValCurs>")
        date = request.url.params["date_req"].replace("/", ".")
        if failure == "future_date":
            date = "01.01.2099"
        value = "0" if failure == "invalid_rate" else "82,3692"
        return httpx.Response(200, content=(
            f'<ValCurs Date="{date}"><Valute><CharCode>USD</CharCode>'
            f'<Nominal>1</Nominal><Value>{value}</Value></Valute></ValCurs>'
        ).encode())

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", unavailable)

    class Provider:
        async def create_checkout_invoice(self, **kwargs):
            pytest.fail("No Lava POST without an official USD quote")

    with pytest.raises(HTTPException) as unavailable:
        await create_or_resume_lava_invoice(
            db_session, partner=partner, requested_rub=1500, idempotency_key="unavailable-usd",
            buyer_email="buyer@example.org", client=Provider(), method="lava_paypal",
        )
    assert unavailable.value.status_code == 503
    assert unavailable.value.detail == "payment_fx_unavailable"
    assert await db_session.scalar(select(func.count()).select_from(PaymentInvoice)) == 0
