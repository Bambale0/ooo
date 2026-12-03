"""Regression coverage for live-reviewed December text contracts (not activation)."""

from decimal import Decimal

import pytest

from app.catalog.sync import variants
from app.contracts.registry import MODELS, TEXT_PROTOCOLS, contract, validate_request


@pytest.mark.parametrize(
    "model,protocol,input_rate,output_rate,cached_rate,write_rate",
    [
        ("gpt-6-astra", "responses", "2.3", "11.5", "0.23", "2.875"),
        ("gpt-5.6-terra", "responses", "0.46", "2.76", "0.046", "0.575"),
        ("gpt-5.6-sol", "responses", "0.92", "4.6", "0.092", "1.15"),
        ("claude-opus-5", "messages", "1.75", "8.75", "0.175", "2.1875"),
        ("claude-fable-5-1", "messages", "3.5", "17.5", "0.0875", "4.375"),
        ("claude-fable-5", "messages", "3.5", "17.5", "0.35", "4.375"),
        ("claude-opus-4-8", "messages", "1.75", "8.75", "0.175", "2.1875"),
        ("claude-sonnet-5", "messages", "0.7", "3.5", "0.07", "0.875"),
        ("glm-5.1", "chat/completions", "0.84", "2.64", "0.156", "0"),
        ("glm-5.2", "chat/completions", "0.84", "2.64", "0.156", "0"),
        ("glm-5.3", "chat/completions", "0.84", "2.64", "0.156", "0"),
        ("kimi-k2.6", "chat/completions", "0.57", "2.4", "0.096", "0"),
        ("kimi-k2.7-code", "chat/completions", "0.57", "2.4", "0.114", "0"),
        ("kimi-k3", "chat/completions", "1.8", "9", "0.18", "0"),
    ],
)
def test_reviewed_native_contract_and_procurement(
    model, protocol, input_rate, output_rate, cached_rate, write_rate,
):
    entry = contract(model, protocol)
    assert entry["endpoint"] == f"/v1/{protocol}"
    assert entry["source_revision"] == "e227250750c791d1"
    assert entry["explicit_token_rates"] is True
    rates = {mode: cost for mode, _, _, cost in variants(entry)}
    expected = {
        "input_tokens": Decimal(input_rate),
        "output_tokens": Decimal(output_rate),
        "cached_input_tokens": Decimal(cached_rate),
        "cache_write_tokens": Decimal(write_rate),
    }
    if protocol == "messages":
        expected["cache_write_1h_tokens"] = Decimal(input_rate) * 2
    assert rates == expected
    body = {"model": model, "max_tokens": 128}
    if protocol == "responses":
        body["input"] = "Hello"
    else:
        body["messages"] = [{"role": "user", "content": "Hello"}]
    assert validate_request(protocol, body) == body
    for other in TEXT_PROTOCOLS - {protocol}:
        with pytest.raises(ValueError, match="model_protocol_mismatch"):
            contract(model, other)


@pytest.mark.parametrize("model", ["gpt-6-astra", "gpt-5.6-terra", "gpt-5.6-sol"])
def test_reviewed_gpt_fast_and_long_context_policy(model):
    assert MODELS[model]["fast_multiplier"] == 2
    assert MODELS[model]["long_context"] == {
        "threshold": 272000,
        "input_multiplier": 2,
        "output_multiplier": Decimal("1.5"),
    }


@pytest.mark.parametrize(
    "model",
    ["claude-opus-5", "claude-fable-5-1", "claude-fable-5", "claude-opus-4-8", "claude-sonnet-5"],
)
def test_claude_ttl_reviewed_after_live_reconciliation(model):
    assert not MODELS[model].get("publication_blocker")
    assert MODELS[model]["cache_write_1h_multiplier"] == 2
