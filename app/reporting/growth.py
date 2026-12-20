"""Read-only GROWTH-01 projection from committed partner, outcome and ledger records.

One SQL statement provides a consistent snapshot without adding writes/locks to the
payment or inference paths. Historical uncertainty is reported, not fabricated.
"""

import csv
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import StringIO
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.models import ApiKey, Partner
from app.api.dependencies import DbSession, require_admin
from app.billing.funding import BY_NOTE, PAYMENT_NOTES
from app.billing.models import LedgerEntry
from app.generations.models import Generation
from app.infrastructure.metrics import GROWTH_RECONCILIATION_BATCHES, GROWTH_RECONCILIATION_QUERY_SECONDS
from app.media.models import MediaAsset
from app.payments.models import PaymentInvoice, PaymentRefund
from app.reporting.growth_metrics import EVENTS, summarize

router = APIRouter(prefix="/reporting/growth", dependencies=[Depends(require_admin)], include_in_schema=False)


def _sum_flag(predicate):
    return func.coalesce(func.sum(case((predicate, 1), else_=0)), 0)


def _money(amount) -> str:
    return str(Decimal(amount or 0).quantize(Decimal("0.01")))


def _ledger_proof(source_id, partner_id, *, prefix, operation, amount, as_of):
    return select(LedgerEntry.id).where(
        LedgerEntry.idempotency_key == literal(prefix) + source_id,
        LedgerEntry.partner_id == partner_id,
        LedgerEntry.operation_type == operation,
        LedgerEntry.amount_rub == amount,
        LedgerEntry.created_at < as_of,
    ).exists()


def _commercial_generation():
    origin = Generation.request_payload["growth_origin"].as_string()
    return and_(
        Generation.request_payload["trial_telegram_id"].as_string().is_(None),
        or_(origin == "api", and_(origin.is_(None), ~Generation.idempotency_key.startswith("playground:"))),
    )


def _cohort_query(cohort_from: datetime, cohort_to: datetime):
    return select(Partner.id, Partner.created_at).where(
        Partner.is_admin.is_(False), Partner.created_at >= cohort_from, Partner.created_at < cohort_to,
    )


def _sources(cohort, as_of: datetime, *, include_attempts=False):
    """Reusable evidence sets for counts and deterministic partner milestones."""
    key_events = select(ApiKey.id, ApiKey.partner_id, ApiKey.created_at.label("occurred_at")).join(
        cohort, cohort.c.id == ApiKey.partner_id,
    ).where(ApiKey.created_at < as_of).cte("growth_key_events")

    # The native sync path commits client_finalized_at with the validated result.
    # For older asynchronous media, the durable asset creation is completion
    # evidence. Generation.created_at is only the submission date, never success.
    completion_at = case(
        # A video marked completed by manual reconciliation is not proof of a
        # downloadable result unless the durable media record exists.
        (Generation.mode == "videos/generations", case(
            (and_(Generation.result_url.is_not(None), MediaAsset.id.is_not(None)),
             func.coalesce(Generation.client_finalized_at, MediaAsset.created_at)),
            else_=None,
        )),
        else_=func.coalesce(Generation.client_finalized_at, MediaAsset.created_at),
    )
    completed = and_(Generation.status == "completed", Generation.public_error_code.is_(None))
    results = select(
        completed.label("completed"),
        Generation.id, Generation.partner_id, completion_at.label("completed_at"),
        Generation.actual_charge_rub.label("charge"),
    ).join(cohort, cohort.c.id == Generation.partner_id).outerjoin(
        MediaAsset, and_(MediaAsset.generation_id == Generation.id, MediaAsset.partner_id == Generation.partner_id),
    ).where(
        True if include_attempts else completed,
        Generation.created_at < as_of,
        # PostgreSQL may apply JSON extraction before the cohort join. Guard
        # it explicitly, including the cursor boundary for milestone pages.
        case((Generation.partner_id.in_(select(cohort.c.id)), _commercial_generation()), else_=False),
    ).cte("growth_results")
    # A paid success additionally needs a real settlement ledger record. The
    # adjustment can be zero or positive for legacy reserved jobs; the immutable
    # actual charge (not the adjustment) determines commercial success.
    paid_proof = select(LedgerEntry.id).where(
        LedgerEntry.idempotency_key == literal("generation-usage:") + results.c.id,
        LedgerEntry.generation_id == results.c.id,
        LedgerEntry.partner_id == results.c.partner_id,
        or_(
            and_(LedgerEntry.operation_type == "generation_usage_charge", LedgerEntry.amount_rub == -results.c.charge),
            LedgerEntry.operation_type == "generation_usage_adjustment",
        ),
        LedgerEntry.created_at < as_of,
    ).exists()
    complete_results = select(
        results.c.id, results.c.partner_id, results.c.completed_at.label("occurred_at"),
        case((and_(results.c.charge > 0, paid_proof), 1), else_=0).label("paid"),
    ).where(results.c.completed, results.c.completed_at < as_of).cte("growth_complete_results")

    return key_events, results, complete_results, *_payment_sources(cohort, as_of)


