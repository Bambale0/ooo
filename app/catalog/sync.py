"""Import reviewed procurement contracts without inventing retail prices."""

from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import select

from app.catalog.models import Model, PartnerPrice, PartnerPriceHistory
from app.contracts.registry import CATALOG, MODELS, OBSERVATIONS, OPERATOR_BLOCKLIST, SEEDANCE_26, SEEDANCE_26_FLASH
from app.providers.http_client import get_provider_http_client
from app.providers.models import ProviderModelCapability


def effective_procurement(entry: dict) -> dict:
    """Normalize live catalog pricing into the reviewed procurement contract."""
    effective = {
        key: value
        for key, value in entry["pricing"]["effective"].items()
        if value is not None
    }
    if entry.get("id") == "seedance-2.5-flash":
        # The public catalog advertises a multiplier; the provider card
        # publishes four-decimal video-input rates.
        multiplier = Decimal(str(effective.pop("reference_video_multiplier")))
        effective["video_input_tiers"] = {
            tier["label"]: (Decimal(str(tier["price"])) * multiplier).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            for tier in effective["tiers"]
        }
    if entry.get("id") in {SEEDANCE_26, SEEDANCE_26_FLASH}:
        # The catalog puts the 720p multiplier at the root and overrides the
        # later multipliers per tier. Flash also has a four-decimal 720p rate.
        default_multiplier = Decimal(str(effective.pop("reference_video_multiplier")))
        tiers = effective["tiers"]
        effective["video_input_tiers"] = {
            tier["label"]: (
                Decimal(str(tier["price"])) * Decimal(str(tier.get("reference_video_multiplier", default_multiplier)))
            ).quantize(Decimal("0.0001" if entry["id"] == SEEDANCE_26_FLASH else "0.001"),
                       rounding=ROUND_HALF_UP)
            for tier in tiers
        }
        effective["tiers"] = [{"label": tier["label"], "price": tier["price"]} for tier in tiers]
    if entry.get("id") == "kling-4.0":
        multiplier = Decimal(str(effective.pop("reference_video_multiplier")))
        effective["video_input_tiers"] = {
            tier["label"]: Decimal(str(tier["price"])) * multiplier
            for tier in effective["tiers"]
        }
    return effective


async def check_catalog_drift():
    response = await get_provider_http_client("argolink").get("/api/catalog/v1/models?page_size=100")
    response.raise_for_status()
    import json

    data = json.loads(response.text, parse_float=Decimal)
    live = {m["id"]: m for m in data["items"]}
    changed = []
    for slug, saved in MODELS.items():
        if slug not in live:
            continue
        current = live[slug]
        effective = effective_procurement(current)
        if (
            saved["category"] != current["category"]
            or saved["endpoint"] != current["endpoint"]
            or saved["procurement"] != effective
        ):
            changed.append(slug)
    return {
        "revision": data["revision"],
        "reviewed_revision": CATALOG["revision"],
        "added": sorted(live.keys() - MODELS.keys()),
        "removed": sorted(MODELS.keys() - live.keys()),
        "changed": sorted(changed),
    }


def variants(entry):
    price = entry["procurement"]
    if entry.get("token_image"):
        from app.contracts.token_image import TOKEN_IMAGE_PRICE_FIELDS

        for mode, source in TOKEN_IMAGE_PRICE_FIELDS.items():
            yield mode, "default", "million_tokens", Decimal(str(price[source]))
        return
    if entry["category"] == "chat":
        for mode, source in [
            ("input_tokens", "input_per_million"),
            ("output_tokens", "output_per_million"),
            ("cached_input_tokens", "cached_input_per_million"),
            ("cache_write_tokens", "cache_write_per_million"),
        ]:
            # A cache miss uses input pricing; cache-write pricing must be explicit
            # before enabling a route that supports paid cache creation.
            if entry.get("explicit_token_rates") and source not in price:
                continue
            value = price.get(source, price.get("input_per_million"))
            yield mode, "default", "million_tokens", Decimal(str(value))
        if entry.get("cache_write_1h_multiplier") is not None:
            yield (
                "cache_write_1h_tokens", "default", "million_tokens",
                Decimal(str(price["input_per_million"])) * Decimal(str(entry["cache_write_1h_multiplier"])),
            )
    else:
        for tier in price["tiers"]:
            yield (
                "default",
                tier["label"],
                "second" if entry["category"] == "video" else "generation",
                Decimal(str(tier["price"])),
            )
        reference_image_price = price.get("reference_image_price")
        if entry["category"] == "image" and reference_image_price is not None:
            yield "reference_image", "default", "image_reference", Decimal(str(reference_image_price))
        video_input_mode = entry.get("video_input_mode")
        if entry["category"] == "video" and isinstance(video_input_mode, str):
            for resolution, cost in price.get("video_input_tiers", {}).items():
                yield video_input_mode, resolution, "second", Decimal(str(cost))


async def import_reviewed_catalog(db):
    drift = await check_catalog_drift()
    if drift["added"] or drift["removed"] or drift["changed"]:
        raise HTTPException(409, {"code": "catalog_review_required", **drift})
    from app.billing.fx import current_fx
    from app.billing.fx import snapshot as fx_snapshot

    fx_data = await current_fx(db)
    created, updated_costs = [], []
    for slug, entry in MODELS.items():
        if slug in OPERATOR_BLOCKLIST:
            continue
        model = (await db.execute(select(Model).where(Model.slug == slug).with_for_update())).scalar_one_or_none()
        if model is None:
            model = Model(
                slug=slug,
                name=slug,
                modality={"chat": "llm", "image": "image", "video": "video"}[entry["category"]],
                status="draft",
                has_provider_integration=True,
                has_public_docs=True,
                has_successful_smoke=False,
            )
            db.add(model)
            await db.flush()
            created.append(slug)
        for mode, resolution, unit, cost in variants(entry):
            price = (
                await db.execute(
                    select(PartnerPrice)
                    .where(
                        PartnerPrice.model_id == model.id,
                        PartnerPrice.mode == mode,
                        PartnerPrice.resolution == resolution,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if (
                slug not in OBSERVATIONS["manual_procurement_review"]
                and price is not None
                and (price.provider_cost_usdt != cost or price.billing_unit != unit)
            ):
                db.add(
                    PartnerPriceHistory(
                        model_id=model.id,
                        mode=mode,
                        resolution=resolution,
                        old_price_rub=price.price_rub,
                        new_price_rub=price.price_rub,
                        old_provider_cost_usdt=price.provider_cost_usdt,
                        new_provider_cost_usdt=cost,
                        billing_unit=unit,
                        rub_per_usdt_snapshot=fx_data["rate"],
                        fx_snapshot=fx_snapshot(fx_data),
                    )
                )
                price.provider_cost_usdt, price.billing_unit = cost, unit
                updated_costs.append(f"{slug}:{mode}:{resolution}")
            capability = (
                await db.execute(
                    select(ProviderModelCapability).where(
                        ProviderModelCapability.provider == "argolink",
                        ProviderModelCapability.model_id == model.id,
                        ProviderModelCapability.mode == mode,
                        ProviderModelCapability.resolution == resolution,
                    )
                )
            ).scalar_one_or_none()
            if capability is None:
                db.add(
                    ProviderModelCapability(
                        provider="argolink", model_id=model.id, mode=mode, resolution=resolution, is_active=True
                    )
                )
    await db.flush()
    return {
        "created_models": created,
        "updated_procurement": updated_costs,
        "retail_prices_changed": False,
        "manual_procurement_review": OBSERVATIONS["manual_procurement_review"],
        "reviewed_revision": CATALOG["revision"],
    }
