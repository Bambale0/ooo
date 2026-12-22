"""Bounded operator-only cross-check. Never output identifiers, customer rows or monetary amounts."""

import argparse
import asyncio
import csv
import json
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO
from time import monotonic

from fastapi import Response
from sqlalchemy import text

from app.infrastructure.database import SessionLocal
from app.reporting.growth import (
    _cohort_query,
    _normalize_range,
    _utc,
    funnel_csv,
    growth_economics,
    growth_funnel,
    growth_milestones,
    insights,
    reconcile,
)
from app.reporting.growth_metrics import EVENTS
from app.reporting.sales import sales_report

MAX_CHECK = 100


def indexed(rows, expected):
    by_id = {r["partner_id"]: r for r in rows}
    if len(by_id) != expected or len(rows) != expected:
        raise ValueError("coverage")
    return by_id


async def check_window(db, start, end, cutoff, *, limit=25):
    start, end, cutoff = _normalize_range(start, end, cutoff)
    if not 1 <= limit <= MAX_CHECK or end - start > timedelta(days=31) or cutoff - start > timedelta(days=93):
        raise ValueError("window")
    clock = monotonic()
    owners = (await db.execute(_cohort_query(start, end).limit(MAX_CHECK + 1))).all()
    if len(owners) > MAX_CHECK:
        raise ValueError("narrow cohort")
    errors = set()

    def compare(group, left, right):
        if left != right:
            errors.add(group)

    dates = start, end, cutoff
    funnel = await growth_funnel(db, *dates)
    stats = await insights(db, Response(), *dates)
    ledger = await reconcile(db, Response(), *dates, batch_days=31)
    for result in (funnel, stats, ledger):
        compare("version", result["definition_version"], 1)
    compare("ledger", ledger["discrepancies"], [])
    compare("counts", stats["counts"], {k: v for k, v in funnel["counts"].items() if k != "topup_credited"})
    compare("registrations", funnel["counts"]["partner_registered"], len(owners))
    export = await funnel_csv(db, *dates)
    rows = list(csv.reader(StringIO(export.body.decode())))
    expected = [["section", "metric", "value"], ["meta", "definition_version", "1"]]
    expected.extend(["meta", key, _utc(funnel[key])] for key in ("cohort_from", "cohort_to", "as_of"))
    for section in ("counts", "cash", "data_quality", "activation"):
        expected.extend([section, k, str(v)] for k, v in funnel[section].items())
    compare("csv", rows, expected)

    cards, details = [], []
    cursor = None
    page_ms, page_totals = [], []
    for _ in range(max(1, (len(owners) + limit - 1) // limit)):
        then = monotonic()
        sales = await sales_report(db, *dates, cursor, limit)
        page_ms.append(round(1000 * (monotonic() - then)))
        milestones = await growth_milestones(db, *dates, cursor, limit)
        for result in (sales, milestones):
            compare("version", result["definition_version"], 1)
        compare("counts", sales["counts"], stats["counts"])
        compare("registrations", sales["registered"], len(owners))
        page_totals.append(Decimal(sales["settled_rub"]))
        compare("timings", sales["time_seconds"], stats["time_seconds"])
        compare("repeat", sales["repeat_purchase"], stats["repeat"])
        compare("cursor", sales["next_cursor"], milestones["next_cursor"])
        cards.extend(sales["items"])
        details.extend(milestones["items"])
        cursor = sales["next_cursor"]
        if cursor is None:
            break
    compare("cursor", cursor, None)
    card_map = indexed(cards, len(owners))
    events = indexed(details, len(owners))
    if set(card_map) != set(events) or set(events) != {owner.id for owner in owners}:
        raise ValueError("coverage")
    stages = Counter()
    for pid, card in card_map.items():
        event = events[pid]
        compare("registration_time", card["created_at"], event["registered_at"])
        for name in EVENTS:
            compare("milestones", card[name + "_at"], event[name]["occurred_at"] if event[name] else None)
        if event["first_api_key_created"]:
            stages[card["stage"]] += 1
        econ = await growth_economics(db, start, cutoff, pid)
        compare("version", econ["definition_version"], 1)
        for key in ("settled", "settled_rub", "unverified", "missing_snapshots", "margin_usdt"):
            compare("economics", card[key], econ[key])
    compare("activation", stages, Counter(funnel["activation"]))
    compare("settled", set(page_totals), {sum((Decimal(c["settled_rub"]) for c in cards), Decimal(0))})
    for key in ("gross_credited_rub", "refunds_rub"):
        total = sum((Decimal(card[key]) for card in cards), Decimal(0))
        compare("cash", total, Decimal(funnel["cash"][key]))
    return {
        "definition_version": 1, "cohort_from": _utc(start), "cohort_to": _utc(end), "as_of": _utc(cutoff),
        "registrations": len(owners), "pages": len(page_ms), "max_sales_ms": max(page_ms),
        "elapsed_ms": round(1000 * (monotonic() - clock)), "discrepancies": sorted(errors),
        "quality": funnel["data_quality"], "invalid_intervals": stats["invalid_intervals"],
        "unverified": sum(c["unverified"] for c in cards),
        "missing_snapshots": sum(c["missing_snapshots"] for c in cards),
        "unknown_source": sum(c["source"] == "unknown" for c in cards),
    }


async def run(cutoff, days):
    async with SessionLocal() as db, asyncio.timeout(45):
        await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        await db.execute(text("SET LOCAL statement_timeout = '4s'"))
        await db.execute(text("SET LOCAL lock_timeout = '500ms'"))
        reports = [await check_window(db, cutoff - timedelta(days=d), cutoff, cutoff)
                   for d in sorted({7, 30, days})]
        await db.rollback()
    print(json.dumps(reports))
    return int(any(r["discrepancies"] for r in reports))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=datetime.fromisoformat, required=True)
    parser.add_argument("--custom-days", type=int, choices=range(1, 32), required=True)
    args = parser.parse_args()
    try:
        raise SystemExit(asyncio.run(run(args.as_of, args.custom_days)))
    except Exception as exc:
        raise SystemExit("Sales verification incomplete: " + type(exc).__name__) from None