def _payment_sources(cohort, as_of):
    # An invoice status/redirect alone is not proof of money. The credit and its
    # matching append-only ledger row are written atomically by the existing
    # payment service; matching the amount and owner fails closed on drift.
    paid_reference = or_(
        and_(PaymentInvoice.provider == "lava_top", PaymentInvoice.provider_reference != ""),
        and_(PaymentInvoice.provider == "crypto_pay", PaymentInvoice.provider_invoice_id > 0),
    )
    invoice_proven = and_(
        paid_reference,
        PaymentInvoice.status.in_(("credited", "partially_refunded", "refunded")),
        # Some legacy confirmed provider invoices omit paid_at. The committed
        # credit + external identity + matched ledger prove payment regardless.
        PaymentInvoice.requested_rub > 0,
        _ledger_proof(PaymentInvoice.id, PaymentInvoice.partner_id, prefix="payment-credit-retail:",
                      operation="payment_credit", amount=PaymentInvoice.requested_rub, as_of=as_of),
    )
    credits = select(
        PaymentInvoice.id, PaymentInvoice.partner_id, PaymentInvoice.provider,
        PaymentInvoice.requested_rub.label("amount"),
        PaymentInvoice.credited_at.label("occurred_at"),
        case((invoice_proven, 1), else_=0).label("proven"),
    ).join(cohort, cohort.c.id == PaymentInvoice.partner_id).where(
        PaymentInvoice.credited_at < as_of,
    ).cte("growth_credits")
    valid_credits = select(credits).where(credits.c.proven == 1).cte("growth_valid_credits")
    refund_proven = _ledger_proof(
        PaymentRefund.id, valid_credits.c.partner_id, prefix="payment-refund-retail:",
        operation="payment_refund_adjustment", amount=-PaymentRefund.amount_rub, as_of=as_of,
    )
    refunds = select(
        valid_credits.c.partner_id, PaymentRefund.amount_rub.label("amount"),
        PaymentRefund.created_at.label("occurred_at"),
        case((and_(PaymentRefund.amount_rub > 0, refund_proven), 1), else_=0).label("proven"),
    ).join(valid_credits, valid_credits.c.id == PaymentRefund.payment_invoice_id).where(
        PaymentRefund.created_at < as_of,
    ).cte("growth_refunds")
    return credits, valid_credits, refunds


