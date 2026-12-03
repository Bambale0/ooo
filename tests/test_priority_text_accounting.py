from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.catalog.priority_20261203 import price_plan
from app.catalog.sync import variants
from app.contracts.registry import MODELS, validate_request
from app.inference.accounting import MILLION, charges, token_usage
from app.inference.service import quote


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
    body = {"model": model, "messages": [{"role": "user", "content": "Hi"}]}
    assert validate_request("chat/completions", body) == body
    with pytest.raises(ValueError, match="model_protocol_mismatch"):
        validate_request("messages", {**body, "max_tokens": 100})
    rates, _, _ = quote("chat/completions", body, prices(model), fx=Decimal("100"))
    assert "cache_write_tokens" not in rates
    units = token_usage("chat/completions", {"prompt_tokens": 10000, "completion_tokens": 1000,
                        "prompt_tokens_details": {"cached_tokens": 5000}})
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
