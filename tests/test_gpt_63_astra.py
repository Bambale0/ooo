import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from test_native_inference import setup

from app.api.model_explorer import _rate
from app.api.model_integration import model_document
from app.billing.models import LedgerEntry
from app.catalog import gpt_63_astra
from app.catalog.models import Model, PartnerPrice
from app.catalog.router import ensure_model_can_be_enabled
from app.catalog.video_edit_pricing import retail_rate
from app.contracts.registry import GPT_63_ASTRA, MODELS, validate_request
from app.generations.models import Generation
from app.inference.accounting import MILLION, charges, token_usage
from app.inference.service import quote
from app.infrastructure.config import get_settings
from app.providers.models import ProviderModelCapability


def test_native_astra_routes_preserve_function_tools_and_deny_unpriced_inputs():
    function = {"type": "function", "name": "check_status", "parameters": {"type": "object"}}
    responses = {"model": GPT_63_ASTRA, "input": "fixture",
                 "tools": [function], "reasoning": {"effort": "low"}, "max_output_tokens": 128000}
    assert validate_request("responses", responses) == responses
    chat = {"model": GPT_63_ASTRA, "messages": [{"role": "user", "content": "fixture"}]}
    assert validate_request("chat/completions", chat) == chat
    with pytest.raises(ValueError, match="tools_require_responses"):
        validate_request("chat/completions", {**chat, "tools": [function]})
    with pytest.raises(ValueError, match="unsupported_tool_type"):
        validate_request("responses", {**responses, "tools": [{"type": "web_search"}]})
    for key, value, error in [
        ("service_tier", "auto", "unsupported_service_tier"),
        ("reasoning", {"effort": "none"}, "unsupported_reasoning_effort"),
        ("max_output_tokens", 128001, "invalid_max_output_tokens"),
        ("background", True, "background_unavailable"),
        ("conversation", "shared-provider-resource", "unscoped_provider_resource"),
        ("tool_choice", {"type": "web_search"}, "unsupported_tool_type"),
        ("input", [{"type": "input_video"}], "video_input_unavailable"),
    ]:
        with pytest.raises(ValueError, match=error):
            validate_request("responses", {**responses, key: value})
    with pytest.raises(ValueError, match="model_protocol_mismatch"):
        validate_request("messages", chat)
    assert {protocol for protocol, _ in model_document(GPT_63_ASTRA, "GPT-6.3 Astra",
                                                       "https://example.test").examples} == {
        "responses", "chat/completions",
    }


def test_public_and_effective_gross_margin_hold_at_current_fx():
    prices = gpt_63_astra.price_plan(Decimal("84.50"))
    assert {price.mode: price.price_rub for price in prices} == {
        "input_tokens": Decimal("291.38"), "output_tokens": Decimal("1456.90"),
        "cached_input_tokens": Decimal("14.57"), "cache_write_tokens": Decimal("364.23"),
    }
    for price in prices:
        fx = Decimal("90.00")
        client_price = retail_rate(GPT_63_ASTRA, price, fx)
        assert _rate(GPT_63_ASTRA, price, fx) == client_price
        assert _rate(GPT_63_ASTRA, price, None) is None
        assert price.provider_cost_usdt * fx <= client_price * Decimal("0.58")
        assert client_price - Decimal("0.01") < price.provider_cost_usdt * fx / Decimal("0.58")
    assert retail_rate(GPT_63_ASTRA, SimpleNamespace(
        price_rub=Decimal("900"), provider_cost_usdt=Decimal("2"),
    ), Decimal("90")) == Decimal("900.00")


def test_priority_and_long_context_stack_using_actual_usage_buckets():
    fx = Decimal("84.50")
    prices = gpt_63_astra.price_plan(fx)
    body = {"model": GPT_63_ASTRA, "input": "synthetic", "service_tier": "priority"}
    rates, _, _ = quote("responses", body, prices, fx=fx)
    usage = {
        "input_tokens": 300000, "input_tokens_details": {"cached_tokens": 100000, "cache_write_tokens": 50000},
        "output_tokens": 1000, "output_tokens_details": {"reasoning_tokens": 600}, "total_tokens": 301000,
    }
    units = token_usage("responses", usage)
    assert units == {
        "input_tokens": 150000, "cached_input_tokens": 100000, "cache_write_tokens": 50000,
        "output_tokens": 1000,
    }
    retail, cost = charges(
        rates, units, divisor=MILLION, long_context=MODELS[GPT_63_ASTRA]["long_context"], round_charge_up=True,
    )
    assert cost == Decimal("1.77")
    assert cost * fx <= retail * Decimal("0.58")