def _projection(cohort_from: datetime, cohort_to: datetime, as_of: datetime):
    cohort = _cohort_query(cohort_from, cohort_to).cte("growth_cohort")
    key_events, results, complete_results, credits, valid_credits, refunds = _sources(
        cohort, as_of, include_attempts=True,
    )
    missing = and_(results.c.completed, results.c.completed_at.is_(None))
    attempts = select(
        results.c.partner_id, _sum_flag(missing).label("gaps"),
    ).group_by(results.c.partner_id).cte("growth_attempts")
    keys = select(key_events.c.partner_id, func.min(key_events.c.occurred_at).label("first_at")).group_by(
        key_events.c.partner_id,
    ).cte("growth_keys")
    successes = select(
        complete_results.c.partner_id, func.min(complete_results.c.occurred_at).label("first_at"),
        func.max(complete_results.c.paid).label("paid"),
    ).group_by(complete_results.c.partner_id).cte("growth_successes")
    payments = select(
        valid_credits.c.partner_id, func.count().label("purchases"), func.sum(valid_credits.c.amount).label("gross"),
    ).group_by(valid_credits.c.partner_id).cte("growth_payments")
    refund_totals = select(refunds.c.partner_id, func.sum(refunds.c.amount).label("total")).where(
        refunds.c.proven == 1,
    ).group_by(refunds.c.partner_id).cte("growth_refund_totals")
    keyed = keys.c.first_at.is_not(None)
    without_success = and_(keyed, successes.c.first_at.is_(None))
    return select(
        _sum_flag(and_(keyed, successes.c.first_at.is_not(None))).label("verified_success"),
        _sum_flag(and_(without_success, attempts.c.partner_id.is_(None))).label("no_recorded_attempt"),
        _sum_flag(and_(without_success, attempts.c.gaps > 0)).label("unverified_completion"),
        _sum_flag(and_(without_success, attempts.c.gaps == 0)).label("attempt_without_success"),
        func.count(cohort.c.id).label("registered"),
        _sum_flag(keys.c.first_at.is_not(None)).label("key_created"),
        _sum_flag(successes.c.first_at.is_not(None)).label("success"),
        _sum_flag(successes.c.paid == 1).label("paid_success"),
        _sum_flag(payments.c.purchases >= 1).label("first_topup"),
        _sum_flag(payments.c.purchases >= 2).label("repeat_topup"),
        func.coalesce(func.sum(payments.c.purchases), 0).label("purchases"),
        func.coalesce(func.sum(payments.c.gross), 0).label("gross"),
        func.coalesce(func.sum(refund_totals.c.total), 0).label("refunds"),
        select(func.count()).select_from(credits).where(credits.c.proven == 0).scalar_subquery().label("credit_gaps"),
        func.coalesce(func.sum(attempts.c.gaps), 0).label("result_gaps"),
        select(func.count()).select_from(refunds).where(refunds.c.proven == 0).scalar_subquery().label("refund_gaps"),
    ).select_from(cohort).outerjoin(keys, keys.c.partner_id == cohort.c.id).outerjoin(
        successes, successes.c.partner_id == cohort.c.id,
    ).outerjoin(attempts, attempts.c.partner_id == cohort.c.id).outerjoin(
        payments, payments.c.partner_id == cohort.c.id,
    ).outerjoin(
        refund_totals, refund_totals.c.partner_id == cohort.c.id,
    )


async def growth_funnel(db: AsyncSession, cohort_from: datetime, cohort_to: datetime, as_of: datetime) -> dict:
    row = (await db.execute(_projection(cohort_from, cohort_to, as_of))).mappings().one()
    return _funnel_data(row, cohort_from, cohort_to, as_of)


def _funnel_data(row, cohort_from, cohort_to, as_of):
    gross, refunds = Decimal(row["gross"]), Decimal(row["refunds"])
    return {
        "definition_version": 1,
        "cohort_from": cohort_from,
        "cohort_to": cohort_to,
        "as_of": as_of,
        "counts": {
            "partner_registered": row["registered"],
            "first_api_key_created": row["key_created"],
            "first_api_success": row["success"],
            "first_paid_api_success": row["paid_success"],
            "first_topup_credited": row["first_topup"],
            "repeat_topup_credited": row["repeat_topup"],
            "topup_credited": row["purchases"],
        },
        "activation": {name: row[name] for name in (
            "no_recorded_attempt", "attempt_without_success", "unverified_completion", "verified_success",
        )},
        "cash": {"gross_credited_rub": _money(gross), "refunds_rub": _money(refunds),
                 "net_credited_rub": _money(gross - refunds)},
        "data_quality": {"credited_invoices_without_evidence": row["credit_gaps"],
                         "completed_generations_without_timestamp": int(row["result_gaps"]),
                         "refunds_without_evidence": row["refund_gaps"]},
    }


