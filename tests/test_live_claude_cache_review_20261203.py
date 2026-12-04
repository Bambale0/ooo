"""Live ArgoLink cache-creation and read usage, reconciled per request on 2026-12-03."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.catalog.sync import variants
from app.contracts.registry import MODELS
from app.inference.accounting import MILLION, charges, token_usage
from app.inference.service import quote


@pytest.mark.parametrize(
    "model,inputs,cached,written,hourly,outputs,actual",
    [
        ("claude-opus-5", 13, 0, 14102,
         0, 4, "0.030905875"),
        ("claude-fable-5", 13, 0, 14101,
         0, 2, "0.061772375"),
        ("claude-fable-5-1", 15, 0, 14101,
         0, 2, "0.061779375"),
        ("claude-opus-5", 13, 0, 0,
         14103, 23, "0.049584500"),
        ("claude-fable-5", 13, 0, 0,
         14101, 2, "0.098787500"),
        ("claude-fable-5-1", 15, 0, 0,
         14103, 2, "0.098808500"),
        ("claude-opus-5", 13, 14103, 0,
         0, 4, "0.002525775"),
        ("claude-fable-5", 13, 14101, 0,
         0, 2, "0.005015850"),
        ("claude-fable-5-1", 15, 14103, 0,
         0, 2, "0.0013215125"),
        ("claude-fable-5-2", 15, 0, 14103,
         0, 2, "0.0494305"),
        ("claude-opus-4-8", 13, 0, 14102,
         0, 4, "0.030905875"),
        ("claude-fable-5-2", 15, 0, 0,
         14104, 2, "0.0790524"),
        ("claude-opus-4-8", 13, 0, 0,
         14101, 6, "0.049428750"),
        ("claude-fable-5-2", 15, 14104, 0,
         0, 2, "0.00105728"),
        ("claude-opus-4-8", 13, 14101, 0,
         0, 6, "0.002542925"),
        ("claude-sonnet-5", 13, 0, 14098,
         0, 4, "0.01235885"),
        ("claude-sonnet-5", 13, 0, 0,
         14101, 4, "0.01976450"),
        ("claude-sonnet-5", 13, 14101, 0,
         0, 4, "0.00101017"),
        ("claude-haiku-5-5", 13, 0, 14103,
         0, 6, "0.0006185113"),
        ("claude-haiku-5-5", 13, 0, 0,
         14102, 6, "0.0009886450"),
        ("claude-haiku-5-5", 13, 14102, 0,
         0, 6, "0.0000508620"),
    ],
)
def test_live_cache_usage_settles_at_verified_procurement(
    model, inputs, cached, written, hourly, outputs, actual,
):
    entry = MODELS[model]
    assert not entry.get("publication_blocker")
    assert entry["cache_write_1h_multiplier"] == 2
    prices = [
        SimpleNamespace(mode=mode, resolution=tier, billing_unit=unit, provider_cost_usdt=cost,
                        price_rub=cost * Decimal("200"))
        for mode, tier, unit, cost in variants(entry)
    ]
    body = {
        "model": model,
        "max_tokens": 128,
        "system": [{"type": "text", "text": "Cache", "cache_control": {
            "type": "ephemeral", "ttl": "1h" if hourly or cached else "5m",
        }}],
        "messages": [{"role": "user", "content": "Hello"}],
    }
    rates, _, _ = quote("messages", body, prices, fx=Decimal("100"))
    usage = token_usage("messages", {
        "input_tokens": inputs, "output_tokens": outputs,
        "cache_read_input_tokens": cached,
        "cache_creation_input_tokens": written + hourly,
        "cache_creation": {"ephemeral_1h_input_tokens": hourly, "ephemeral_5m_input_tokens": written},
    })
    _, calculated = charges(rates, usage, divisor=MILLION, long_context=entry.get("long_context"))
    # The supplier rounds its model-level monetary statistic; allow only its observed precision.
    assert abs(calculated - Decimal(actual)) <= Decimal("0.0000000001")
