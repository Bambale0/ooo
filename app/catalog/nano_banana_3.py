"""Scoped draft registration and the approved 8K tariff for Nano Banana 3."""

import argparse
import asyncio
import json
from decimal import Decimal

from sqlalchemy import select

from app.billing.fx import current_fx
from app.catalog.margin_policy import minimum_partner_price
from app.catalog.models import Model, PartnerPrice
from app.catalog.router import upsert_price
from app.catalog.schemas import PartnerPriceUpsert
from app.catalog.sync import effective_procurement, variants
from app.contracts.registry import MODELS
from app.infrastructure.config import get_settings
from app.providers.http_client import close_provider_http_clients, get_provider_http_client
from app.providers.models import ProviderModelCapability
from app.providers.router import upsert_provider_capability
from app.providers.schemas import ProviderCapabilityUpsert

MODEL = "nano-banana-3"
EIGHT_K = "8K"
EIGHT_K_RETAIL = Decimal("4.00")


def eight_k_price(fx, margin):
    mode, tier, unit, cost = next(
        row for row in variants(MODELS[MODEL]) if row[1] == EIGHT_K
    )
    if minimum_partner_price(EIGHT_K_RETAIL, cost, fx, margin) != EIGHT_K_RETAIL:
        raise ValueError("reviewed_8k_price_below_margin")
    return PartnerPriceUpsert(
        model_slug=MODEL, mode=mode, resolution=tier, billing_unit=unit,
        provider_cost_usdt=cost, price_rub=EIGHT_K_RETAIL,
    )


def price_plan(fx, margin):
    return [
        PartnerPriceUpsert(
            model_slug=MODEL, mode=mode, resolution=tier, billing_unit=unit,
            provider_cost_usdt=cost, price_rub=minimum_partner_price(Decimal(0), cost, fx, margin),
        )
        for mode, tier, unit, cost in variants(MODELS[MODEL]) if tier != EIGHT_K
    ] + [eight_k_price(fx, margin)]


def check_live_contract(live):
    entry = MODELS[MODEL]
    provider_profile = {k: v for k, v in entry["image"].items() if k not in {
        "request_fields", "output_format", "provider_selected_dimensions",
    }}
    if (
        live.get("id") != MODEL or live.get("category") != entry["category"]
        or live.get("endpoint") != entry["endpoint"]
        or effective_procurement(live) != entry["procurement"]
        or live.get("image") != provider_profile
    ):
        raise ValueError("provider_contract_drift")


async def register_draft(db, plan):
    model = await db.scalar(select(Model).where(Model.slug == MODEL).with_for_update())
    if model is None:
        model = Model(
            slug=MODEL, name="Nano Banana 3", modality="image", status="draft",
            has_provider_integration=True, has_public_docs=True, has_successful_smoke=False,
        )
        db.add(model)
        await db.flush()
    if model.status != "draft" or model.modality != "image" or model.has_successful_smoke:
        raise ValueError("refusing_non_draft_or_smoked_model")
    for payload in plan:
        existing = await db.scalar(select(PartnerPrice).where(
            PartnerPrice.model_id == model.id,
            PartnerPrice.mode == payload.mode,
            PartnerPrice.resolution == payload.resolution,
        ).with_for_update())
        if existing is None:
            await upsert_price(payload, db)
        elif (existing.price_rub, existing.provider_cost_usdt, existing.billing_unit) != (
            payload.price_rub, payload.provider_cost_usdt, payload.billing_unit,
        ):
            raise ValueError("existing_price_requires_review")
        cap = await db.scalar(select(ProviderModelCapability).where(
            ProviderModelCapability.model_id == model.id,
            ProviderModelCapability.provider == "argolink",
            ProviderModelCapability.mode == payload.mode,
            ProviderModelCapability.resolution == payload.resolution,
        ).with_for_update())
        if cap is None:
            await upsert_provider_capability(ProviderCapabilityUpsert(
                provider="argolink", model_slug=MODEL, mode=payload.mode,
                resolution=payload.resolution, is_active=True,
            ), db)
        elif not cap.is_active:
            raise ValueError("explicitly_disabled_provider_route")