def _ranked(source, name: str, *predicates):
    return select(
        source.c.partner_id, source.c.id, source.c.occurred_at,
        func.row_number().over(
            partition_by=source.c.partner_id, order_by=(source.c.occurred_at, source.c.id),
        ).label("position"),
    ).where(*predicates).cte(name)


def _milestone_projection(cohort_from, cohort_to, as_of, cursor: UUID | None, limit: int | None):
    # Bound source scans to the page, including one sentinel for next_cursor.
    # Partner UUID is a stable keyset rather than a mutable offset.
    query = _cohort_query(cohort_from, cohort_to)
    if cursor is not None:
        query = query.where(Partner.id > str(cursor))
    if limit is not None:
        query = query.order_by(Partner.id).limit(limit + 1)
    return _project_milestones(query.cte("growth_cohort"), as_of)


def _project_milestones(cohort, as_of):
    key_events, _, complete_results, _, valid_credits, _ = _sources(cohort, as_of)
    ranked_keys = _ranked(key_events, "growth_ranked_keys")
    ranked_success = _ranked(complete_results, "growth_ranked_results")
    ranked_paid = _ranked(complete_results, "growth_ranked_paid", complete_results.c.paid == 1)
    ranked_credits = _ranked(valid_credits, "growth_ranked_credits")
    repeat = ranked_credits.alias("growth_ranked_repeat_credit")
    milestones = (
        ("first_api_key_created", ranked_keys, 1),
        ("first_api_success", ranked_success, 1),
        ("first_paid_api_success", ranked_paid, 1),
        ("first_topup_credited", ranked_credits, 1),
        ("repeat_topup_credited", repeat, 2),
    )
    statement = select(cohort.c.id.label("partner_id"), cohort.c.created_at).select_from(cohort)
    for name, source, position in milestones:
        statement = statement.add_columns(
            source.c.id.label(name + "_id"), source.c.occurred_at.label(name + "_at"),
        ).outerjoin(source, and_(source.c.partner_id == cohort.c.id, source.c.position == position))
    return statement.order_by(cohort.c.id)


async def partner_growth_milestone_flags(db, partner_id: str, as_of: datetime) -> dict[str, bool]:
    """Shared onboarding evidence scoped to one authenticated canonical account."""
    cohort = select(Partner.id, Partner.created_at).where(
        Partner.id == partner_id, Partner.is_admin.is_(False), Partner.status == "active",
    ).cte("growth_cohort")
    row = (await db.execute(_project_milestones(cohort, as_of))).mappings().one_or_none()
    return {name: row is not None and row[name + "_id"] is not None for name in (
        "first_api_key_created", "first_topup_credited", "first_api_success", "first_paid_api_success",
    )}

def _utc(value: datetime) -> str:
    # SQLite fixtures lose tzinfo on load; production timestamptz is aware.
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


async def growth_milestones(db, cohort_from, cohort_to, as_of, cursor=None, limit=100):
    rows = (await db.execute(_milestone_projection(cohort_from, cohort_to, as_of, cursor, limit))).mappings().all()
    items = []
    for row in rows[:limit]:
        item = {"partner_id": row["partner_id"], "registered_at": _utc(row["created_at"])}
        for name in EVENTS:
            item[name] = (
                {"source_id": row[name + "_id"], "occurred_at": _utc(row[name + "_at"])}
                if row[name + "_id"] is not None else None
            )
        items.append(item)
    return {
        "definition_version": 1, "cohort_from": cohort_from, "cohort_to": cohort_to, "as_of": as_of,
        "items": items, "next_cursor": items[-1]["partner_id"] if len(rows) > limit else None,
    }


