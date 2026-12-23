"""Scoped Qwen4-Max registration, with separate evidenced production activation."""

import argparse
import asyncio
import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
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

MODEL = "qwen4-max"
MARKUP = Decimal("1.30")
# SHA256 of the private, hashed-receipt usage summary from the two
# operator-authorized 2026-12-23 vision and sampled-frame smokes.
REVIEWED_SMOKE_SHA256 = "b54b6f0759be61cec15720feaae391eab2cc3c3dac945d9c8994db713fbcef48"  # pragma: allowlist secret


def check_smoke_evidence(raw: bytes) -> None:
    if len(raw) > 4096 or hashlib.sha256(raw).hexdigest() != REVIEWED_SMOKE_SHA256:
        raise ValueError("reviewed_qwen4_smoke_evidence_mismatch")


def price_plan(fx):
    fx = Decimal(fx)
    if not fx.is_finite() or fx <= 0:
        raise ValueError("invalid_fx")
    return [
        PartnerPriceUpsert(
            model_slug=MODEL, mode=mode, resolution=tier, billing_unit=unit,
            provider_cost_usdt=cost,
            price_rub=(cost * fx * MARKUP).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        )
        for mode, tier, unit, cost in variants(MODELS[MODEL])
    ]


def require_matching_catalog(live):
    entry = MODELS[MODEL]
    if (
        live.get("id") != MODEL or live.get("category") != entry["category"]
        or live.get("endpoint") != entry["endpoint"]
        or effective_procurement(live) != entry["procurement"]
        or any(live.get("text", {}).get(k) != v for k, v in {
            "context_tokens": 1_000_000, "max_input_tokens": 983_616,
            "max_output_tokens": 131_072, "images": True,
        }.items())
    ):
        raise ValueError("qwen4_max_provider_contract_drift")


async def register_draft(db, plan, fx, margin):
    model = await db.scalar(select(Model).where(Model.slug == MODEL).with_for_update())
    if model is None:
        model = Model(
            slug=MODEL, name="Qwen4-Max", modality="llm", status="draft",
            has_provider_integration=True, has_public_docs=True, has_successful_smoke=False,
        )
        db.add(model)
        await db.flush()
    if model.status != "draft" or model.modality != "llm" or model.has_successful_smoke:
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
        new_rate = minimum_partner_price(payload.price_rub, payload.provider_cost_usdt, fx, margin)
        if existing is None:
            await upsert_price(payload, db)
        elif (existing.price_rub, existing.new_partner_price_rub, existing.provider_cost_usdt,
              existing.billing_unit) != (payload.price_rub, new_rate,
                                         payload.provider_cost_usdt, payload.billing_unit):
            raise ValueError("existing_price_requires_review")
        cap = cap_map.get(key)
        if cap is None:
            # Token procurement is accounted via the reviewed tariff. Capability
            # ceilings are reserved for image/video priced dimensions.
            await upsert_provider_capability(ProviderCapabilityUpsert(
                provider="argolink", model_slug=MODEL, mode=payload.mode,
                resolution=payload.resolution, is_active=True,
            ), db)
        elif (cap.provider, cap.is_active, cap.billing_unit, cap.provider_cost_ceiling_usdt) != (
            "argolink", True, None, None,
        ):
            raise ValueError("existing_provider_route_requires_review")
    await db.flush()
    return model


async def activate_draft(db, plan, fx, margin, evidence):
    check_smoke_evidence(evidence)
    model = await db.scalar(select(Model).where(Model.slug == MODEL).with_for_update())
    if model is None or model.modality != "llm" or model.status != "draft":
        raise ValueError("qwen4_activation_requires_registered_draft")
    await register_draft(db, plan, fx, margin)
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
            "/api/catalog/v1/models?category=chat&page_size=100",
        )
        response.raise_for_status()
        data = json.loads(response.text, parse_float=Decimal)
        matches = [item for item in data["items"] if item["id"] == MODEL]
        if len(matches) != 1:
            raise ValueError("provider_model_missing_or_duplicate")
        require_matching_catalog(matches[0])
        async with SessionLocal() as db:
            fx = (await current_fx(db))["rate"]
            margin = get_settings().new_partner_min_gross_margin
            plan = price_plan(fx)
            if activate:
                await activate_draft(db, plan, fx, margin, evidence)
            else:
                await register_draft(db, plan, fx, margin)
            if apply or activate:
                await db.commit()
            else:
                await db.rollback()
        print(json.dumps({
            "applied": apply or activate, "model": MODEL, "production_enabled": activate,
            "prices": [
                {**p.model_dump(mode="json"), "new_partner_price_rub": str(minimum_partner_price(
                    p.price_rub, p.provider_cost_usdt, fx, margin,
                ))}
                for p in plan
            ],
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
