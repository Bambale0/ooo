"""Stage the reviewed HappyWan tariff as draft; never activate or attest a smoke."""

import argparse
import asyncio
import json
from decimal import ROUND_CEILING, Decimal

from sqlalchemy import select

from app.billing.fx import current_fx
from app.catalog.happywan_pricing import MODEL, happywan_rate
from app.catalog.models import Model, PartnerPrice
from app.catalog.router import upsert_price
from app.catalog.schemas import PartnerPriceUpsert
from app.catalog.sync import effective_procurement, variants
from app.contracts.registry import MODELS
from app.providers.http_client import get_provider_http_client
from app.providers.models import ProviderModelCapability


async def verify_supplier_catalog() -> str:
    """Fail closed if the vendor tariff or route changed since review."""
    response = await get_provider_http_client("argolink").get("/api/catalog/v1/models?page_size=100")
    response.raise_for_status()
    payload = json.loads(response.text, parse_float=Decimal)
    upstream = [item for item in payload["items"] if item.get("id") == MODEL]
    reviewed = MODELS[MODEL]
    if len(upstream) != 1 or any(upstream[0].get(key) != reviewed[key] for key in ("category", "endpoint")):
        raise ValueError("happywan_supplier_contract_changed")
    if effective_procurement(upstream[0]) != reviewed["procurement"]:
        raise ValueError("happywan_supplier_tariff_changed")
    return payload["revision"]


async def stage(db, *, apply: bool) -> dict:
    revision = await verify_supplier_catalog()
    fx = (await current_fx(db))["rate"]
    prices = [
        PartnerPriceUpsert(
            model_slug=MODEL, mode=mode, resolution=resolution, billing_unit=unit, provider_cost_usdt=cost,
            price_rub=happywan_rate(cost, fx).quantize(Decimal("0.01"), rounding=ROUND_CEILING),
        )
        for mode, resolution, unit, cost in variants(MODELS[MODEL])
    ]
    if apply:
        model = await db.scalar(select(Model).where(Model.slug == MODEL).with_for_update())
        if model is None:
            model = Model(
                slug=MODEL, name="HappyWan", modality="video", status="draft",
                has_provider_integration=True, has_public_docs=True, has_successful_smoke=False,
            )
            db.add(model)
            await db.flush()
        if model.status != "draft" or model.modality != "video":
            raise ValueError("happywan_not_draft")
        for payload in prices:
            price = await db.scalar(select(PartnerPrice).where(
                PartnerPrice.model_id == model.id, PartnerPrice.mode == payload.mode,
                PartnerPrice.resolution == payload.resolution,
            ).with_for_update())
            if price is None or (
                price.price_rub, price.provider_cost_usdt, price.billing_unit
            ) != (payload.price_rub, payload.provider_cost_usdt, payload.billing_unit):
                await upsert_price(payload, db)
            capability = await db.scalar(select(ProviderModelCapability).where(
                ProviderModelCapability.provider == "argolink",
                ProviderModelCapability.model_id == model.id,
                ProviderModelCapability.mode == payload.mode,
                ProviderModelCapability.resolution == payload.resolution,
            ))
            if capability is None:
                db.add(ProviderModelCapability(
                    provider="argolink", model_id=model.id, mode=payload.mode,
                    resolution=payload.resolution, is_active=True,
                ))
        await db.flush()
    return {
        "model": MODEL, "supplier_revision": revision, "fx": str(fx), "status": "draft", "applied": apply,
        "public_rate_rub_per_second": {
            item.resolution: str(happywan_rate(item.provider_cost_usdt, fx)) for item in prices
        },
    }


async def run(*, apply: bool) -> None:
    from app.infrastructure.database import SessionLocal, engine

    try:
        async with SessionLocal() as db, db.begin():
            report = await stage(db, apply=apply)
        print(json.dumps(report, indent=2))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Stage the draft model and rates")
    asyncio.run(run(apply=parser.parse_args().apply))
