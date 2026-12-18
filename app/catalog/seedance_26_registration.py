"""One-model registration with a hard disabled status; never publishes a route."""

from decimal import Decimal

from sqlalchemy import select

from app.api.model_integration import model_document
from app.catalog.models import Model, PartnerPrice
from app.catalog.router import upsert_price
from app.catalog.schemas import PartnerPriceUpsert
from app.catalog.seedance_26_pricing import seedance_26_price_plan
from app.catalog.sync import effective_procurement
from app.contracts.registry import MODELS, OPERATOR_BLOCKLIST, SEEDANCE_26
from app.providers.models import ProviderModelCapability
from app.providers.router import upsert_provider_capability
from app.providers.schemas import ProviderCapabilityUpsert


def require_matching_catalog(live: dict) -> None:
    contract = MODELS[SEEDANCE_26]
    if (
        live.get("id") != SEEDANCE_26
        or live.get("category") != contract["category"]
        or live.get("endpoint") != contract["endpoint"]
        or effective_procurement(live) != contract["procurement"]
    ):
        raise ValueError("seedance_26_provider_contract_drift")


async def register_disabled_seedance_26(db, *, fx: Decimal, live: dict) -> dict:
    """Stage verified catalog rates/capabilities without overwriting existing decisions."""
    if SEEDANCE_26 not in OPERATOR_BLOCKLIST or not MODELS[SEEDANCE_26].get("publication_blocker"):
        raise ValueError("seedance_26_registration_requires_operator_hold")
    require_matching_catalog(live)
    doc = model_document(SEEDANCE_26, "Seedance 2.6", "https://example.com")
    if not any(protocol == "videos/generations" for protocol, _ in doc.examples):
        raise ValueError("seedance_26_missing_native_docs")
    plan = seedance_26_price_plan(fx)
    model = await db.scalar(select(Model).where(Model.slug == SEEDANCE_26).with_for_update())
    if model is None:
        model = Model(
            slug=SEEDANCE_26, name="Seedance 2.6", modality="video", status="disabled",
            has_public_docs=True, has_provider_integration=True, has_successful_smoke=False,
        )
        db.add(model)
        await db.flush()
    elif model.modality != "video" or model.status != "disabled":
        raise ValueError("seedance_26_unexpected_model_state")

    prices = list(await db.scalars(select(PartnerPrice).where(PartnerPrice.model_id == model.id).with_for_update()))
    caps = list(await db.scalars(select(ProviderModelCapability).where(
        ProviderModelCapability.model_id == model.id,
    ).with_for_update()))
    price_map = {(p.mode, p.resolution): p for p in prices}
    cap_map = {(c.mode, c.resolution): c for c in caps}
    expected = {(row["mode"], row["resolution"]): Decimal(row["catalog_cost_usd"]) for row in plan}
    if price_map.keys() - expected.keys() or cap_map.keys() - expected.keys() or any(
        c.provider != "argolink" or c.is_active or c.billing_unit != "second"
        or c.provider_cost_ceiling_usdt != expected.get((c.mode, c.resolution)) for c in caps
    ):
        raise ValueError("seedance_26_unexpected_existing_dimensions")

    new_prices, new_caps = 0, 0
    for row in plan:
        mode, tier = row["mode"], row["resolution"]
        cost, retail = Decimal(row["catalog_cost_usd"]), Decimal(row["amount_rub"])
        price = price_map.get((mode, tier))
        if price is None:
            await upsert_price(PartnerPriceUpsert(
                model_slug=SEEDANCE_26, mode=mode, resolution=tier, billing_unit="second",
                provider_cost_usdt=cost, price_rub=retail,
            ), db)
            new_prices += 1
        elif (price.billing_unit, price.provider_cost_usdt, price.price_rub) != ("second", cost, retail):
            raise ValueError("seedance_26_existing_price_requires_review")
        if (mode, tier) not in cap_map:
            await upsert_provider_capability(ProviderCapabilityUpsert(
                provider="argolink", model_slug=SEEDANCE_26, mode=mode, resolution=tier,
                billing_unit="second", provider_cost_ceiling_usdt=cost, is_active=False,
            ), db)
            new_caps += 1
    return {"status": "disabled", "new_prices": new_prices, "new_capabilities": new_caps}