async def run(*, apply=False):
    from app.infrastructure.database import SessionLocal, engine

    try:
        response = await get_provider_http_client("argolink").get(
            "/api/catalog/v1/models?category=image&page_size=100",
        )
        response.raise_for_status()
        data = json.loads(response.text, parse_float=Decimal)
        matches = [item for item in data["items"] if item["id"] == MODEL]
        if len(matches) != 1:
            raise ValueError("provider_model_missing_or_duplicate")
        check_live_contract(matches[0])
        margin = get_settings().new_partner_min_gross_margin
        if margin != Decimal("0.30"):
            raise ValueError("reviewed_margin_mismatch")
        async with SessionLocal() as db:
            fx = (await current_fx(db))["rate"]
            plan = price_plan(fx, margin)
            await register_draft(db, plan)
            if apply:
                await db.commit()
            else:
                await db.rollback()
        print(json.dumps({
            "applied": apply, "model": MODEL, "production_enabled": False,
            "margin": str(margin), "fx": str(fx),
            "prices": [p.model_dump(mode="json") for p in plan],
        }, indent=2))
    finally:
        await close_provider_http_clients()
        await engine.dispose()


async def register_production_8k(db, payload):
    """Prepare just the approved 8K tier; leave every pre-existing rate alone."""
    model = await db.scalar(select(Model).where(Model.slug == MODEL).with_for_update())
    if model is None or model.modality != "image" or model.status != "production":
        raise ValueError("existing_production_nano_banana_3_required")
    price = await db.scalar(select(PartnerPrice).where(
        PartnerPrice.model_id == model.id,
        PartnerPrice.mode == payload.mode,
        PartnerPrice.resolution == EIGHT_K,
    ).with_for_update())
    if price is not None and (
        price.price_rub, price.new_partner_price_rub, price.provider_cost_usdt, price.billing_unit,
    ) != (payload.price_rub, payload.price_rub, payload.provider_cost_usdt, payload.billing_unit):
        raise ValueError("existing_8k_rate_requires_review")
    cap = await db.scalar(select(ProviderModelCapability).where(
        ProviderModelCapability.model_id == model.id,
        ProviderModelCapability.provider == "argolink",
        ProviderModelCapability.mode == payload.mode,
        ProviderModelCapability.resolution == EIGHT_K,
    ).with_for_update())
    if cap is not None and (
        not cap.is_active
        or cap.billing_unit not in (None, payload.billing_unit)
        or cap.provider_cost_ceiling_usdt not in (None, payload.provider_cost_usdt)
    ):
        raise ValueError("existing_8k_capability_requires_review")
    if price is None:
        await upsert_price(payload, db)
        created = await db.scalar(select(PartnerPrice).where(
            PartnerPrice.model_id == model.id,
            PartnerPrice.mode == payload.mode,
            PartnerPrice.resolution == EIGHT_K,
        ))
        if created is None or created.new_partner_price_rub != EIGHT_K_RETAIL:
            raise ValueError("published_8k_rate_requires_review")
    if cap is None:
        await upsert_provider_capability(ProviderCapabilityUpsert(
            provider="argolink", model_slug=MODEL, mode=payload.mode, resolution=EIGHT_K,
            is_active=True, billing_unit=payload.billing_unit,
            provider_cost_ceiling_usdt=payload.provider_cost_usdt,
        ), db)


async def run_production_8k(*, apply=False):
    from app.infrastructure.database import SessionLocal, engine

    try:
        async with SessionLocal() as db:
            fx = (await current_fx(db))["rate"]
            payload = eight_k_price(fx, get_settings().new_partner_min_gross_margin)
            await register_production_8k(db, payload)
            if apply:
                await db.commit()
            else:
                await db.rollback()
        print(json.dumps({"applied": apply, "price": payload.model_dump(mode="json")}))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Register a draft model or the approved production 8K tier.")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--production-8k", action="store_true", help="Prepare the 8K tier on a live model only.")
    args = parser.parse_args()
    asyncio.run((run_production_8k if args.production_8k else run)(apply=args.apply))
