"""Publish only the explicitly reviewed provider smokes after a verified release.

Dry run by default: execute each admission transaction, then roll it back.
No provider generations, price overrides, deletions, or historical repricing.
"""

import argparse
import asyncio
import json
import os
import re
from decimal import ROUND_CEILING, Decimal

from fastapi import HTTPException
from sqlalchemy import exists, func, select

from app.accounts.models import Partner
from app.api.model_integration import model_document
from app.billing.fx import current_fx
from app.catalog.models import Model, PartnerPrice, PartnerPriceSnapshot
from app.catalog.procurement import supports_free_rate
from app.catalog.router import enable_model, update_model_enable_gates, upsert_price
from app.catalog.schemas import ModelEnableGateUpdate, PartnerPriceUpsert
from app.catalog.sync import effective_procurement, variants
from app.catalog.video_edit_pricing import published_new_partner_rate
from app.contracts.registry import MODELS, OBSERVATIONS, validate_request
from app.infrastructure.config import get_settings
from app.infrastructure.database import SessionLocal, engine
from app.providers.http_client import close_provider_http_clients, get_provider_http_client
from app.providers.models import ProviderModelCapability
from app.providers.router import upsert_provider_capability
from app.providers.schemas import ProviderCapabilityUpsert

REVIEWED_REVISION = "e227250750c791d1"
# Reviewed catalog revisions. A live revision change never waives the
# per-model endpoint, category and complete procurement equality checks.
REVIEWED_LIVE_REVISIONS = frozenset({REVIEWED_REVISION, "935ba1be1da55345"})
# Live native response and isolated model-level procurement reconciliation,
# 2026-12-03 UTC. Claude additionally exercised 5m/1h creation and cache reads.
REVIEWED_SMOKES = frozenset({
    "gpt-6-astra", "gpt-5.6-terra", "gpt-5.6-sol",
    "claude-opus-5", "claude-fable-5-1", "claude-fable-5", "claude-fable-5-2",
    "claude-haiku-5-5", "claude-opus-4-8", "claude-sonnet-5",
    "glm-5.1", "glm-5.2", "glm-5.3", "glm-5.3-flashx",
    "kimi-k2.6", "kimi-k2.7-code", "kimi-k3", "kimi-k3.1-pro", "kimi-k3.1-pro-highspeed",
    "deepseek-v4-pro", "deepseek-v4.1-flash",
    "gpt-image-2.5-flare", "gpt-image-2.6-flare", "gpt-image-2.6-sunburst",
    "seedream-5.0-flash", "gemini-omni-1.2-flash", "kling-4.0-flash", "magi-2",
    "gemini-4-argon", "gemini-4-carbon", "gemini-4-hydrogen", "gemini-4-neon",
})


class ReleaseBlocked(ValueError):
    """A model-specific failed release check, with a non-secret diagnostic code."""


def checked_contract(slug, live):
    if slug not in REVIEWED_SMOKES:
        raise ReleaseBlocked("no_reviewed_smoke")
    entry = MODELS.get(slug)
    if entry is None or entry.get("publication_blocker"):
        raise ReleaseBlocked("publication_blocked")
    if slug in OBSERVATIONS["manual_procurement_review"]:
        raise ReleaseBlocked("manual_procurement_review")
    if (
        live is None or entry.get("source_revision") != REVIEWED_REVISION
        or entry["category"] != live["category"]
        or entry["endpoint"] != live["endpoint"]
        or entry["procurement"] != effective_procurement(live)
    ):
        raise ReleaseBlocked("provider_contract_drift")
    return entry


