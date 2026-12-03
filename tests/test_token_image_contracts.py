from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.catalog.sync import variants
from app.contracts.registry import MODELS, validate_request
from app.contracts.token_image import token_image_usage
from app.inference.accounting import MILLION, charges
from app.inference.service import quote

MODEL = "gpt-image-2.6-sunburst-token"
BODY = {"model": MODEL, "prompt": "A blue cup", "size": "1024x1024",
        "quality": "low", "n": 1, "response_format": "b64_json"}
USAGE = {
    "input_tokens": 16, "input_tokens_details": {"image_tokens": 0, "text_tokens": 16},
    "output_tokens": 824, "output_tokens_details": {"image_tokens": 824, "text_tokens": 0},
    "total_tokens": 840,
}


def test_observed_image_token_usage_prices_exactly():
    assert validate_request("images/generations", BODY) == BODY
    prices = [
        SimpleNamespace(mode=mode, resolution=tier, billing_unit=unit, provider_cost_usdt=cost,
                        price_rub=cost * Decimal("200"))
        for mode, tier, unit, cost in variants(MODELS[MODEL])
    ]
    rates, reserve, _ = quote("images/generations", BODY, prices, fx=Decimal("100"))
    assert set(rates) == {"input_tokens", "cached_input_tokens", "image_input_tokens", "image_output_tokens"}
    assert charges(rates, token_image_usage(USAGE), divisor=MILLION)[1] == Decimal("0.01736")
    assert charges(rates, reserve, divisor=MILLION)[1] > Decimal("0.01736")


@pytest.mark.parametrize("invalid", [
    {"total_tokens": 841},
    {"input_tokens_details": {"text_tokens": 16, "image_tokens": 0, "cached_tokens": 17}},
    {"output_tokens_details": {"text_tokens": 824, "image_tokens": 0}},
    {"output_tokens": True},
    {"input_tokens_details": {}},
])
def test_reject_incomplete_or_unpriced_token_usage(invalid):
    with pytest.raises(ValueError):
        token_image_usage({**USAGE, **invalid})


@pytest.mark.parametrize("invalid", [
    {"n": True}, {"n": 2}, {"size": "2048x2048"}, {"quality": "high"},
    {"images": [{"image_url": "https://example.org/ref.png"}]},
    {"response_format": "url"},
])
def test_token_image_initial_contract_fails_closed(invalid):
    with pytest.raises(ValueError):
        validate_request("images/generations", {**BODY, **invalid})


def test_edits_and_unverified_publication_are_blocked():
    with pytest.raises(ValueError, match="model_protocol_mismatch"):
        validate_request("images/edits", BODY)
    for model in (
        "gpt-image-2.5-flare-azure", "gpt-image-2.5-sunburst-azure",
        "gpt-image-2.6-flare-token", MODEL,
    ):
        assert MODELS[model]["publication_blocker"]
