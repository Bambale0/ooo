import base64
import io
from decimal import Decimal
from types import SimpleNamespace

import pytest
from PIL import Image

from app.contracts.registry import MODELS
from app.inference.accounting import MILLION, charges
from app.inference.service import quote


def image_data():
    raw = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(raw, format="JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(raw.getvalue()).decode()


def prices(model):
    procurement = MODELS[model]["procurement"]
    return [
        SimpleNamespace(
            mode=mode,
            resolution="default",
            billing_unit="million_tokens",
            price_rub=Decimal(str(procurement[key])) * 200,
            provider_cost_usdt=Decimal(str(procurement[key])),
        )
        for mode, key in [
            ("input_tokens", "input_per_million"),
            ("cached_input_tokens", "cached_input_per_million"),
            ("cache_write_tokens", "cache_write_per_million"),
            ("output_tokens", "output_per_million"),
        ]
        if key in procurement
    ]


def body(model, protocol, count=1, url=None):
    url = image_data() if url is None else url
    if protocol == "responses":
        content = [{"type": "input_text", "text": "Describe this."}]
        content += [{"type": "input_image", "image_url": url} for _ in range(count)]
        return {
            "model": model, "input": [{"role": "system", "content": "Answer in JSON."},
                                      {"role": "user", "content": content}],
            "max_output_tokens": 512, "reasoning": {"effort": "low"},
            "text": {"format": {"type": "json_object"}}, "stream": False,
        }
    content = [{"type": "text", "text": "Describe this."}]
    content += [{"type": "image_url", "image_url": {"url": url}} for _ in range(count)]
    return {"model": model, "messages": [{"role": "user", "content": content}],
            "max_tokens": 512, "stream": False, "enable_thinking": False}


def reserve(model, protocol, payload):
    rates, units, _ = quote(protocol, payload, prices(model), fx=Decimal("100"))
    _, cost = charges(
        rates, units, divisor=MILLION, long_context=MODELS[model].get("long_context"), reserve=True,
    )
    return units, cost


def test_gpt_inline_photo_and_video_fit_confirmed_free_capital():
    for count in (1, 2):
        units, cost = reserve("gpt-6.2-sol", "responses", body("gpt-6.2-sol", "responses", count))
        assert units["input_reserve"] == 922_000
        # Max input/cache-write and long-context pricing, not estimated actual usage.
        assert cost == Decimal("1.15442")
        assert cost < Decimal("1.72623029")


@pytest.mark.parametrize("model", ["qwen3.8-max", "qwen4-max"])
def test_qwen_inline_frames_reserve_documented_per_image_ceiling(model):
    one, one_cost = reserve(model, "chat/completions", body(model, "chat/completions"))
    two, two_cost = reserve(model, "chat/completions", body(model, "chat/completions", 2))
    assert 16_386 + 4096 <= one["input_reserve"] < 25_000
    assert 2 * 16_386 + 4096 <= two["input_reserve"] < 45_000
    assert two_cost > one_cost
    assert two_cost < Decimal(".1")
    assert two["output_tokens"] == 512


@pytest.mark.parametrize("model,protocol", [("gpt-6.2-sol", "responses"), ("qwen4-max", "chat/completions")])
@pytest.mark.parametrize("url", ["https://example.test/unknown.jpg", "data:image/jpeg;base64,AA=="])
def test_unverified_image_keeps_original_opaque_reserve(model, protocol, url):
    units, _ = reserve(model, protocol, body(model, protocol, url=url))
    assert units["input_reserve"] == 2_097_152


@pytest.mark.parametrize("extra", [
    {"previous_response_id": "opaque-id"},
    {"tools": [{"type": "web_search"}]},
    {"input_audio": {"data": "opaque"}},
])
def test_gpt_inline_image_and_opaque_context_keep_original_reserve(extra):
    payload = {**body("gpt-6.2-sol", "responses"), **extra}
    units, _ = reserve("gpt-6.2-sol", "responses", payload)
    assert units["input_reserve"] == 2_097_152


@pytest.mark.parametrize("extra", [
    {"n": 2},
    {"tools": [{"type": "function", "function": {"name": "lookup"}}]},
    {"reasoning": {"effort": {"file_id": "opaque"}}},
    {"encrypted_content": "opaque"},
])
def test_qwen_unsupported_controls_keep_original_reserve(extra):
    payload = {**body("qwen4-max", "chat/completions"), **extra}
    units, _ = reserve("qwen4-max", "chat/completions", payload)
    assert units["input_reserve"] == 2_097_152


def test_qwen_inline_image_with_opaque_detail_keeps_original_reserve():
    payload = body("qwen4-max", "chat/completions")
    payload["messages"][0]["content"][-1]["image_url"]["detail"] = {"file_id": "unknown"}
    units, _ = reserve("qwen4-max", "chat/completions", payload)
    assert units["input_reserve"] == 2_097_152


def test_gpt_inline_worst_case_reserve_still_accounts_for_fast_pricing():
    payload = body("gpt-6.2-sol", "responses")
    payload["service_tier"] = "priority"
    _, cost = reserve("gpt-6.2-sol", "responses", payload)
    assert cost == Decimal("2.30884")
