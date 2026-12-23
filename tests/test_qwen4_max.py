"""Reviewed Qwen4-Max model, exact price and native vision contract."""
import json
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from test_native_inference import setup

from app.api.model_integration import model_document
from app.api.text_reference import PUBLIC_TEXT_MODELS
from app.catalog.sync import variants
from app.contracts.registry import MODELS, validate_request
from app.generations.models import Generation

MODEL = "qwen4-max"
COSTS = {
    "input_tokens": Decimal("0.9"),
    "output_tokens": Decimal("2.7"),
    "cached_input_tokens": Decimal("0.045"),
    "cache_write_tokens": Decimal("1.125"),
}
VISION = {
    "model": MODEL,
    "messages": [{"role": "user", "content": [
        {"type": "text", "text": "Describe the image"},
        {"type": "image_url", "image_url": {"url": "https://example.org/red.png"}},
    ]}],
    "max_tokens": 64,
    "enable_thinking": False,
    "response_format": {"type": "json_object"},
    "stream": False,
}


def test_qwen4_model_capabilities_and_vision():
    entry = MODELS[MODEL]
    assert entry["category"] == "chat"
    assert entry["endpoint"] == "/v1/chat/completions"
    assert PUBLIC_TEXT_MODELS[MODEL]["images"] is True
    assert PUBLIC_TEXT_MODELS[MODEL]["thinking"] == "switchable"
    assert PUBLIC_TEXT_MODELS[MODEL]["max_output_tokens"] == 131072
    assert {m: c for m, r, u, c in variants(entry) if (r, u) == ("default", "million_tokens")} == COSTS
    assert validate_request("chat/completions", VISION) == VISION
    assert "argolink" not in repr(model_document(MODEL, "Qwen4-Max", "https://example.org")).lower()


@pytest.mark.parametrize("protocol,field,key", [
    ("chat/completions", "messages", "max_tokens"),
    ("responses", "input", "max_output_tokens"),
    ("messages", "messages", "max_tokens"),
])
def test_qwen4_output_cap_and_unsupported_video(protocol, field, key):
    body = {"model": MODEL, field: [{"role": "user", "content": "hello"}], key: 131072}
    assert validate_request(protocol, body) == body
    with pytest.raises(ValueError, match=f"invalid_{key}"):
        validate_request(protocol, {**body, key: 131073})
    body[field] = [{"role": "user", "content": [{"type": "video_url", "video_url": {"url": "https://example.org/clip.mp4"}}]}]
    with pytest.raises(ValueError, match="video_input_unavailable"):
        validate_request(protocol, body)


def test_exact_markup_at_reviewed_fx():
    from app.catalog.qwen4_max import price_plan
    rows = {p.mode: (p.price_rub, p.provider_cost_usdt) for p in price_plan(Decimal("84.50"))}
    assert rows == {
        "input_tokens": (Decimal("98.87"), COSTS["input_tokens"]),
        "output_tokens": (Decimal("296.60"), COSTS["output_tokens"]),
        "cached_input_tokens": (Decimal("4.94"), COSTS["cached_input_tokens"]),
        "cache_write_tokens": (Decimal("123.58"), COSTS["cache_write_tokens"]),
    }


