"""Read-only GROWTH-01 projection from committed partner, outcome and ledger records.

One SQL statement provides a consistent snapshot without adding writes/locks to the
payment or inference paths. Historical uncertainty is reported, not fabricated.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.models import ApiKey, Partner
from app.api.dependencies import DbSession, require_admin
from app.billing.models import LedgerEntry
from app.generations.models import Generation
from app.media.models import MediaAsset
from app.payments.models import PaymentInvoice, PaymentRefund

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


def _projection(cohort_from: datetime, cohort_to: datetime, as_of: datetime):
    cohort = select(Partner.id, Partner.created_at).where(
        Partner.is_admin.is_(False), Partner.created_at >= cohort_from, Partner.created_at < cohort_to,
    ).cte("growth_cohort")
    keys = select(ApiKey.partner_id, func.min(ApiKey.created_at).label("first_at")).join(
        cohort, cohort.c.id == ApiKey.partner_id,
    ).where(ApiKey.created_at < as_of).group_by(ApiKey.partner_id).cte("growth_keys")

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
    results = select(
        Generation.id, Generation.partner_id, completion_at.label("completed_at"),
        Generation.actual_charge_rub.label("charge"),
    ).join(cohort, cohort.c.id == Generation.partner_id).outerjoin(
        MediaAsset, and_(MediaAsset.generation_id == Generation.id, MediaAsset.partner_id == Generation.partner_id),
    ).where(
        Generation.status == "completed", Generation.public_error_code.is_(None),
        Generation.created_at < as_of, _commercial_generation(),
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
    successes = select(
        results.c.partner_id,
        func.min(results.c.completed_at).label("first_at"),
        func.max(case((and_(results.c.charge > 0, paid_proof), 1), else_=0)).label("paid"),
    ).where(results.c.completed_at < as_of).group_by(results.c.partner_id).cte("growth_successes")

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
        PaymentInvoice.id, PaymentInvoice.partner_id, PaymentInvoice.requested_rub.label("amount"),
        case((invoice_proven, 1), else_=0).label("proven"),
    ).join(cohort, cohort.c.id == PaymentInvoice.partner_id).where(
        PaymentInvoice.credited_at < as_of,
    ).cte("growth_credits")
    valid_credits = select(credits).where(credits.c.proven == 1).cte("growth_valid_credits")
    payments = select(
        valid_credits.c.partner_id, func.count().label("purchases"), func.sum(valid_credits.c.amount).label("gross"),
    ).group_by(valid_credits.c.partner_id).cte("growth_payments")
    refund_proven = _ledger_proof(
        PaymentRefund.id, valid_credits.c.partner_id, prefix="payment-refund-retail:",
        operation="payment_refund_adjustment", amount=-PaymentRefund.amount_rub, as_of=as_of,
    )
    refunds = select(
        valid_credits.c.partner_id, PaymentRefund.amount_rub.label("amount"),
        case((and_(PaymentRefund.amount_rub > 0, refund_proven), 1), else_=0).label("proven"),
    ).join(valid_credits, valid_credits.c.id == PaymentRefund.payment_invoice_id).where(
        PaymentRefund.created_at < as_of,
    ).cte("growth_refunds")
    refund_totals = select(refunds.c.partner_id, func.sum(refunds.c.amount).label("total")).where(
        refunds.c.proven == 1,
    ).group_by(refunds.c.partner_id).cte("growth_refund_totals")
    return select(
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
        select(func.count()).select_from(results).where(
            results.c.completed_at.is_(None),
        ).scalar_subquery().label("result_gaps"),
        select(func.count()).select_from(refunds).where(refunds.c.proven == 0).scalar_subquery().label("refund_gaps"),
    ).select_from(cohort).outerjoin(keys, keys.c.partner_id == cohort.c.id).outerjoin(
        successes, successes.c.partner_id == cohort.c.id,
    ).outerjoin(payments, payments.c.partner_id == cohort.c.id).outerjoin(
        refund_totals, refund_totals.c.partner_id == cohort.c.id,
    )


async def growth_funnel(db: AsyncSession, cohort_from: datetime, cohort_to: datetime, as_of: datetime) -> dict:
    row = (await db.execute(_projection(cohort_from, cohort_to, as_of))).mappings().one()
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
        "cash": {"gross_credited_rub": _money(gross), "refunds_rub": _money(refunds),
                 "net_credited_rub": _money(gross - refunds)},
        "data_quality": {"credited_invoices_without_evidence": row["credit_gaps"],
                         "completed_generations_without_timestamp": row["result_gaps"],
                         "refunds_without_evidence": row["refund_gaps"]},
    }


@router.get("/funnel")
async def funnel(
    db: DbSession, response: Response,
    cohort_from: Annotated[datetime, Query()], cohort_to: Annotated[datetime, Query()],
    as_of: Annotated[datetime | None, Query()] = None,
):
    now = datetime.now(UTC)
    as_of = as_of if as_of is not None else now
    if any(value.utcoffset() is None for value in (cohort_from, cohort_to, as_of)):
        raise HTTPException(422, "growth_dates_require_timezone")
    cohort_from, cohort_to, as_of = (value.astimezone(UTC) for value in (cohort_from, cohort_to, as_of))
    if not cohort_from < cohort_to <= as_of <= now or cohort_to - cohort_from > timedelta(days=366):
        raise HTTPException(422, "invalid_growth_cohort_range")
    response.headers["Cache-Control"] = "private, no-store"
    return await growth_funnel(db, cohort_from, cohort_to, as_of)
