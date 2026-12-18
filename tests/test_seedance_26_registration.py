from copy import deepcopy
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.catalog.models import Model, PartnerPrice, PartnerPriceHistory
from app.catalog.seedance_26_pricing import seedance_26_price_plan
from app.catalog.seedance_26_registration import register_disabled_seedance_26, require_matching_catalog
from app.contracts.registry import SEEDANCE_26
from app.infrastructure.config import get_settings
from app.providers.models import ProviderModelCapability

FX = Decimal("83.2852")
CATALOG = {
    "id": SEEDANCE_26,
    "category": "video",
    "endpoint": "/v1/videos/generations",
    "pricing": {"effective": {
        "currency": "USD", "billing_mode": "video", "unit": "second",
        "generation_per_unit": Decimal("0.215"),
        "reference_video_multiplier": Decimal("0.5983"),
        "tiers": [
            {"label": "720p", "price": Decimal("0.215")},
            {"label": "1080p", "price": Decimal("0.529"), "reference_video_multiplier": Decimal("0.6016")},
            {"label": "4k", "price": Decimal("0.859"), "reference_video_multiplier": Decimal("0.6154")},
        ],
    }},
}


def test_catalog_normalizes_separate_video_rates_and_rejects_drift():
    require_matching_catalog(CATALOG)
    plan = seedance_26_price_plan(FX)
    assert [(row["resolution"], row["catalog_cost_usd"]) for row in plan if row["mode"] == "video_input"] == [
        ("720p", "0.129"), ("1080p", "0.318"), ("4k", "0.529"),
    ]
    changed = deepcopy(CATALOG)
    changed["pricing"]["effective"]["tiers"][2]["reference_video_multiplier"] = Decimal("0.6")
    with pytest.raises(ValueError, match="provider_contract_drift"):
        require_matching_catalog(changed)


async def test_register_disabled_is_idempotent_and_refuses_price_changes(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "rub_per_usdt", FX)
    first = await register_disabled_seedance_26(db_session, fx=FX, live=CATALOG)
    assert first == {"status": "disabled", "new_prices": 6, "new_capabilities": 6}
    model = await db_session.scalar(select(Model).where(Model.slug == SEEDANCE_26))
    assert not model.has_successful_smoke
    assert model.status == "disabled"
    routes = list(await db_session.scalars(select(ProviderModelCapability).where(
        ProviderModelCapability.model_id == model.id,
    )))
    assert len(routes) == 6 and all(not row.is_active and row.billing_unit == "second" for row in routes)
    prices = list(await db_session.scalars(select(PartnerPrice).where(PartnerPrice.model_id == model.id)))
    assert len(prices) == 6 and all(
        price.price_rub >= price.provider_cost_usdt * FX / Decimal("0.65") for price in prices
    )
    again = await register_disabled_seedance_26(db_session, fx=FX, live=CATALOG)
    assert again == {"status": "disabled", "new_prices": 0, "new_capabilities": 0}
    history = list(await db_session.scalars(select(PartnerPriceHistory).where(
        PartnerPriceHistory.model_id == model.id,
    )))
    assert len(history) == 6
    with pytest.raises(ValueError, match="existing_price_requires_review"):
        await register_disabled_seedance_26(db_session, fx=FX + 1, live=CATALOG)
    model.status = "production"
    await db_session.flush()
    with pytest.raises(ValueError, match="unexpected_model_state"):
        await register_disabled_seedance_26(db_session, fx=FX, live=CATALOG)
