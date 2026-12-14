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
    responses = {"model": GPT_63_ASTRA, "input": "fixture", "stream": True,
                 "tools": [function], "reasoning": {"effort": "low"}, "max_output_tokens": 128000}
    assert validate_request("responses", responses) == responses
    chat = {"model": GPT_63_ASTRA, "messages": [{"role": "user", "content": "fixture"}]}
    assert validate_request("chat/completions", chat) == chat
    assert validate_request("responses", {**responses, "stream": False})["stream"] is False
    assert "stream" not in validate_request("responses", {k: v for k, v in responses.items() if k != "stream"})
    for stream in (None, 1, "true"):
        with pytest.raises(ValueError, match="invalid_stream"):
            validate_request("responses", {**responses, "stream": stream})
    with pytest.raises(ValueError, match="astra_chat_nonstream_only"):
        validate_request("chat/completions", {**chat, "stream": True})
    with pytest.raises(ValueError, match="astra_use_max_completion_tokens"):
        validate_request("chat/completions", {**chat, "max_tokens": 128})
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
    monkeypatch.setattr("app.dashboard.playground._signed_in", AsyncMock(
        return_value=(SimpleNamespace(id="fixture-partner"), "fixture-session"),
    ))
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
    for path in ("/v1/models", "/api/v1/catalog/pricing", "/guide", "/docs", "/models", "/sitemap.xml"):
        response = await client.get(path)
        assert response.status_code == 200, path
        assert GPT_63_ASTRA not in response.text, path
    playground = "/cabinet/playground/catalog"
    assert (await client.get(playground)).json()["models"] == []
    model_path = f"/models/{GPT_63_ASTRA}"
    download = f"/docs?lang=en&model={GPT_63_ASTRA}&format=openapi"
    assert (await client.get(download)).status_code == 404
    assert (await client.get(model_path)).status_code == 404
    await db_session.refresh(model)
    model.has_successful_smoke = True  # Fixture only, no real provider call.
    await ensure_model_can_be_enabled(db_session, model)
    model.status = "production"
    await db_session.commit()
    public = await client.get(model_path)
    assert public.status_code == 200 and model_path in public.text
    assert 'rel="canonical"' in public.text and "application/ld+json" in public.text
    assert 'stream' in public.text and 'max_completion_tokens' in public.text
    assert model_path in (await client.get("/sitemap.xml")).text
    response = await client.get(download)
    assert response.status_code == 200 and "openapi.json" in response.headers["Content-Disposition"]
    api = response.json()
    assert set(api["paths"]) == {"/v1/responses", "/v1/chat/completions"}
    assert set(api["paths"]["/v1/responses"]["post"]["responses"]["200"]["content"]) == {
        "text/event-stream", "application/json",
    }
    assert api["paths"]["/v1/chat/completions"]["post"]["requestBody"]["content"]["application/json"][
        "example"
    ]["max_completion_tokens"] == 128
    offered, = (await client.get(playground)).json()["models"]
    assert offered["id"] == GPT_63_ASTRA and offered["protocols"] == ["chat/completions"]
    assert offered["default_protocol"] == "chat/completions"
    assert offered["controls"] == {"max_tokens": 128000, "chat_token_field": "max_completion_tokens"}
    opened = await client.get("/api/v1/catalog/pricing")
    assert opened.status_code == 200 and GPT_63_ASTRA in opened.text


