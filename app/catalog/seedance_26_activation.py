"""Seedance 2.6 scoped activation; requires a separately reviewed receipt manifest."""

import hashlib
import json
from decimal import Decimal
from uuid import UUID

from sqlalchemy import exists, select

from app.accounts.models import Partner
from app.catalog.margin_policy import minimum_partner_price
from app.catalog.models import Model, PartnerPrice, PartnerPriceSnapshot
from app.catalog.router import enable_model
from app.catalog.seedance_26_pricing import PLANNED_GROSS_MARGIN, seedance_26_price_plan, seedance_26_usage
from app.catalog.seedance_26_registration import require_matching_catalog
from app.catalog.video_edit_pricing import published_new_partner_rate
from app.contracts.registry import MODELS, OPERATOR_BLOCKLIST, SEEDANCE_26, SEEDANCE_26_FAMILY, SEEDANCE_26_FLASH
from app.providers.models import ProviderModelCapability


def checked_release_evidence(raw: bytes, *, model_slug: str = SEEDANCE_26) -> None:
    if model_slug not in SEEDANCE_26_FAMILY:
        raise ValueError("unrecognized_seedance_26_model")
    contract = MODELS[model_slug]
    digest = bytes(contract.get("activation_evidence_sha256_bytes") or ())
    if model_slug in OPERATOR_BLOCKLIST or contract.get("publication_blocker") or len(digest) != 32:
        raise ValueError("seedance_26_activation_not_reviewed")
    if not raw or len(raw) > 16_384 or hashlib.sha256(raw).digest() != digest:
        raise ValueError("seedance_26_evidence_digest_mismatch")
    evidence = json.loads(raw, parse_float=Decimal)
    if evidence.get("model") != model_slug or evidence.get("source") != "authenticated_provider_usage":
        raise ValueError("seedance_26_bad_evidence_source")
    receipts = evidence.get("receipts")
    expected_count = 4 if model_slug == SEEDANCE_26_FLASH else 2
    if not isinstance(receipts, list) or len(receipts) != expected_count or any(
        not isinstance(row, dict) for row in receipts
    ):
        raise ValueError("seedance_26_missing_mode_evidence")
    if {row.get("mode") for row in receipts} != {"default", "video_input"}:
        raise ValueError("seedance_26_missing_mode_evidence")
    if model_slug == SEEDANCE_26_FLASH and {
        (row.get("mode"), row.get("resolution")) for row in receipts
    } != {(mode, tier) for mode in ("default", "video_input") for tier in ("720p", "1080p")}:
        raise ValueError("seedance_26_flash_missing_tier_evidence")
    ids = set()
    for row in receipts:
        identifier = str(UUID(row["request_id"]))
        if identifier in ids or row.get("status") != "done":
            raise ValueError("seedance_26_invalid_receipt_identity")
        ids.add(identifier)
        output = row["requested_duration"]
        has_video_input = row["mode"] == "video_input"
        seconds = Decimal(seedance_26_usage(
            row["usage"], reserved=int(output) + (30 if has_video_input else 0),
            output_seconds=output, has_video_input=has_video_input,
        ))
        procurement = contract["procurement"]
        prices = (procurement["video_input_tiers"] if has_video_input
                  else {tier["label"]: tier["price"] for tier in procurement["tiers"]})
        if row.get("resolution") not in prices:
            raise ValueError("seedance_26_invalid_receipt_resolution")
        raw_cost = row.get("settled_provider_cost_usd")
        if raw_cost is None:
            if row.get("cost_evidence") != "catalog_inferred":
                raise ValueError("seedance_26_cost_evidence_unspecified")
        elif row.get("cost_evidence") == "account_receipt" and isinstance(raw_cost, str):
            cost = Decimal(raw_cost)
            if not cost.is_finite() or cost != prices[row["resolution"]] * seconds:
                raise ValueError("seedance_26_settled_cost_mismatch")
        else:
            raise ValueError("seedance_26_invalid_settled_receipt")


async def activate_seedance_26(
    db, *, fx: Decimal, live: dict, evidence: bytes, model_slug: str = SEEDANCE_26,
) -> dict:
    checked_release_evidence(evidence, model_slug=model_slug)
    require_matching_catalog(live, model_slug=model_slug)
    model = await db.scalar(select(Model).where(Model.slug == model_slug).with_for_update())
    if model is None or model.modality != "video" or model.status not in {"disabled", "production"}:
        raise ValueError("seedance_26_not_staged")
    live_already = model.status == "production"
    plan = seedance_26_price_plan(fx, model_slug=model_slug)
    expected = {(row["mode"], row["resolution"]): row for row in plan}
    prices = list(await db.scalars(select(PartnerPrice).where(PartnerPrice.model_id == model.id).with_for_update()))
    caps = list(await db.scalars(select(ProviderModelCapability).where(
        ProviderModelCapability.model_id == model.id,
    ).with_for_update()))
    if {(price.mode, price.resolution) for price in prices} != set(expected) or {
        (cap.mode, cap.resolution) for cap in caps
    } != set(expected) or len(caps) != len(expected):
        raise ValueError("seedance_26_price_or_route_coverage_not_exact")
    for price in prices:
        row = expected[price.mode, price.resolution]
        cost = Decimal(row["catalog_cost_usd"])
        floor = minimum_partner_price(Decimal(0), cost, fx, PLANNED_GROSS_MARGIN)
        if (
            price.billing_unit != "second" or price.provider_cost_usdt != cost
            or price.price_rub < floor or published_new_partner_rate(price) < floor
        ):
            raise ValueError("seedance_26_price_below_reviewed_floor")
        below_floor = await db.scalar(select(PartnerPriceSnapshot.partner_id).where(
            PartnerPriceSnapshot.partner_price_id == price.id,
            PartnerPriceSnapshot.price_rub < floor,
        ).limit(1))
        if below_floor is not None:
            raise ValueError("seedance_26_partner_snapshot_below_reviewed_floor")
        missing_snapshot = await db.scalar(select(Partner.id).where(
            Partner.status != "deleted",
            ~exists().where(
                PartnerPriceSnapshot.partner_id == Partner.id,
                PartnerPriceSnapshot.partner_price_id == price.id,
            ),
        ).limit(1))
        if missing_snapshot is not None:
            raise ValueError("seedance_26_partner_snapshot_missing")
    for cap in caps:
        row = expected[cap.mode, cap.resolution]
        if (
            cap.provider != "argolink" or cap.billing_unit != "second"
            or cap.provider_cost_ceiling_usdt != Decimal(row["catalog_cost_usd"])
            or cap.is_active != live_already
        ):
            raise ValueError("seedance_26_unexpected_route_state")
    if not live_already:
        for cap in caps:
            cap.is_active = True
        # No general administrative route can claim this evidence. Mark it
        # only after the manifest, pricing and inactive routes have all passed.
        model.has_provider_integration = model.has_public_docs = model.has_successful_smoke = True
        await db.flush()
        await enable_model(model_slug, db)
    return {"model": model_slug, "status": model.status, "active_routes": len(caps), "prices": len(prices)}