async def test_native_vision_actual_usage_and_idempotency(client, db_session, monkeypatch):
    from app.catalog.qwen4_max import price_plan
    calls = []
    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={
            "id": "upstream-private",
            "choices": [{"message": {"role": "assistant", "content": '{"color":"red"}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 132, "completion_tokens": 8, "total_tokens": 140},
        })
    rates = [(p.mode, p.resolution, p.billing_unit, p.price_rub, p.provider_cost_usdt)
             for p in price_plan(Decimal("84.50"))]
    partner, headers, upstream = await setup(db_session, monkeypatch, handler, model=MODEL, rates=rates)
    try:
        result = await client.post("/v1/chat/completions", headers=headers, json=VISION)
        assert result.status_code == 200
        assert result.json()["id"] != "upstream-private"
        assert calls == [VISION]
        generation = (await db_session.execute(select(Generation).where(Generation.model_slug == MODEL))).scalar_one()
        assert generation.actual_charge_rub == Decimal("0.02")
        assert generation.actual_provider_cost_usdt == Decimal("0.000140400000000000")
        replay = await client.post("/v1/chat/completions", headers=headers, json=VISION)
        assert replay.json() == result.json()
        assert calls == [VISION]
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("999999.98")
    finally:
        await upstream.aclose()


async def test_draft_registration_prices_and_activation_guard(db_session, monkeypatch):
    from app.catalog.margin_policy import minimum_partner_price
    from app.catalog.models import Model, PartnerPrice
    from app.catalog.qwen4_max import activate_draft, price_plan, register_draft
    from app.infrastructure.config import get_settings
    from app.providers.models import ProviderModelCapability

    fx, margin = get_settings().rub_per_usdt, Decimal("0.30")
    monkeypatch.setattr(get_settings(), "new_partner_min_gross_margin", margin)
    plan = price_plan(fx)
    model = await register_draft(db_session, plan, fx, margin)
    assert model.status == "draft" and model.has_successful_smoke is False
    assert (await register_draft(db_session, plan, fx, margin)).id == model.id
    prices = list(await db_session.scalars(select(PartnerPrice).where(PartnerPrice.model_id == model.id)))
    caps = list(await db_session.scalars(select(ProviderModelCapability).where(
        ProviderModelCapability.model_id == model.id)))
    assert {(p.mode, p.price_rub, p.new_partner_price_rub) for p in prices} == {
        (p.mode, p.price_rub, minimum_partner_price(p.price_rub, p.provider_cost_usdt, fx, margin))
        for p in plan
    }
    assert len(caps) == 4 and all(c.is_active for c in caps)
    with pytest.raises(ValueError, match="reviewed_qwen4_smoke_evidence_mismatch"):
        await activate_draft(db_session, plan, fx, margin, b"wrong")
    assert model.status == "draft"
    assert list(await db_session.scalars(select(Model))) == [model]


async def test_primary_502_final_client_disposition_lookup_by_exact_key(client, db_session, monkeypatch):
    from app.billing.models import LedgerEntry
    from app.providers.models import ProviderAttempt

    def upstream_failure(request):
        return httpx.Response(502, json={"error": {"message": "temporary"}})

    partner, headers, upstream = await setup(
        db_session, monkeypatch, upstream_failure, model="qwen3.8-max",
    )
    operation = "0123456789abcdef0123456789abcdef"
    headers = {**headers, "Idempotency-Key": operation}
    try:
        failure = await client.post("/v1/chat/completions", headers=headers, json={
            **VISION, "model": "qwen3.8-max",
        })
        assert failure.status_code == 503
        assert failure.json()["error"]["type"] == "provider_temporarily_unavailable"
        generation = (await db_session.execute(select(Generation))).scalar_one()
        assert generation.status == "failed" and generation.billing_status == "not_chargeable"
        assert generation.actual_charge_rub is None
        attempt = (await db_session.execute(select(ProviderAttempt))).scalar_one()
        assert attempt.status == "reconciliation_required" and attempt.cost_status == "unknown"
        lookup = await client.get("/api/v1/generations/by-client-request-id/" + operation, headers=headers)
        assert lookup.status_code == 200
        details = lookup.json()
        assert details["id"] == failure.json()["request_id"]
        assert details["idempotency_key"] == operation
        assert details["model_slug"] == "qwen3.8-max"
        assert details["status"] == "failed" and details["actual_charge_rub"] is None
        assert details["public_error_code"] == "provider_temporarily_unavailable"
        generation_id = generation.id
        missing = await client.get("/api/v1/generations/by-client-request-id/missing-operation", headers=headers)
        assert missing.status_code == 404
        assert list(await db_session.scalars(select(LedgerEntry).where(
            LedgerEntry.generation_id == generation_id,
            LedgerEntry.operation_type.in_(["generation_usage_charge", "generation_usage_adjustment",
                                            "generation_late_charge"]),
        ))) == []
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("1000000")
    finally:
        await upstream.aclose()
