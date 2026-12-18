"""Print the Seedance 2.6 no-reference price plan. This command never applies it."""

import argparse
import asyncio
import json
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException

from app.catalog.seedance_26_pricing import PLANNED_GROSS_MARGIN, seedance_26_no_reference_plan
from app.contracts.registry import SEEDANCE_26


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fx", help="Calculate offline with this explicit RUB/USDT example rate.")
    args = parser.parse_args()
    try:
        fx, source = (Decimal(args.fx), "explicit_example") if args.fx is not None else asyncio.run(project_fx())
        proposals = seedance_26_no_reference_plan(fx)
    except (InvalidOperation, HTTPException) as exc:
        parser.error(exc.detail if isinstance(exc, HTTPException) else "invalid_fx_rate")
    print(json.dumps({
        "model": SEEDANCE_26,
        "applied": False,
        "production_enabled": False,
        "gross_margin": str(PLANNED_GROSS_MARGIN),
        "rub_per_usdt": str(fx),
        "fx_source": source,
        "reference_video": "rate_unverified_not_in_plan",
        "proposals": proposals,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
