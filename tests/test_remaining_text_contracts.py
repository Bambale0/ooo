from decimal import Decimal

import pytest

from app.api.model_integration import model_document
from app.catalog.sync import variants
from app.contracts.registry import MODELS, validate_request

MODELS_REVIEWED = (
    "claude-fable-5-2",
    "claude-haiku-5-5",
    "deepseek-v4-pro",
    "deepseek-v4.1-flash",
    "gemini-3.8-flash",
    "glm-5.3-flashx",
    "gpt-6-sol",
    "gpt-6.1-sol",
    "gpt-6.1-terra",
    "kimi-k3.1-pro",
    "kimi-k3.1-pro-highspeed",
)


@pytest.mark.parametrize("slug", MODELS_REVIEWED)
def test_remaining_text_model_contract_and_public_document(slug):
    entry = MODELS[slug]
    protocol = entry["endpoint"].removeprefix("/v1/")
    body = {"model": slug, "input": "Hello"} if protocol == "responses" else {
        "model": slug, "messages": [{"role": "user", "content": "Hello"}], "max_tokens": 64,
    }
    assert validate_request(protocol, body) == body
    doc = model_document(slug, slug, "https://api.example.test")
    assert doc.slug == slug and doc.examples
    price_rows = {(mode, res, unit): cost for mode, res, unit, cost in variants(entry)}
    assert price_rows["input_tokens", "default", "million_tokens"] > Decimal(0)
    assert price_rows["output_tokens", "default", "million_tokens"] > Decimal(0)
    if entry["procurement"].get("cache_write_per_million") == 0:
        assert price_rows["cache_write_tokens", "default", "million_tokens"] == Decimal(0)
    if "cache_write_per_million" not in entry["procurement"]:
        assert ("cache_write_tokens", "default", "million_tokens") not in price_rows
