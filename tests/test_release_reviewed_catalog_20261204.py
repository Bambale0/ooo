from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.catalog.models import Model, PartnerPrice
from app.catalog.release_reviewed_20261204 import ReleaseBlocked, checked_contract, release_model
from app.catalog.sync import variants
from app.contracts.registry import MODELS
from app.providers.models import ProviderModelCapability

MODEL = "claude-opus-5"


def live_entry(slug):
    entry = MODELS[slug]
    return {
        "id": slug, "category": entry["category"], "endpoint": entry["endpoint"],
        "pricing": {"effective": entry["procurement"]},
    }


def test_unreviewed_model_and_live_contract_drift_are_blocked():
    with pytest.raises(ReleaseBlocked, match="no_reviewed_smoke"):
        checked_contract("gemini-3.8-flash", live_entry("gemini-3.8-flash"))
    with pytest.raises(ReleaseBlocked, match="provider_contract_drift"):
        checked_contract(MODEL, {**live_entry(MODEL), "endpoint": "/v1/responses"})
    assert checked_contract(MODEL, live_entry(MODEL)) is MODELS[MODEL]


async def draft(db, *, wrong_cost=False):
    model = Model(slug=MODEL, name="Claude Opus 5", modality="llm", status="draft")
    db.add(model)
    await db.flush()
    for mode, tier, unit, cost in variants(MODELS[MODEL]):
        if mode == "cache_write_1h_tokens":
            continue
        db.add(PartnerPrice(
            model_id=model.id, mode=mode, resolution=tier, billing_unit=unit,
            provider_cost_usdt=cost + 1 if wrong_cost and mode == "output_tokens" else cost,
            price_rub=cost * Decimal("200"),
        ))
    await db.flush()
    return model


async def test_release_creates_hourly_price_and_routes_without_changing_existing_rates(db_session):
    model = await draft(db_session)
    rows = list(await db_session.scalars(select(PartnerPrice).where(PartnerPrice.model_id == model.id)))
    original = {p.id: (p.price_rub, p.provider_cost_usdt) for p in rows}
    result = await release_model(db_session, MODEL, live_entry(MODEL))
    assert result["status"] == "verified_for_publication"
    assert result["new_price_dimensions"] == 1
    assert result["new_capabilities"] == 5
    assert model.status == "production"
    rows = list(await db_session.scalars(select(PartnerPrice).where(PartnerPrice.model_id == model.id)))
    assert {p.id: (p.price_rub, p.provider_cost_usdt) for p in rows if p.id in original} == original
    hourly = next(p for p in rows if p.mode == "cache_write_1h_tokens")
    assert hourly.provider_cost_usdt == Decimal("3.5")
    assert hourly.price_rub == Decimal("700")
    again = await release_model(db_session, MODEL, live_entry(MODEL))
    assert again["status"] == "already_production"
    assert await db_session.scalar(select(func.count()).select_from(ProviderModelCapability)) == 5


async def test_wrong_procurement_rolls_back_all_new_dimensions_and_routes(db_session):
    model = await draft(db_session, wrong_cost=True)
    async with db_session.begin_nested():
        with pytest.raises(ReleaseBlocked, match="stored_procurement_mismatch"):
            # Explicit transaction rollback is performed by the CLI.
            async with db_session.begin_nested():
                await release_model(db_session, MODEL, live_entry(MODEL))
    assert model.status == "draft"
    assert await db_session.scalar(select(func.count()).select_from(PartnerPrice)) == 4
    assert await db_session.scalar(select(func.count()).select_from(ProviderModelCapability)) == 0



@pytest.mark.parametrize(
    "slug", ["glm-5.3-flashx", "kimi-k3.1-pro", "kimi-k3.1-pro-highspeed", "deepseek-v4-pro", "deepseek-v4.1-flash"],
)
async def test_release_creates_explicitly_free_cache_dimension(db_session, slug):
    model = Model(slug=slug, name=slug, modality="llm", status="draft")
    db_session.add(model)
    await db_session.flush()
    for mode, tier, unit, cost in variants(MODELS[slug]):
        if mode == "cache_write_tokens":
            assert cost == 0
            continue
        db_session.add(PartnerPrice(
            model_id=model.id, mode=mode, resolution=tier, billing_unit=unit,
            provider_cost_usdt=cost, price_rub=(cost * Decimal("200")).quantize(Decimal("0.01")),
        ))
    await db_session.flush()
    result = await release_model(db_session, slug, live_entry(slug))
    assert result["new_price_dimensions"] == 1
    assert model.status == "production"
    free = await db_session.scalar(select(PartnerPrice).where(
        PartnerPrice.model_id == model.id, PartnerPrice.mode == "cache_write_tokens",
    ))
    assert free.price_rub == free.provider_cost_usdt == 0



def test_revised_catalog_still_requires_exact_per_model_procurement():
    from app.catalog.release_reviewed_20261204 import REVIEWED_LIVE_REVISIONS

    assert "935ba1be1da55345" in REVIEWED_LIVE_REVISIONS
    assert "unknown" not in REVIEWED_LIVE_REVISIONS
    live = live_entry("magi-2")
    live["pricing"] = {"effective": {
        **MODELS["magi-2"]["procurement"],
        "generation_per_unit": Decimal("0.068"),
        "tiers": [{"label": "1080p", "price": Decimal("0.068")}],
    }}
    with pytest.raises(ReleaseBlocked, match="provider_contract_drift"):
        checked_contract("magi-2", live)



@pytest.mark.parametrize(
    "slug,body,observed_cost",
    [
        ("gpt-image-2.6-flare", {"size": "2160x2160", "quality": "low"}, "0.015"),
        ("gpt-image-2.6-sunburst", {"size": "2160x2160", "quality": "low"}, "0.015"),
        ("seedream-5.0-flash", {"resolution": "1k", "aspect_ratio": "1:1"}, "0.009"),
    ],
)
def test_live_reviewed_image_contract_and_procurement(slug, body, observed_cost):
    from types import SimpleNamespace

    from app.contracts.registry import validate_request
    from app.inference.accounting import charges
    from app.inference.service import quote

    entry = checked_contract(slug, live_entry(slug))
    body = {"model": slug, "prompt": "A cup", "n": 1, "response_format": "b64_json", **body}
    assert validate_request("images/generations", body) == body
    prices = [
        SimpleNamespace(mode=mode, resolution=tier, billing_unit=unit, provider_cost_usdt=cost,
                        price_rub=Decimal("100"))
        for mode, tier, unit, cost in variants(entry)
    ]
    rates, units, _ = quote("images/generations", body, prices, fx=Decimal("100"))
    assert charges(rates, units)[1] == Decimal(observed_cost)
