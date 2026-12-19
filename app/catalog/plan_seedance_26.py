"""Preview Seedance 2.6 pricing or explicitly stage disabled catalog rows."""

import argparse
import asyncio
import json
import os
import re
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException

from app.catalog.seedance_26_pricing import PLANNED_GROSS_MARGIN, seedance_26_price_plan
from app.contracts.registry import SEEDANCE_26, SEEDANCE_26_FAMILY


async def project_fx() -> tuple[Decimal, str]:
    from app.billing.fx import current_fx
    from app.infrastructure.database import SessionLocal, engine

    try:
        # current_fx only reads the persisted policy; no transaction is committed.
        async with SessionLocal() as db:
            snapshot = await current_fx(db)
            return snapshot["rate"], snapshot["source"]
    finally:
        await engine.dispose()


async def stage_disabled(model_slug: str = SEEDANCE_26) -> tuple[Decimal, str, dict]:
    from app.billing.fx import current_fx
    from app.catalog.seedance_26_registration import register_disabled_seedance_26
    from app.infrastructure.database import SessionLocal, engine
    from app.providers.http_client import close_provider_http_clients, get_provider_http_client

    try:
        # GET only. Exact model/cost contract must still match at staging time.
        response = await get_provider_http_client("argolink").get(
            "/api/catalog/v1/models?page_size=100", headers={"Cache-Control": "no-cache"},
        )
        response.raise_for_status()
        items = [row for row in json.loads(response.text, parse_float=Decimal)["items"] if row["id"] == model_slug]
        if len(items) != 1:
            raise ValueError("seedance_26_catalog_entry_not_unique")
        async with SessionLocal() as db, db.begin():
            fx = await current_fx(db)
            result = await register_disabled_seedance_26(db, fx=fx["rate"], live=items[0], model_slug=model_slug)
            return fx["rate"], fx["source"], result
    finally:
        await close_provider_http_clients()
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fx", help="Calculate offline with this explicit RUB/USDT example rate.")
    parser.add_argument("--include-video-input", action="store_true", help="Include reviewed catalog input-mode rates.")
    parser.add_argument("--register-disabled", action="store_true", help="Write disabled rows; never enable a route.")
    parser.add_argument("--revision", help="Exact deployed app revision (required to stage rows).")
    parser.add_argument("--model", default=SEEDANCE_26, choices=sorted(SEEDANCE_26_FAMILY))
    args = parser.parse_args()
    if args.register_disabled and (
        args.fx is not None or not args.revision or not re.fullmatch(r"[a-f0-9]{40}", args.revision)
        or args.revision != os.getenv("APP_REVISION")
    ):
        parser.error("disabled registration requires deployed APP_REVISION and persisted project FX")
    try:
        state = None
        if args.register_disabled:
            fx, source, state = asyncio.run(stage_disabled(args.model))
        else:
            fx, source = (Decimal(args.fx), "explicit_example") if args.fx is not None else asyncio.run(project_fx())
        proposals = seedance_26_price_plan(
            fx, include_video_input=args.include_video_input or args.register_disabled, model_slug=args.model,
        )
    except (InvalidOperation, HTTPException, ValueError) as exc:
        parser.error(exc.detail if isinstance(exc, HTTPException) else str(exc))
    print(json.dumps({
        "model": args.model,
        "applied": args.register_disabled,
        "registration": state,
        "production_enabled": False,
        "gross_margin": str(PLANNED_GROSS_MARGIN),
        "rub_per_usdt": str(fx),
        "fx_source": source,
        "reference_video": "catalog_rate_reviewed_account_settlement_pending",
        "proposals": proposals,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