@pytest.mark.asyncio
async def test_supplier_price_drift_blocks_staging(monkeypatch):
    procurement = MODELS[GPT_63_ASTRA]["procurement"]
    stale = dict(procurement, output_per_million=20)
    response = SimpleNamespace(raise_for_status=lambda: None, text=(
        '{"revision":"fixture","items":[{"id":"gpt-6.3-astra","category":"chat","endpoint":"/v1/responses",'
        '"pricing":{"effective":{'
        + ",".join(f'"{key}":"{value}"' if isinstance(value, str) else f'"{key}":{value}'
                   for key, value in stale.items()) + '}}}]}'
    ))
    client = SimpleNamespace(get=AsyncMock(return_value=response))
    monkeypatch.setattr(gpt_63_astra, "get_provider_http_client", lambda _: client)
    with pytest.raises(ValueError, match="astra_supplier_tariff_changed"):
        await gpt_63_astra.verify_supplier_catalog()
    client.get.assert_awaited_once()


async def test_staging_is_idempotent_and_cannot_attest_smoke(client, db_session, monkeypatch):
    fx = Decimal("84.50")
    monkeypatch.setattr(gpt_63_astra, "verify_supplier_catalog", AsyncMock(return_value="fixture"))
    monkeypatch.setattr(gpt_63_astra, "current_fx", AsyncMock(return_value={"rate": fx}))
    monkeypatch.setattr(get_settings(), "rub_per_usdt", fx)
    dry = await gpt_63_astra.stage(db_session)
    assert dry["applied"] is False
    assert await db_session.scalar(select(func.count()).select_from(Model)) == 0
    applied = await gpt_63_astra.stage(db_session, apply=True)
    again = await gpt_63_astra.stage(db_session, apply=True)
    assert applied == again and again["smoke_confirmed"] is False
    model = await db_session.scalar(select(Model).where(Model.slug == GPT_63_ASTRA))
    assert model.status == "draft" and model.has_successful_smoke is False
    assert await db_session.scalar(select(func.count()).select_from(PartnerPrice)) == 4
    assert await db_session.scalar(select(func.count()).select_from(ProviderModelCapability)) == 4
    with pytest.raises(HTTPException, match="smoke_gate_missing"):
        await ensure_model_can_be_enabled(db_session, model)
    for path in ("/v1/models", "/api/v1/catalog/pricing", "/guide", "/docs", "/models"):
        response = await client.get(path)
        assert response.status_code == 200, path
        assert GPT_63_ASTRA not in response.text, path
    assert (await client.get(f"/models/{GPT_63_ASTRA}")).status_code == 404


async def test_gateway_settles_exact_tokens_and_replays_without_second_charge(client, db_session, monkeypatch):
    fx = Decimal("84.50")
    monkeypatch.setattr(get_settings(), "rub_per_usdt", fx)
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={
            "id": "fixture-upstream-id", "model": GPT_63_ASTRA, "status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}],
            "usage": {
                "input_tokens": 300000,
                "input_tokens_details": {"cached_tokens": 100000, "cache_write_tokens": 50000},
                "output_tokens": 1000, "output_tokens_details": {"reasoning_tokens": 600}, "total_tokens": 301000,
            },
        })

    prices = [
        (p.mode, p.resolution, p.billing_unit, p.price_rub, p.provider_cost_usdt)
        for p in gpt_63_astra.price_plan(fx)
    ]
    partner, headers, upstream = await setup(db_session, monkeypatch, handler, model=GPT_63_ASTRA, rates=prices)
    body = {"model": GPT_63_ASTRA, "input": "fixture", "service_tier": "priority", "max_output_tokens": 1000}
    try:
        result = await client.post("/v1/responses", json=body, headers=headers)
        assert result.status_code == 200, result.text
        monkeypatch.setattr(get_settings(), "rub_per_usdt", Decimal("99.50"))
        replay = await client.post("/v1/responses", json=body, headers=headers)
        assert replay.status_code == 200 and result.json() == replay.json()
        assert calls == [body]
        generation = await db_session.scalar(select(Generation))
        assert generation.actual_provider_cost_usdt == Decimal("1.77")
        assert generation.actual_charge_rub == Decimal("257.88")
        assert generation.rub_per_usdt_snapshot == fx
        assert generation.usage_snapshot["cache_write_tokens"] == 50000
        assert await db_session.scalar(select(func.count()).select_from(LedgerEntry)) == 1
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("999742.12")
    finally:
        await upstream.aclose()
