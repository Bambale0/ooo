from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select
from test_native_inference import setup

from app.billing.models import LedgerEntry
from app.catalog.priority_20261203 import price_plan
from app.catalog.sync import variants
from app.contracts.registry import MODELS, validate_request
from app.generations.models import Generation
from app.inference.accounting import MILLION, charges, token_usage
from app.inference.service import quote
from app.infrastructure.config import get_settings


def prices(model):
    return [
        SimpleNamespace(**row.model_dump())
        for row in price_plan(Decimal("100")) if row.model_slug == model
    ]


def test_responses_does_not_double_count_cached_or_reasoning_tokens():
    usage = token_usage("responses", {
        "input_tokens": 12000, "input_tokens_details": {"cached_tokens": 4000},
        "output_tokens": 1500, "output_tokens_details": {"reasoning_tokens": 500},
        "total_tokens": 13500,
    })
    assert usage == {"input_tokens": 8000, "cached_input_tokens": 4000,
                     "cache_write_tokens": 0, "output_tokens": 1500}
    model = "gpt-6.2-sol"
    rates, _, _ = quote("responses", {"model": model, "input": "Hi"}, prices(model), fx=Decimal("100"))
    assert charges(rates, usage, divisor=MILLION) == (Decimal("1.02"), Decimal("0.00785"))


@pytest.mark.parametrize("tier,scale", [("default", 1), ("priority", 2)])
@pytest.mark.parametrize("total", [272000, 272001])
def test_gpt_context_threshold_and_fast_compose_from_actual_usage(tier, scale, total):
    model = "gpt-6.2-sol"
    rates, reserve, _ = quote("responses", {"model": model, "input": "Hi", "service_tier": tier},
                              prices(model), fx=Decimal("100"))
    policy = MODELS[model]["long_context"]
    usage = {"input_tokens": total - 1000, "cached_input_tokens": 1000,
             "cache_write_tokens": 0, "output_tokens": 1000}
    input_factor = 2 if total > 272000 else 1
    output_factor = Decimal("1.5") if total > 272000 else Decimal(1)
    expected = ((Decimal(total - 1000) * Decimal(".5") + Decimal(1000) * Decimal(".025"))
                * input_factor + Decimal(1000) * Decimal("2.5") * output_factor) * scale / MILLION
    _, cost = charges(rates, usage, divisor=MILLION, long_context=policy)
    assert cost == expected
    assert charges(rates, reserve, divisor=MILLION, long_context=policy, reserve=True)[1] > charges(
        rates, reserve, divisor=MILLION
    )[1]


def test_claude_separate_5m_and_1h_cache_creation_is_not_double_counted():
    model = "claude-opus-5-5"
    body = {"model": model, "messages": [{"role": "user", "content": [
        {"type": "text", "text": "Hi", "cache_control": {"type": "ephemeral", "ttl": "1h"}}
    ]}], "max_tokens": 1000}
    rates, _, _ = quote("messages", body, prices(model), fx=Decimal("100"))
    usage = token_usage("messages", {"input_tokens": 1000, "cache_read_input_tokens": 2000,
        "cache_creation_input_tokens": 4000, "cache_creation": {"ephemeral_1h_input_tokens": 3000},
        "output_tokens": 500})
    assert usage == {"input_tokens": 1000, "cached_input_tokens": 2000, "cache_write_tokens": 1000,
                     "cache_write_1h_tokens": 3000, "output_tokens": 500}
    _, cost = charges(rates, usage, divisor=MILLION)
    assert cost == Decimal(".01519")
    assert rates["cache_write_1h_tokens"]["cost"] == "2.8"
    assert ("cache_write_1h_tokens", "default", "million_tokens", Decimal("2.8")) in list(variants(MODELS[model]))