def _normalize_range(cohort_from, cohort_to, as_of):
    now = datetime.now(UTC)
    as_of = as_of if as_of is not None else now
    if any(value.utcoffset() is None for value in (cohort_from, cohort_to, as_of)):
        raise HTTPException(422, "growth_dates_require_timezone")
    cohort_from, cohort_to, as_of = (value.astimezone(UTC) for value in (cohort_from, cohort_to, as_of))
    if not cohort_from < cohort_to <= as_of <= now or cohort_to - cohort_from > timedelta(days=366):
        raise HTTPException(422, "invalid_growth_cohort_range")
    return cohort_from, cohort_to, as_of


@router.get("/funnel")
async def funnel(
    db: DbSession, response: Response,
    cohort_from: Annotated[datetime, Query()], cohort_to: Annotated[datetime, Query()],
    as_of: Annotated[datetime | None, Query()] = None,
):
    cohort_from, cohort_to, as_of = _normalize_range(cohort_from, cohort_to, as_of)
    response.headers["Cache-Control"] = "private, no-store"
    return await growth_funnel(db, cohort_from, cohort_to, as_of)


@router.get("/milestones")
async def milestones(
    db: DbSession, response: Response,
    cohort_from: Annotated[datetime, Query()], cohort_to: Annotated[datetime, Query()],
    as_of: Annotated[datetime | None, Query()] = None,
    cursor: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
):
    # A caller following a cursor must use the exact same event cutoff.
    if cursor is not None and as_of is None:
        raise HTTPException(422, "growth_cursor_requires_as_of")
    cohort_from, cohort_to, as_of = _normalize_range(cohort_from, cohort_to, as_of)
    response.headers["Cache-Control"] = "private, no-store"
    return await growth_milestones(db, cohort_from, cohort_to, as_of, cursor, limit)


@router.get("/insights")
async def insights(
    db: DbSession, response: Response,
    cohort_from: Annotated[datetime, Query()], cohort_to: Annotated[datetime, Query()],
    as_of: Annotated[datetime | None, Query()] = None,
):
    start, end, cutoff = _normalize_range(cohort_from, cohort_to, as_of)
    query = _milestone_projection(start, end, cutoff, None, None).order_by(None).subquery()
    statement = select(query.c.created_at, *(query.c[name + "_at"] for name in EVENTS))
    rows = (await db.execute(statement)).mappings()
    response.headers["Cache-Control"] = "private, no-store"
    return {
        "definition_version": 1, "cohort_from": start, "cohort_to": end, "as_of": cutoff,
        **summarize(rows, cutoff),
    }


@router.get("/funnel.csv")
async def funnel_csv(
    db: DbSession,
    cohort_from: Annotated[datetime, Query()], cohort_to: Annotated[datetime, Query()],
    as_of: Annotated[datetime | None, Query()] = None,
):
    start, end, cutoff = _normalize_range(cohort_from, cohort_to, as_of)
    data = await growth_funnel(db, start, end, cutoff)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("section", "metric", "value"))
    writer.writerow(("meta", "definition_version", data["definition_version"]))
    for key in ("cohort_from", "cohort_to", "as_of"):
        writer.writerow(("meta", key, _utc(data[key])))
    for section in ("counts", "cash", "data_quality", "activation"):
        for key, value in data[section].items():
            writer.writerow((section, key, value))
    return Response(output.getvalue(), media_type="text/csv", headers={
        "Cache-Control": "private, no-store",
        "Content-Disposition": 'attachment; filename="growth-funnel.csv"',
    })


def _ledger_totals(start, end, cutoff):
    # Independent reverse check. Keep orphan postings visible even when no
    # matching invoice/refund exists. Never apply these amounts to balances.
    owners = _cohort_query(start, end).subquery()
    credit = and_(LedgerEntry.operation_type == "payment_credit",
                  LedgerEntry.idempotency_key.startswith("payment-credit-retail:"))
    refund = and_(LedgerEntry.operation_type == "payment_refund_adjustment",
                  LedgerEntry.idempotency_key.startswith("payment-refund-retail:"))
    return select(
        _sum_flag(credit).label("ledger_count"),
        func.coalesce(func.sum(case((credit, LedgerEntry.amount_rub), else_=0)), 0).label("ledger_gross"),
        func.coalesce(func.sum(case((refund, -LedgerEntry.amount_rub), else_=0)), 0).label("ledger_refunds"),
    ).select_from(LedgerEntry).join(owners, owners.c.id == LedgerEntry.partner_id).where(
        LedgerEntry.created_at < cutoff, or_(credit, refund),
    )


