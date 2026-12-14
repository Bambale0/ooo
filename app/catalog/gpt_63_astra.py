"""Stage GPT-6.3 Astra after verifying official rates, without enabling or generating."""

import argparse
import asyncio
import json
from decimal import Decimal

from sqlalchemy import select

from app.billing.fx import current_fx
from app.catalog.models import Model, PartnerPrice
from app.catalog.router import upsert_price
from app.catalog.schemas import PartnerPriceUpsert
from app.catalog.sync import effective_procurement, variants
from app.catalog.video_edit_pricing import astra_rate
from app.contracts.registry import GPT_63_ASTRA, MODELS
from app.providers.http_client import get_provider_http_client
from app.providers.models import ProviderModelCapability


async def verify_supplier_catalog() -> str:
    """Read-only supplier catalog; fail closed on missing model, route or any rate drift."""
    response = await get_provider_http_client("argolink").get("/api/catalog/v1/models?page_size=100")
    response.raise_for_status()
    payload = json.loads(response.text, parse_float=Decimal)
    matches = [item for item in payload["items"] if item.get("id") == GPT_63_ASTRA]
    reviewed = MODELS[GPT_63_ASTRA]
    if len(matches) != 1 or any(matches[0].get(key) != reviewed[key] for key in ("category", "endpoint")):
        raise ValueError("astra_supplier_contract_changed")
    if effective_procurement(matches[0]) != reviewed["procurement"]:
        raise ValueError("astra_supplier_tariff_changed")
    revision = payload["revision"]
    if not isinstance(revision, str) or not revision:
        raise ValueError("astra_supplier_revision_missing")
    return revision


def price_plan(fx: Decimal) -> list[PartnerPriceUpsert]:
    return [
        PartnerPriceUpsert(
            model_slug=GPT_63_ASTRA, mode=mode, resolution=resolution, billing_unit=unit,
            provider_cost_usdt=cost, price_rub=astra_rate(Decimal(0), cost, fx),
        )
        for mode, resolution, unit, cost in variants(MODELS[GPT_63_ASTRA])
    ]


async def stage(db, *, apply: bool = False) -> dict:
    revision = await verify_supplier_catalog()
    fx = (await current_fx(db))["rate"]
    prices = price_plan(fx)
    if apply:
        model = await db.scalar(select(Model).where(Model.slug == GPT_63_ASTRA).with_for_update())
        if model is None:
            model = Model(
                slug=GPT_63_ASTRA, name="GPT-6.3 Astra", modality="llm", status="draft",
                has_provider_integration=True, has_public_docs=True, has_successful_smoke=False,
            )
            db.add(model)
            await db.flush()
        if model.status != "draft" or model.modality != "llm" or model.has_successful_smoke:
            raise ValueError("astra_model_not_unverified_draft")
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
            elif not capability.is_active:
                raise ValueError("astra_supplier_route_disabled")
        model.has_provider_integration = True
        model.has_public_docs = True
        await db.flush()
    return {
        "model": GPT_63_ASTRA, "supplier_revision": revision, "fx": str(fx),
        "status": "draft", "applied": apply, "smoke_confirmed": False,
        "public_rate_rub_per_million": {p.mode: str(p.price_rub) for p in prices},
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