def test_unadvertised_cache_write_fails_closed_and_zero_bucket_is_safe():
    model = "gemini-4-neon"
    body = {"model": model, "contents": [{"role": "user", "parts": [{"text": "Hi"}]}]}
    protocol = "gemini/generateContent"
    assert validate_request(protocol, body) == body
    for legacy in ("chat/completions", "messages", "responses"):
        with pytest.raises(ValueError, match="model_protocol_mismatch"):
            validate_request(legacy, {"model": model, "messages": [], "input": "Hi", "max_tokens": 100})
    rates, _, _ = quote(protocol, body, prices(model), fx=Decimal("100"))
    assert "cache_write_tokens" not in rates
    units = token_usage(protocol, {"promptTokenCount": 10000, "candidatesTokenCount": 1000,
                                   "cachedContentTokenCount": 5000, "totalTokenCount": 11000})
    assert charges(rates, units, divisor=MILLION)[1] == Decimal(".009225")
    with pytest.raises(ValueError, match="unpriced_usage_dimension"):
        charges(rates, {**units, "cache_write_tokens": 1}, divisor=MILLION)


@pytest.mark.parametrize("protocol,input_key,output_key,details_key", [
    ("responses", "input_tokens", "output_tokens", "input_tokens_details"),
    ("chat/completions", "prompt_tokens", "completion_tokens", "prompt_tokens_details"),
])
def test_nested_cache_write_does_not_double_bill_input(protocol, input_key, output_key, details_key):
    raw = {
        input_key: 10000, output_key: 500, "total_tokens": 10500,
        details_key: {"cached_tokens": 3000, "cache_write_tokens": 2000},
    }
    assert token_usage(protocol, raw) == {
        "input_tokens": 5000, "cached_input_tokens": 3000,
        "cache_write_tokens": 2000, "output_tokens": 500,
    }
    raw[details_key]["cache_write_tokens"] = 8000
    with pytest.raises(ValueError, match="invalid_usage"):
        token_usage(protocol, raw)


@pytest.mark.parametrize("model,expected_cost,expected_charge", [
    ("claude-opus-5-5", Decimal(".01519"), Decimal("1.97")),
    ("claude-sonnet-5-5", Decimal(".007595"), Decimal(".99")),
    ("grok-4.7", Decimal(".000639"), Decimal(".08")),
])
async def test_priority_text_gateway_settlement_and_replay(
    client, db_session, monkeypatch, model, expected_cost, expected_charge,
):
    monkeypatch.setattr(get_settings(), "rub_per_usdt", Decimal("100"))
    requests = []
    if model.startswith("claude"):
        protocol = "messages"
        body = {"model": model, "max_tokens": 1000, "messages": [
            {"role": "user", "content": [{"type": "text", "text": "Hi",
             "cache_control": {"type": "ephemeral", "ttl": "1h"}}]}
        ]}
        payload = {"content": [{"type": "text", "text": "OK"}], "usage": {
            "input_tokens": 1000, "cache_read_input_tokens": 2000,
            "cache_creation_input_tokens": 4000, "cache_creation": {"ephemeral_1h_input_tokens": 3000},
            "output_tokens": 500,
        }}
    else:
        protocol = "responses"
        body = {"model": model, "input": "Hi", "max_output_tokens": 1000}
        payload = {"output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}],
                   "usage": {"input_tokens": 3312, "input_tokens_details": {"cached_tokens": 3200},
                             "output_tokens": 51, "total_tokens": 3363}}

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=payload)

    rows = [(p.mode, p.resolution, p.billing_unit, p.price_rub, p.provider_cost_usdt) for p in prices(model)]
    partner, headers, upstream = await setup(db_session, monkeypatch, handler, model=model, rates=rows)
    try:
        response = await client.post(f"/v1/{protocol}", headers=headers, json=body)
        assert response.status_code == 200, response.text
        replay = await client.post(f"/v1/{protocol}", headers=headers, json=body)
        assert replay.status_code == 200 and replay.content == response.content
        generation = await db_session.scalar(select(Generation))
        assert generation.status == "completed"
        assert generation.actual_provider_cost_usdt == expected_cost
        assert generation.actual_charge_rub == expected_charge
        assert len(requests) == 1
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("1000000") - expected_charge
        assert len((await db_session.scalars(select(LedgerEntry))).all()) == 1
    finally:
        await upstream.aclose()