async def release_model(db, slug, live):
    entry = checked_contract(slug, live)
    model = await db.scalar(select(Model).where(Model.slug == slug).with_for_update())
    if model is None:
        raise ReleaseBlocked("model_not_registered")
    if model.status == "production":
        return {"model": slug, "status": "already_production"}
    if model.status != "draft":
        raise ReleaseBlocked("non_draft_model")
    if model.modality != {"chat": "llm", "image": "image", "video": "video"}[entry["category"]]:
        raise ReleaseBlocked("modality_mismatch")

    required = {(mode, res, unit): cost for mode, res, unit, cost in variants(entry)}
    prices = list(await db.scalars(select(PartnerPrice).where(
        PartnerPrice.model_id == model.id,
    ).with_for_update()))
    actual = {(p.mode, p.resolution, p.billing_unit): p for p in prices}
    if not required or set(actual) - set(required):
        # Do not publish unreviewed dimensions or delete existing rate history.
        raise ReleaseBlocked("unexpected_price_dimensions")

    new_prices = 0
    for key in required.keys() - actual.keys():
        mode, tier, unit = key
        multiplier = entry.get("cache_write_1h_multiplier")
        input_price = actual.get(("input_tokens", "default", "million_tokens"))
        if required[key] == 0 and supports_free_rate(slug, mode, tier, unit):
            # The supplier explicitly advertises this token dimension as free.
            retail = Decimal("0.00")
        elif (
            mode == "cache_write_1h_tokens" and tier == "default" and unit == "million_tokens"
            and multiplier is not None and input_price is not None
        ):
            # A newly introduced hourly dimension follows the reviewed input
            # multiplier; no existing partner tariff is changed.
            retail = (input_price.price_rub * Decimal(str(multiplier))).quantize(
                Decimal("0.01"), rounding=ROUND_CEILING,
            )
        else:
            raise ReleaseBlocked("missing_reviewed_price")
        await upsert_price(PartnerPriceUpsert(
            model_slug=slug, mode=mode, resolution=tier, billing_unit=unit,
            provider_cost_usdt=required[key], price_rub=retail,
        ), db)
        new_prices += 1

    prices = list(await db.scalars(select(PartnerPrice).where(
        PartnerPrice.model_id == model.id,
    ).with_for_update()))
    actual = {(p.mode, p.resolution, p.billing_unit): p for p in prices}
    if set(actual) != set(required) or any(
        actual[key].provider_cost_usdt != cost for key, cost in required.items()
    ):
        raise ReleaseBlocked("stored_procurement_mismatch")

    fx = (await current_fx(db))["rate"]
    for p in prices:
        cost_rub = p.provider_cost_usdt * fx
        if p.price_rub < cost_rub or published_new_partner_rate(p) < cost_rub:
            raise ReleaseBlocked("negative_template_margin")
        below = await db.scalar(select(func.count()).select_from(PartnerPriceSnapshot).where(
            PartnerPriceSnapshot.partner_price_id == p.id,
            PartnerPriceSnapshot.price_rub < cost_rub,
        ))
        if below:
            raise ReleaseBlocked("negative_partner_margin")
        missing = await db.scalar(select(func.count()).select_from(Partner).where(
            Partner.status != "deleted",
            ~exists().where(
                PartnerPriceSnapshot.partner_id == Partner.id,
                PartnerPriceSnapshot.partner_price_id == p.id,
            ),
        ))
        if missing:
            raise ReleaseBlocked("missing_partner_price_snapshot")

    doc = model_document(slug, model.name, get_settings().public_api_base_url)
    native = entry.get("public_endpoint", entry["endpoint"]).removeprefix("/v1/")
    if not doc.examples or not any(protocol == native for protocol, _ in doc.examples):
        raise ReleaseBlocked("missing_native_documentation")
    for protocol, body in doc.examples:
        validate_request(protocol, body)

    caps = list(await db.scalars(select(ProviderModelCapability).where(
        ProviderModelCapability.model_id == model.id,
        ProviderModelCapability.provider == "argolink",
    ).with_for_update()))
    existing = {(c.mode, c.resolution): c for c in caps}
    new_caps = 0
    for mode, tier, _unit in required:
        current = existing.get((mode, tier))
        if current is not None:
            if not current.is_active:
                raise ReleaseBlocked("explicitly_disabled_provider_route")
            continue
        await upsert_provider_capability(ProviderCapabilityUpsert(
            provider="argolink", model_slug=slug, mode=mode, resolution=tier, is_active=True,
        ), db)
        new_caps += 1
    await update_model_enable_gates(slug, ModelEnableGateUpdate(
        has_provider_integration=True, has_public_docs=True, has_successful_smoke=True,
    ), db)
    await enable_model(slug, db)
    return {
        "model": slug, "status": "verified_for_publication",
        "new_price_dimensions": new_prices, "new_capabilities": new_caps,
    }


async def run(models, *, apply, revision):
    if apply and (
        not revision or not re.fullmatch(r"[0-9a-f]{40}", revision)
        or os.getenv("APP_REVISION") != revision
    ):
        raise SystemExit("apply requires the explicit deployed APP_REVISION")
    try:
        response = await get_provider_http_client("argolink").get("/api/catalog/v1/models?page_size=100")
        response.raise_for_status()
        data = json.loads(response.text, parse_float=Decimal)
        if data["revision"] not in REVIEWED_LIVE_REVISIONS:
            raise SystemExit("provider catalog revision changed; review required")
        live = {row["id"]: row for row in data["items"]}
        if len(live) != len(data["items"]):
            raise SystemExit("duplicate model IDs in provider catalog")
        rows = []
        for slug in models:
            async with SessionLocal() as db:
                try:
                    row = await release_model(db, slug, live.get(slug))
                    if apply:
                        await db.commit()
                    else:
                        await db.rollback()
                    if row["status"] == "verified_for_publication":
                        row["status"] = "production" if apply else "ready_dry_run"
                except ReleaseBlocked as exc:
                    await db.rollback()
                    row = {"model": slug, "status": "blocked", "reason": str(exc)}
                except HTTPException as exc:
                    await db.rollback()
                    row = {"model": slug, "status": "blocked", "reason": f"enable_gate_http_{exc.status_code}"}
                except Exception as exc:
                    await db.rollback()
                    row = {"model": slug, "status": "error", "reason": type(exc).__name__}
                rows.append(row)
        print(json.dumps({"applied": apply, "provider_revision": data["revision"], "models": rows}, indent=2))
    finally:
        await close_provider_http_clients()
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", choices=sorted(REVIEWED_SMOKES), default=sorted(REVIEWED_SMOKES))
    parser.add_argument("--apply", action="store_true", help="Commit each individually verified model")
    parser.add_argument("--revision", help="Exact deployed application SHA; required for --apply")
    args = parser.parse_args()
    asyncio.run(run(args.models, apply=args.apply, revision=args.revision))
