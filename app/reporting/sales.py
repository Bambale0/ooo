"""Owner cohort cards. Keep cash, delivered results and settlement evidence distinct."""

from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, func, select

from app.api.dependencies import DbSession, require_admin
from app.infrastructure.config import get_settings
from app.reporting.growth import (
    _cohort_query,
    _money,
    _normalize_range,
    _sources,
    _sum_flag,
    _usage_query,
    _utc,
    _verified_usage,
)
from app.reporting.growth_metrics import _aware, summarize

router = APIRouter(prefix="/reporting/growth", dependencies=[Depends(require_admin)], include_in_schema=False)
Priority = Literal["no_key", "no_recorded_attempt", "attempt_without_success", "unverified_completion",
                   "verified_success", "paid_without_success", "inactive"]
MAX_PARTNERS = 5000


def _facts(cohort, cutoff):
    keys, attempts, success, credits, proven, refunds = _sources(cohort, cutoff, include_attempts=True)

    def group(source, *columns):
        return select(source.c.partner_id, *columns).group_by(source.c.partner_id).cte()

    numbered = select(proven, func.row_number().over(
        partition_by=proven.c.partner_id, order_by=(proven.c.occurred_at, proven.c.id)
    ).label("seq")).cte()
    groups = [
        group(keys, func.min(keys.c.occurred_at).label("first_api_key_created_at")),
        group(attempts, func.count().label("attempts"),
              _sum_flag(and_(attempts.c.completed, attempts.c.completed_at.is_(None))).label("gaps")),
        group(success, func.min(success.c.occurred_at).label("first_api_success_at"),
              func.min(success.c.occurred_at).filter(success.c.paid == 1).label("first_paid_api_success_at"),
              func.max(success.c.occurred_at).label("last_success_at")),
        group(credits, _sum_flag(credits.c.proven == 0).label("credit_gaps")),
        group(numbered, func.min(numbered.c.occurred_at).label("first_topup_credited_at"),
              func.min(numbered.c.occurred_at).filter(numbered.c.seq == 2).label("repeat_topup_credited_at"),
              func.sum(numbered.c.amount).label("gross")),
        group(refunds, func.sum(refunds.c.amount).filter(refunds.c.proven == 1).label("refunds"),
              _sum_flag(refunds.c.proven == 0).label("refund_gaps")),
    ]
    query = select(cohort).select_from(cohort)
    for group_table in groups:
        query = query.outerjoin(group_table, group_table.c.partner_id == cohort.c.id).add_columns(
            *list(group_table.c)[1:]
        )
    return query.order_by(cohort.c.id)


def _card(row, cutoff):
    last = row["last_success_at"]
    if last:
        stage = "verified_success"
    elif not row["first_api_key_created_at"]:
        stage = "no_key"
    elif not row["attempts"]:
        stage = "no_recorded_attempt"
    elif row["gaps"]:
        stage = "unverified_completion"
    else:
        stage = "attempt_without_success"
    priority = stage
    if row["gross"] and not last:
        priority = "paid_without_success"
    elif last and _aware(last) <= cutoff - timedelta(days=get_settings().sales_inactive_days):
        priority = "inactive"
    return {
        "partner_id": row["id"], "stage": stage, "priority": priority, "source": "unknown",
        **{k: _utc(v) if v else None for k, v in row.items() if k.endswith("_at")},
        "gross_credited_rub": _money(row["gross"]), "refunds_rub": _money(row["refunds"]),
        "quality": {k: row[k] or 0 for k in ("gaps", "credit_gaps", "refund_gaps")},
        "settled": 0, "unverified": 0, "missing_snapshots": 0,
        "amount": Decimal(0), "margin": Decimal(0),
    }


async def sales_report(db, start, end, cutoff, cursor=None, limit=25, priority=None):
    if not get_settings().founder_sales_enabled:
        raise HTTPException(404)
    start, end, cutoff = _normalize_range(start, end, cutoff)
    if cutoff - start > timedelta(days=93):
        raise HTTPException(422, "sales_window_too_large")
    cohort = _cohort_query(start, end).order_by("id").limit(MAX_PARTNERS + 1).cte()
    facts = (await db.execute(_facts(cohort, cutoff))).mappings().all()
    if len(facts) > MAX_PARTNERS:
        raise HTTPException(422, "narrow_sales_cohort")
    cards = {r["id"]: _card(r, cutoff) for r in facts}
    totals = Decimal(0)
    usage = _usage_query(start, cutoff, cohort=cohort)
    usage = usage.order_by(*list(usage.selected_columns)[-2:])
    retention = {f"D{d}": {"eligible": 0, "converted": 0} for d in (7, 30)}
    rows = await db.stream(usage.execution_options(yield_per=500))
    try:
        async for *proof, pid, posted in rows:
            card = cards.get(pid)
            if card is None:
                raise HTTPException(409, "cohort_changed")
            if not _verified_usage(*proof):
                card["unverified"] += 1
                continue
            charge, fx, cost = proof[-3:]
            card["settled"] += 1
            card["amount"] += charge
            totals += charge
            if not fx or fx < 0 or cost is None or cost < 0:
                card["missing_snapshots"] += 1
            else:
                card["margin"] += charge / fx - cost
            posted = _aware(posted)
            first = card.setdefault("first", posted)
            for d in (7, 30):
                if first + timedelta(days=d + 1) <= cutoff:
                    bucket = retention[f"D{d}"]
                    if card["settled"] == 1:
                        bucket["eligible"] += 1
                    if (posted - first).days == d and not card.get(f"D{d}"):
                        bucket["converted"] += 1
                        card[f"D{d}"] = True
    finally:
        await rows.close()
    items = []
    for pid, card in cards.items():
        if (cursor and pid <= str(cursor)) or (priority and card["priority"] != priority):
            continue
        amount, margin = card.pop("amount"), card.pop("margin")
        card.pop("first", None)
        card["settled_rub"] = _money(amount)
        card["share_percent"] = f"{100 * amount / totals:.2f}" if totals else None
        complete = card["settled"] and not card["unverified"] and not card["missing_snapshots"]
        card["margin_usdt"] = f"{margin:.6f}" if complete else None
        items.append(card)
        if len(items) > limit:
            break
    metrics = summarize(facts, cutoff)
    return {
        "definition_version": 1, "cohort_from": start, "cohort_to": end, "as_of": cutoff,
        "registered": len(cards), "counts": metrics["counts"], "time_seconds": metrics["time_seconds"],
        "repeat_purchase": metrics["repeat"], "usage_retention": retention, "settled_rub": _money(totals),
        "queues": Counter(c["priority"] for c in cards.values()), "items": items[:limit],
        "next_cursor": items[limit - 1]["partner_id"] if len(items) > limit else None,
    }


@router.get("/sales")
async def sales(db: DbSession, response: Response, cohort_from: datetime, cohort_to: datetime,
                as_of: datetime, cursor: UUID | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 25,
                priority: Priority | None = None):
    response.headers["Cache-Control"] = "private, no-store"
    return await sales_report(db, cohort_from, cohort_to, as_of, cursor, limit, priority)