@pytest.mark.parametrize("stream", [True, False])
async def test_gateway_settles_exact_tokens_and_replays_without_second_charge(client, db_session, monkeypatch, stream):
    fx = Decimal("84.50")
    monkeypatch.setattr(get_settings(), "rub_per_usdt", fx)
    calls = []
    omit_terminal_usage = False
    incomplete = False

    def handler(request):
        calls.append((request.url.path, json.loads(request.content)))
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(200, json={
                "id": "upstream-chat", "choices": [{"message": {"role": "assistant", "content": "OK"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
            })
        result = {
            "id": "fixture-upstream-id", "model": GPT_63_ASTRA, "status": "completed",
            "output": [{"type": "function_call", "name": "check_status", "arguments": "{}"}],
            "usage": {
                "input_tokens": 300000,
                "input_tokens_details": {"cached_tokens": 100000, "cache_write_tokens": 50000},
                "output_tokens": 1000, "output_tokens_details": {"reasoning_tokens": 600}, "total_tokens": 301000,
            },
        }
        final = dict(result)
        if omit_terminal_usage:
            final.pop("usage")
        if incomplete:
            final.update(status="incomplete", output=[], incomplete_details={"reason": "max_output_tokens"})
        if not stream:
            return httpx.Response(200, json=final)
        frames = [
            {"type": "response.function_call_arguments.delta", "delta": "{}", "usage": result["usage"]},
            {"type": f"response.{final['status']}", "response": final},
        ]
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text="".join(
            f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in frames
        ))

    prices = [
        (p.mode, p.resolution, p.billing_unit, p.price_rub, p.provider_cost_usdt)
        for p in gpt_63_astra.price_plan(fx)
    ]
    partner, headers, upstream = await setup(db_session, monkeypatch, handler, model=GPT_63_ASTRA, rates=prices)
    body = {
        "model": GPT_63_ASTRA, "input": "fixture", "service_tier": "priority", "max_output_tokens": 1000,
        "stream": stream, "tools": [{"type": "function", "name": "check_status"}],
    }
    try:
        blocked = await client.post("/v1/responses", json={**body, "stream": "false"}, headers=headers)
        assert blocked.status_code == 422
        assert blocked.headers["X-Validation-Error"] == "invalid_stream"
        assert not calls and await db_session.scalar(select(func.count()).select_from(Generation)) == 0
        result = await client.post("/v1/responses", json=body, headers=headers)
        assert result.status_code == 200, result.text
        monkeypatch.setattr(get_settings(), "rub_per_usdt", Decimal("99.50"))
        replay = await client.post("/v1/responses", json=body, headers=headers)
        if stream:
            assert result.headers["content-type"].startswith("text/event-stream")
            assert "response.function_call_arguments.delta" in result.text and "response.completed" in result.text
        else:
            assert result.json()["status"] == "completed"
        assert "check_status" in result.text and "fixture-upstream-id" not in result.text
        assert replay.status_code == 200 and result.text == replay.text
        assert calls == [("/v1/responses", body)]
        generation = await db_session.scalar(select(Generation))
        assert generation.actual_provider_cost_usdt == Decimal("1.77")
        assert generation.actual_charge_rub == Decimal("257.88")
        assert generation.rub_per_usdt_snapshot == fx
        assert generation.usage_snapshot["cache_write_tokens"] == 50000
        assert await db_session.scalar(select(func.count()).select_from(LedgerEntry)) == 1
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("999742.12")
        chat_body = {
            "model": GPT_63_ASTRA, "messages": [{"role": "user", "content": "fixture"}],
            "max_completion_tokens": 128,
        }
        chat_headers = {**headers, "Idempotency-Key": "astra-chat-fixture"}
        chat = await client.post("/v1/chat/completions", json=chat_body, headers=chat_headers)
        assert chat.status_code == 200 and chat.json()["usage"]["total_tokens"] == 8
        assert calls[-1] == ("/v1/chat/completions", chat_body)
        assert await db_session.scalar(select(func.count()).select_from(LedgerEntry)) == 2

        omit_terminal_usage = True
        bad_headers = {**headers, "Idempotency-Key": "astra-missing-usage-fixture"}
        bad = await client.post("/v1/responses", json=body, headers=bad_headers)
        if stream:
            assert "stream_interrupted" in bad.text and "response.completed" not in bad.text
        else:
            assert bad.status_code == 503 and "provider_response_invalid" in bad.text
        charged = await db_session.scalar(
            select(func.count()).select_from(Generation).where(Generation.actual_charge_rub > 0),
        )
        assert charged == 2

        incomplete, omit_terminal_usage = True, False
        cutoff_headers = {**headers, "Idempotency-Key": "astra-incomplete-fixture"}
        cutoff = await client.post("/v1/responses", json=body, headers=cutoff_headers)
        if stream:
            assert "response.incomplete" in cutoff.text and "max_output_tokens" in cutoff.text
            assert "stream_interrupted" not in cutoff.text
        else:
            assert cutoff.json()["status"] == "incomplete"
            assert cutoff.json()["incomplete_details"]["reason"] == "max_output_tokens"
        charged = await db_session.scalar(
            select(func.count()).select_from(Generation).where(Generation.actual_charge_rub > 0),
        )
        assert charged == 3
    finally:
        await upstream.aclose()
