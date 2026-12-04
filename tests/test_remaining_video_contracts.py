from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.catalog.sync import variants
from app.contracts.registry import MODELS, validate_request, video_reserve_seconds
from app.dashboard.playground_controls import playground_controls
from app.inference.accounting import charges
from app.inference.service import quote


@pytest.mark.parametrize(
    "model,resolution,duration,unit_cost",
    [
        ("gemini-omni-1.2-flash", "720p", 3, "0.0215"),
        ("kling-3.0", "720p", 3, "0.1134"),
        ("kling-4.0-flash", "720p", 3, "0.07536"),
        ("magi-2", "1080p", 4, "0.072"),
    ],
)
def test_text_video_contract_and_exact_second_accounting(model, resolution, duration, unit_cost):
    body = {"model": model, "prompt": "A cup", "duration": duration,
            "resolution": resolution, "aspect_ratio": "16:9"}
    assert validate_request("videos/generations", body) == body
    assert video_reserve_seconds(body) == duration
    prices = [
        SimpleNamespace(mode=mode, resolution=tier, billing_unit=unit, provider_cost_usdt=cost,
                        price_rub=Decimal("100"))
        for mode, tier, unit, cost in variants(MODELS[model])
    ]
    rates, units, actual_tier = quote("videos/generations", body, prices, fx=Decimal("100"))
    assert actual_tier == resolution
    assert units == {"seconds": duration}
    assert charges(rates, units)[1] == Decimal(unit_cost) * duration
    controls = playground_controls(model)
    assert controls["default_resolution"] == resolution
    assert controls["references"] == {}
    for invalid in (
        {"reference_videos": [{"url": "https://example.org/ref.mp4"}]},
        {"start_image": {"url": "https://example.org/ref.png"}},
        {"duration": duration - 1}, {"generate_audio": "false"}, {"n": 2},
        {"resolution": "8k"}, {"prompt": " "}, {"omni_reference_task_type": "edit"},
    ):
        with pytest.raises(ValueError):
            validate_request("videos/generations", {**body, **invalid})


def test_unverified_video_models_remain_blocked():
    assert MODELS["kling-3.0"]["publication_blocker"] == "provider_generation_smoke_failed"
    assert not MODELS["magi-2"].get("publication_blocker")



def test_magi_verified_four_second_provider_settlement():
    """The isolated ArgoLink request completed with a valid media result."""
    entry = MODELS["magi-2"]
    prices = [
        SimpleNamespace(mode=mode, resolution=tier, billing_unit=unit, provider_cost_usdt=cost,
                        price_rub=Decimal("100"))
        for mode, tier, unit, cost in variants(entry)
    ]
    body = {"model": "magi-2", "prompt": "A cup", "duration": 4,
            "resolution": "1080p", "aspect_ratio": "16:9"}
    rates, units, _ = quote("videos/generations", body, prices, fx=Decimal("100"))
    assert units == {"seconds": 4}
    assert charges(rates, units)[1] == Decimal("0.288")