@router.get("/reconcile")
async def reconcile(
    db: DbSession, response: Response,
    cohort_from: Annotated[datetime, Query()], cohort_to: Annotated[datetime, Query()],
    as_of: Annotated[datetime, Query()], batch_days: Annotated[int, Query(ge=1, le=31)] = 7,
):
    start, stop, cutoff = _normalize_range(cohort_from, cohort_to, as_of)
    end = start + min(stop - start, timedelta(days=batch_days))
    funnel_row = _projection(start, end, cutoff).subquery()
    ledger_row = _ledger_totals(start, end, cutoff).subquery()
    # Both single-row aggregates must see the same PostgreSQL statement snapshot.
    query = select(funnel_row, ledger_row).select_from(funnel_row.join(ledger_row, literal(True)))
    with GROWTH_RECONCILIATION_QUERY_SECONDS.time():
        row = (await db.execute(query)).mappings().one()
    report = _funnel_data(row, start, end, cutoff)
    ledger = {
        "topup_credited": row["ledger_count"], "gross_credited_rub": _money(row["ledger_gross"]),
        "refunds_rub": _money(row["ledger_refunds"]),
    }
    expected = {**report["counts"], **report["cash"]}
    discrepancies = [key for key, value in ledger.items() if expected[key] != value]
    if sum(report["activation"].values()) != report["counts"]["first_api_key_created"]:
        discrepancies.append("activation")
    alerts = discrepancies + [key for key, value in report["data_quality"].items() if value]
    GROWTH_RECONCILIATION_BATCHES.labels(outcome="findings" if alerts else "clean").inc()
    response.headers["Cache-Control"] = "private, no-store"
    return {
        **report, "ledger": ledger, "discrepancies": discrepancies,
        "alerts": alerts,
        "next_from": _utc(end) if end < stop else None,
    }


# Exact legacy labels only. Free text is neither payment evidence nor export data.
_MANUAL_LABELS = {
    "card": {"карта", "card", "karta", "пополнила на карту", "закинула на карту"},
    "crypto": {"крипта", "крипт", "cripta", "crypto", "юсдт", "usdt"},
    "cash": {"оплата наличкой", "наличные"},
    "payment": {"оплата"},
    "test": {"тест", "тест апи", "последний тест", "test", "tst", "ntcns"},
    "bonus": {"бонус", "bonus", "стартовые", "start"},
    "debt": {"долг", "долги"},
    "refund": {"возврат", "refund"},
}


def _manual_kind(note):
    if note in BY_NOTE:
        return "manual_" + BY_NOTE[note]
    label = " ".join((note or "").casefold().split())
    return next(("manual_" + k for k, labels in _MANUAL_LABELS.items() if label in labels), "manual_unknown")


