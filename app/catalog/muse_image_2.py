"""Register Muse Image 2 as a draft; separately activate with verified smoke evidence."""

import argparse
import asyncio
import hashlib
import json
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.billing.fx import current_fx
from app.catalog.margin_policy import minimum_partner_price
from app.catalog.models import Model, PartnerPrice
from app.catalog.router import enable_model, upsert_price
from app.catalog.schemas import PartnerPriceUpsert
from app.catalog.sync import effective_procurement, variants
from app.contracts.registry import MODELS
from app.infrastructure.config import get_settings
from app.providers.http_client import close_provider_http_clients, get_provider_http_client
from app.providers.models import ProviderModelCapability
from app.providers.router import upsert_provider_capability
from app.providers.schemas import ProviderCapabilityUpsert

MODEL = "muse-image-2"
RETAIL = Decimal("1.50")
# Digest of the receipt summary from the two authorized 2026-12-23 smokes.
# Raw provider request identifiers are never committed. Cost evidence is
# an observed shared-key delta plus the reviewed catalog, not an itemized invoice.
REVIEWED_SMOKE_SHA256 = "11b2bc1fe599184db426706c041c5f9813d5e46b8eb74714fa767a2b831496fe"  # pragma: allowlist secret


def check_smoke_evidence(raw: bytes) -> None:
    if len(raw) > 4096 or hashlib.sha256(raw).hexdigest() != REVIEWED_SMOKE_SHA256:
        raise ValueError("reviewed_muse_smoke_evidence_mismatch")



def price_plan(fx, margin):
    result = []
    for mode, tier, unit, cost in variants(MODELS[MODEL]):
        if minimum_partner_price(RETAIL, cost, fx, margin) != RETAIL:
            raise ValueError("reviewed_muse_price_below_margin")
        result.append(PartnerPriceUpsert(
            model_slug=MODEL, mode=mode, resolution=tier, billing_unit=unit,
            provider_cost_usdt=cost, price_rub=RETAIL,
        ))
    return result


def require_matching_catalog(live):
    entry = MODELS[MODEL]
    provider_profile = {k: v for k, v in entry["image"].items() if k not in {
        "request_fields", "custom_size", "provider_selected_dimensions",
    }}
    if (
        live.get("id") != MODEL or live.get("category") != entry["category"]
        or live.get("endpoint") != entry["endpoint"]
        or effective_procurement(live) != entry["procurement"]
        or live.get("image") != provider_profile
    ):
        raise ValueError("muse_image_2_provider_contract_drift")


async def register_draft(db, plan):
    model = await db.scalar(select(Model).where(Model.slug == MODEL).with_for_update())
    if model is None:
        model = Model(
            slug=MODEL, name="Muse Image 2", modality="image", status="draft",
            has_provider_integration=True, has_public_docs=True, has_successful_smoke=False,
        )
        db.add(model)
        await db.flush()
    if model.status != "draft" or model.modality != "image" or model.has_successful_smoke:
        raise ValueError("refusing_non_draft_or_smoked_model")
    prices = list(await db.scalars(select(PartnerPrice).where(
        PartnerPrice.model_id == model.id,
    ).with_for_update()))
    caps = list(await db.scalars(select(ProviderModelCapability).where(
        ProviderModelCapability.model_id == model.id,
    ).with_for_update()))
    expected = {(p.mode, p.resolution) for p in plan}
    price_map = {(p.mode, p.resolution): p for p in prices}
    cap_map = {(c.mode, c.resolution): c for c in caps}
    if set(price_map) - expected or set(cap_map) - expected or len(cap_map) != len(caps):
        raise ValueError("unexpected_existing_dimensions")
    for payload in plan:
        key = (payload.mode, payload.resolution)
        existing = price_map.get(key)
        if existing is None:
            await upsert_price(payload, db)
        elif (existing.price_rub, existing.new_partner_price_rub, existing.provider_cost_usdt,
              existing.billing_unit) != (RETAIL, RETAIL, payload.provider_cost_usdt, payload.billing_unit):
            raise ValueError("existing_price_requires_review")
        cap = cap_map.get(key)
        if cap is None:
            await upsert_provider_capability(ProviderCapabilityUpsert(
                provider="argolink", model_slug=MODEL, mode=payload.mode,
                resolution=payload.resolution, is_active=True,
                provider_cost_ceiling_usdt=payload.provider_cost_usdt,
                billing_unit=payload.billing_unit,
            ), db)
        elif (cap.provider, cap.is_active, cap.billing_unit, cap.provider_cost_ceiling_usdt) != (
            "argolink", True, payload.billing_unit, payload.provider_cost_usdt,
        ):
            raise ValueError("existing_provider_route_requires_review")
    await db.flush()
    return model


async def activate_draft(db, plan, evidence):
    check_smoke_evidence(evidence)
    # Re-check all rates and routes without altering an existing published model.
    model = await db.scalar(select(Model).where(Model.slug == MODEL).with_for_update())
    if model is None or model.modality != "image" or model.status != "draft":
        raise ValueError("muse_activation_requires_registered_draft")
    await register_draft(db, plan)
    model.has_successful_smoke = True
    await db.flush()
    await enable_model(MODEL, db)
    return model


async def run(*, apply=False, activate=False, smoke_evidence=None):
    from app.infrastructure.database import SessionLocal, engine

    if activate and not smoke_evidence:
        raise ValueError("reviewed_smoke_evidence_required")
    evidence = await asyncio.to_thread(Path(smoke_evidence).read_bytes) if activate else None
    if activate:
        check_smoke_evidence(evidence)

    try:
        response = await get_provider_http_client("argolink").get(
            "/api/catalog/v1/models?category=image&page_size=100",
        )
        response.raise_for_status()
        data = json.loads(response.text, parse_float=Decimal)
        matches = [item for item in data["items"] if item["id"] == MODEL]
        if len(matches) != 1:
            raise ValueError("provider_model_missing_or_duplicate")
        require_matching_catalog(matches[0])
        async with SessionLocal() as db:
            fx = (await current_fx(db))["rate"]
            plan = price_plan(fx, get_settings().new_partner_min_gross_margin)
            if activate:
                await activate_draft(db, plan, evidence)
            else:
                await register_draft(db, plan)
            if apply or activate:
                await db.commit()
            else:
                await db.rollback()
        print(json.dumps({
            "applied": apply or activate, "model": MODEL, "production_enabled": activate,
            "prices": [p.model_dump(mode="json") for p in plan],
        }, indent=2))
    finally:
        await close_provider_http_clients()
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--apply", action="store_true", help="Register draft and reviewed rates")
    actions.add_argument("--activate", action="store_true", help="Enable registered draft after reviewed SDK release")
    parser.add_argument("--smoke-evidence", help="Verified private receipt summary, required for activation")
    args = parser.parse_args()
    asyncio.run(run(apply=args.apply, activate=args.activate, smoke_evidence=args.smoke_evidence))
