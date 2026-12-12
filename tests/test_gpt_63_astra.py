from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.api.model_explorer import _rate
from app.api.model_integration import model_document
from app.catalog import gpt_63_astra
from app.catalog.video_edit_pricing import retail_rate
from app.contracts.registry import GPT_63_ASTRA, MODELS, validate_request
from app.inference.accounting import MILLION, charges, token_usage
from app.inference.service import quote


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
