"""Scoped, reviewable ArgoLink price plan. Never enables models or claims a smoke."""

import argparse
import asyncio
import json
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from importlib.resources import files

from sqlalchemy import select

from app.billing.fx import current_fx
from app.catalog.models import Model, PartnerPrice
from app.catalog.router import upsert_price
from app.catalog.schemas import PartnerPriceUpsert

SNAPSHOT = json.loads(
    files("app.contracts").joinpath("priority_20261203.json").read_text(),
    parse_float=Decimal,
)
MULTIPLIER = Decimal(1) + Decimal(SNAPSHOT["retail_markup_percent"]) / 100
TOKEN_FIELDS = {
    "input_tokens": "input_per_million",
    "output_tokens": "output_per_million",
    "cached_input_tokens": "cached_input_per_million",
    "cache_write_tokens": "cache_write_per_million",
    "cache_write_1h_tokens": "cache_write_1h_per_million",
}


def price_dimensions(entry):
    """Only explicit upstream prices; absent cache rates are not fabricated."""
    price = entry["procurement"]
    if entry["category"] == "chat":
        for mode, field in TOKEN_FIELDS.items():
            if field in price and price[field] is not None:
                yield mode, "default", "million_tokens", Decimal(price[field])
        if entry.get("cache_write_1h_multiplier") is not None:
            yield (
                "cache_write_1h_tokens", "default", "million_tokens",
                Decimal(price["input_per_million"]) * Decimal(entry["cache_write_1h_multiplier"]),
            )
        return
    unit = "second" if entry["category"] == "video" else "generation"
    for tier in price["tiers"]:
        cost = Decimal(tier["price"])
        yield "default", tier["label"], unit, cost
        if unit == "second" and "reference_video_multiplier" in price:
            # The upstream publishes a multiplier rather than exact tier rates.
            # Round procurement upwards to the ledger's six-decimal precision.
            reference_cost = (cost * Decimal(price["reference_video_multiplier"])).quantize(
                Decimal("0.000001"), rounding=ROUND_CEILING
            )
            yield "video_input", tier["label"], unit, reference_cost
    if price.get("reference_image_price") is not None:
        yield "reference_image", "default", "image_reference", Decimal(price["reference_image_price"])


def price_plan(fx):
    fx = Decimal(fx)
    if not fx.is_finite() or fx <= 0:
        raise ValueError("invalid_fx")
    result = []
    for slug, entry in SNAPSHOT["models"].items():
        for mode, resolution, unit, cost in price_dimensions(entry):
            if not cost.is_finite() or cost <= 0:
                raise ValueError("unreviewed_nonpositive_procurement")
            result.append(PartnerPriceUpsert(
                model_slug=slug,
                mode=mode,
                resolution=resolution,
                billing_unit=unit,
                provider_cost_usdt=cost,
                price_rub=(cost * fx * MULTIPLIER).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                ),
            ))
    return result


def review_blockers():
    result = {}
    for slug, entry in SNAPSHOT["models"].items():
        notes = ["provider_contract_and_paid_smoke_required"]
        if entry.get("publication_blocker"):
            notes.append(entry["publication_blocker"])
        if entry["category"] == "chat" and "cache_write_per_million" not in entry["procurement"]:
            notes.append("cache_write_rate_not_advertised")
        if (
            entry["endpoint"] == "/v1/messages"
            and not entry.get("cache_write_1h_multiplier")
            and "cache_write_1h_per_million" not in entry["procurement"]
        ):
            notes.append("hour_cache_write_rate_not_advertised")
        if slug == "grok-imagine-image-2.0":
            notes.append("edit_procurement_disagrees_with_catalog")
        result[slug] = notes
    return result


async def register_drafts(db):
    """Create/update draft prices only; never alter a live or restricted model."""
    fx = (await current_fx(db))["rate"]
    plan = price_plan(fx)
    for slug, entry in SNAPSHOT["models"].items():
        model = await db.scalar(select(Model).where(Model.slug == slug).with_for_update())
        modality = {"chat": "llm", "image": "image", "video": "video"}[entry["category"]]
        if model is None:
            model = Model(
                slug=slug, name=entry["name"], modality=modality,
                status="draft", has_provider_integration=False,
                has_public_docs=False, has_successful_smoke=False,
            )
            db.add(model)
            await db.flush()
        elif model.modality != modality or model.status != "draft" or model.has_successful_smoke:
            raise ValueError(f"refusing_non_draft_or_smoked_model:{slug}")
        for payload in (p for p in plan if p.model_slug == slug):
            existing = await db.scalar(select(PartnerPrice).where(
                PartnerPrice.model_id == model.id,
                PartnerPrice.mode == payload.mode,
                PartnerPrice.resolution == payload.resolution,
            ).with_for_update())
            if existing is None or (
                existing.price_rub, existing.provider_cost_usdt, existing.billing_unit
            ) != (payload.price_rub, payload.provider_cost_usdt, payload.billing_unit):
                await upsert_price(payload, db)
    return plan


async def run(*, apply=False):
    from app.infrastructure.database import SessionLocal, engine

    try:
        async with SessionLocal() as db:
            async with db.begin():
                fx = (await current_fx(db))["rate"]
                plan = await register_drafts(db) if apply else price_plan(fx)
        print(json.dumps({
            "applied": apply, "revision": SNAPSHOT["revision"],
            "markup_percent": SNAPSHOT["retail_markup_percent"],
            "fx": str(fx), "production_enabled": False,
            "blockers": review_blockers(),
            "prices": [p.model_dump(mode="json") for p in plan],
        }, indent=2))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Register draft prices only")
    asyncio.run(run(apply=parser.parse_args().apply))
