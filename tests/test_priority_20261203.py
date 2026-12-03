from decimal import Decimal

from app.catalog.priority_20261203 import SNAPSHOT, price_plan, review_blockers


def test_priority_prices_include_all_models_and_separate_billing_dimensions():
    rows = {(p.model_slug, p.mode, p.resolution): p for p in price_plan(Decimal("84.50"))}
    assert len(SNAPSHOT["models"]) == 18
    assert {slug for slug, _, _ in rows} == set(SNAPSHOT["models"])
    assert rows["gpt-6.2-sol", "cached_input_tokens", "default"].price_rub == Decimal("2.75")
    assert rows["gpt-6.2-sol", "cache_write_tokens", "default"].price_rub == Decimal("68.66")
    assert rows["claude-opus-5-5", "cached_input_tokens", "default"].price_rub == Decimal("7.69")
    assert rows["claude-opus-5-5", "cache_write_1h_tokens", "default"].price_rub == Decimal("307.58")
    assert rows["claude-sonnet-5-5", "cache_write_1h_tokens", "default"].price_rub == Decimal("153.79")
    assert rows["gpt-image-2.6-flare", "default", "4K"].price_rub == Decimal("1.65")
    assert rows["seedance-2.0-fast", "default", "720p"].provider_cost_usdt == Decimal("0.103")
    assert rows["seedance-2.0-fast", "video_input", "720p"].provider_cost_usdt == Decimal("0.060667")
    assert rows["seedance-2.0-fast", "video_input", "720p"].price_rub == Decimal("6.66")
    assert rows["seedance-2.0-mini", "video_input", "720p"].price_rub == Decimal("4.24")
    assert rows["kling-4.0-flash", "video_input", "720p"].price_rub == Decimal("5.52")
    assert not any(slug == "gemini-omni-1.2-flash" and mode == "video_input" for slug, mode, _ in rows)
    assert ("gemini-4-neon", "cache_write_tokens", "default") not in rows
    assert "cache_write_rate_not_advertised" in review_blockers()["gemini-4-neon"]
    assert "edit_procurement_disagrees_with_catalog" in review_blockers()["grok-imagine-image-2.0"]
