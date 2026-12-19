"""Validate the scoped Seedance 2.6 release in a rollback transaction by default."""

import argparse
import asyncio
import json
import os
import re
from decimal import Decimal
from pathlib import Path

from app.billing.fx import current_fx
from app.catalog.seedance_26_activation import activate_seedance_26, checked_release_evidence
from app.contracts.registry import SEEDANCE_26, SEEDANCE_26_FAMILY
from app.infrastructure.database import SessionLocal, engine
from app.providers.http_client import close_provider_http_clients, get_provider_http_client


async def run(evidence: bytes, *, apply: bool, model_slug: str = SEEDANCE_26) -> None:
    # Failed or unreviewed evidence must not even perform the network lookup.
    checked_release_evidence(evidence, model_slug=model_slug)
    try:
        response = await get_provider_http_client("argolink").get(
            "/api/catalog/v1/models?page_size=100", headers={"Cache-Control": "no-cache"},
        )
        response.raise_for_status()
        items = [row for row in json.loads(response.text, parse_float=Decimal)["items"] if row["id"] == model_slug]
        if len(items) != 1:
            raise ValueError("seedance_26_catalog_entry_not_unique")
        async with SessionLocal() as db:
            fx = (await current_fx(db))["rate"]
            report = await activate_seedance_26(db, fx=fx, live=items[0], evidence=evidence, model_slug=model_slug)
            if apply:
                await db.commit()
            else:
                await db.rollback()
        print(json.dumps({**report, "applied": apply, "dry_run_rolled_back": not apply}))
    finally:
        await close_provider_http_clients()
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-file", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--revision", help="Exact deployed app revision (required to apply).")
    parser.add_argument("--model", default=SEEDANCE_26, choices=sorted(SEEDANCE_26_FAMILY))
    args = parser.parse_args()
    if args.apply and (
        not args.revision or not re.fullmatch(r"[a-f0-9]{40}", args.revision)
        or args.revision != os.getenv("APP_REVISION")
    ):
        parser.error("apply requires the explicit deployed APP_REVISION")
    with args.evidence_file.open("rb") as handle:
        evidence = handle.read(16_385)
    asyncio.run(run(evidence, apply=args.apply, model_slug=args.model))


if __name__ == "__main__":
    main()