async def growth_funding(db, start, end, partner_id=None):
    owners = select(Partner.id).where(Partner.is_admin.is_(False))
    if partner_id is not None:
        owners = owners.where(Partner.id == str(partner_id))
    owners = owners.cte("funding_owners")
    credits, proven, refunds = _payment_sources(owners, end)
    # Rank across the entire history before filtering the reporting period.
    purchases = select(proven.c.partner_id, proven.c.occurred_at).union_all(
        select(LedgerEntry.partner_id, LedgerEntry.created_at).join(
            owners, owners.c.id == LedgerEntry.partner_id,
        ).where(
            LedgerEntry.operation_type == "manual_adjustment", LedgerEntry.amount_rub > 0,
            LedgerEntry.created_at < end, LedgerEntry.description.in_(PAYMENT_NOTES),
        )
    ).subquery()
    buyers = select(
        purchases.c.partner_id, _sum_flag(purchases.c.occurred_at < start).label("prior"),
        func.count().label("total"),
    ).group_by(purchases.c.partner_id).subquery()
    first = select(literal("first_including_declared"), literal(0), literal(None)).select_from(buyers).where(
        buyers.c.prior == 0,
    )
    repeat = select(literal("repeat_including_declared"), literal(0), literal(None)).select_from(buyers).where(
        buyers.c.prior < 2, buyers.c.total >= 2,
    )
    invoices = select(
        case((credits.c.proven == 1, credits.c.provider), else_="unverified_invoice").label("kind"),
        credits.c.amount, literal(None).label("note"),
    ).where(credits.c.occurred_at >= start)
    reversals = select(
        case((refunds.c.proven == 1, "provider_refund"), else_="unverified_refund"),
        refunds.c.amount, literal(None),
    ).where(refunds.c.occurred_at >= start)
    manual = select(
        case((LedgerEntry.amount_rub > 0, "manual_credit"), else_="manual_debit"),
        LedgerEntry.amount_rub, LedgerEntry.description,
    ).join(owners, owners.c.id == LedgerEntry.partner_id).where(
        LedgerEntry.operation_type == "manual_adjustment", LedgerEntry.amount_rub != 0,
        LedgerEntry.created_at >= start, LedgerEntry.created_at < end,
    )
    fields = (
        "crypto_pay", "lava_top", "provider_refund", "unverified_invoice", "unverified_refund",
        "manual_declared_payment", "manual_credit", "manual_debit", "manual_unknown",
        *("manual_" + k for k in _MANUAL_LABELS),
    )
    counts = dict.fromkeys(fields, 0)
    amounts = dict.fromkeys(fields, Decimal(0))
    counts.update(first_including_declared=0, repeat_including_declared=0)
    for kind, amount, note in await db.execute(invoices.union_all(reversals, manual, first, repeat)):
        if kind in ("first_including_declared", "repeat_including_declared"):
            counts[kind] += 1
            continue
        buckets = (kind, _manual_kind(note)) if kind == "manual_credit" else (kind,)
        if kind == "manual_credit" and note in PAYMENT_NOTES:
            buckets += ("manual_declared_payment",)
        for bucket in buckets:
            counts[bucket] += 1
            amounts[bucket] += abs(amount)
    verified = amounts["crypto_pay"] + amounts["lava_top"]
    amounts["gross_credits"] = verified + amounts["manual_credit"]
    amounts["net_funding"] = amounts["gross_credits"] - amounts["manual_debit"] - amounts["provider_refund"]
    amounts["estimated_payments"] = verified + sum(
        amounts["manual_" + kind] for kind in ("card", "crypto", "cash", "payment")
    )
    return {
        "definition_version": 1, "date_from": _utc(start), "date_to": _utc(end),
        "counts": counts, "amounts_rub": {k: _money(v) for k, v in amounts.items()},
    }


@router.get("/funding")
async def funding(db: DbSession, response: Response, date_from: datetime, date_to: datetime,
                  partner_id: UUID | None = None):
    start, end, _ = _normalize_range(date_from, date_to, None)
    response.headers["Cache-Control"] = "private, no-store"
    return await growth_funding(db, start, end, partner_id)


@router.get("/funding.csv")
async def funding_csv(db: DbSession, date_from: datetime, date_to: datetime, partner_id: UUID | None = None):
    start, end, _ = _normalize_range(date_from, date_to, None)
    data = await growth_funding(db, start, end, partner_id)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("section", "metric", "value"))
    for key in ("definition_version", "date_from", "date_to"):
        writer.writerow(("meta", key, data[key]))
    for section in ("counts", "amounts_rub"):
        for key, value in data[section].items():
            writer.writerow((section, key, value))
    return Response(output.getvalue(), media_type="text/csv", headers={
        "Cache-Control": "private, no-store",
        "Content-Disposition": 'attachment; filename="growth-funding.csv"',
    })


def _usage_query(start, end, partner_id=None, *, cohort=None):
    """Recognize usage once, on settlement. A legacy reserve may predate the range."""
    entry = LedgerEntry
    usage = entry.operation_type.in_(("generation_usage_charge", "generation_usage_adjustment"))
    posted = func.max(case((usage, entry.created_at)))
    history = select(
        entry.generation_id, entry.partner_id, func.sum(entry.amount_rub).label("net"),
        _sum_flag(usage).label("events"),
        _sum_flag(and_(usage, entry.idempotency_key == literal("generation-usage:") + entry.generation_id))
        .label("canonical"),
    ).where(
        entry.created_at < end, entry.generation_id.is_not(None),
        entry.operation_type.in_((
            "generation_reserve", "generation_reserve_release", "generation_late_charge",
            "generation_usage_adjustment", "generation_usage_charge",
        )),
    )
    if cohort is not None:
        history = history.join(cohort, cohort.c.id == entry.partner_id)
    if partner_id is not None:
        history = history.where(entry.partner_id == str(partner_id))
    history = history.add_columns(posted.label("posted"))
    history = history.group_by(entry.partner_id, entry.generation_id).having(posted >= start).cte("usage_history")
    g = Generation
    query = select(
        history.c.net, history.c.events, history.c.canonical, g.status, g.billing_status,
        g.actual_charge_rub, g.rub_per_usdt_snapshot, g.actual_provider_cost_usdt,
    ).select_from(history).join(Partner, Partner.id == history.c.partner_id).outerjoin(
        g, and_(g.id == history.c.generation_id, g.partner_id == history.c.partner_id),
    ).where(
        Partner.is_admin.is_(False),
        case((g.id.is_(None), True), else_=_commercial_generation()),
    )
    if cohort is not None:
        return query.add_columns(history.c.partner_id, history.c.posted)
    return query


def _verified_usage(net, events, canonical, status, billing, charge, fx, actual):
    return (events == canonical == 1 and status == "completed" and billing == "charged"
            and charge is not None and charge > 0 and charge == -net)


async def growth_economics(db, start, end, partner_id=None):
    query = _usage_query(start, end, partner_id)
    settled = unverified = missing = 0
    total = revenue = cost = Decimal(0)
    rows = await db.stream(query.execution_options(yield_per=500))
    try:
        async for net, events, canonical, status, billing, charge, fx, actual in rows:
            if not _verified_usage(net, events, canonical, status, billing, charge, fx, actual):
                unverified += 1
                continue
            settled += 1
            total += charge
            if not fx or fx < 0 or actual is None or actual < 0:
                missing += 1
                continue
            revenue += charge / fx
            cost += actual
    finally:
        await rows.close()
    complete = bool(settled and not missing and not unverified)
    margin = revenue - cost
    return {
        "definition_version": 1, "date_from": start.isoformat(), "date_to": end.isoformat(),
        "settled": settled, "settled_rub": _money(total), "unverified": unverified,
        "missing_snapshots": missing,
        "revenue_usdt": f"{revenue:.6f}" if complete else None,
        "cost_usdt": f"{cost:.6f}" if complete else None,
        "margin_usdt": f"{margin:.6f}" if complete else None,
        "margin_percent": f"{margin * 100 / revenue:.2f}" if complete else None,
    }


@router.get("/economics")
async def economics(db: DbSession, response: Response, date_from: datetime, date_to: datetime,
                    partner_id: UUID | None = None):
    start, end, _ = _normalize_range(date_from, date_to, None)
    response.headers["Cache-Control"] = "private, no-store"
    return await growth_economics(db, start, end, partner_id)


@router.get("/economics.csv")
async def economics_csv(db: DbSession, date_from: datetime, date_to: datetime, partner_id: UUID | None = None):
    start, end, _ = _normalize_range(date_from, date_to, None)
    data = await growth_economics(db, start, end, partner_id)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("metric", "value"))
    writer.writerows(data.items())
    return Response(output.getvalue(), media_type="text/csv", headers={
        "Cache-Control": "private, no-store",
        "Content-Disposition": 'attachment; filename="growth-economics.csv"',
    })
