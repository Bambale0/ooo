"""Recover confirmed payments even when a webhook or creation response is lost."""

import asyncio
import logging
from collections import Counter
from contextlib import suppress
from datetime import timedelta
from decimal import Decimal

import httpx
from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infrastructure.config import get_settings
from app.infrastructure.database import SessionLocal
from app.infrastructure.retry import utc_now
from app.payments.creation_recovery import expire_lava_creation_claims
from app.payments.crypto_pay import CryptoPayClient, CryptoPayInvoice, get_crypto_pay_client
from app.payments.lava_top import LavaTopClient, get_lava_top_client
from app.payments.models import PaymentInvoice
from app.payments.service import apply_paid_provider_invoice, sync_lava_provider_invoice
from app.telegram.models import DevelopmentInvoice

logger = logging.getLogger(__name__)


def _safe_error_details(exc: Exception) -> dict:
    # Never log raw provider messages, invoice URLs, payloads or credentials.
    allowed = {
        "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout", "ConnectError",
        "ReadError", "RemoteProtocolError", "HTTPStatusError", "invalid_invoice_list",
        "invalid_crypto_pay_invoice", "invalid_provider_response", "crypto_pay_request_failed",
        "payment_provider_id_conflict", "payment_amount_or_payload_mismatch",
        "payment_amount_or_currency_mismatch", "payment_buyer_mismatch",
        "invalid_lava_top_invoice", "lava_top_not_configured", "invoice_lookup_incomplete",
        "invoice_correlation_ambiguous", "invoice_correlation_mismatch",
    }
    code = str(exc)
    cause = exc.__cause__
    return {
        "error_type": type(exc).__name__,
        "error_code": code if code in allowed else "payment_reconciliation_error",
        "upstream_status": cause.response.status_code if isinstance(cause, httpx.HTTPStatusError) else None,
    }

def _lava_lookup_failure_kind(exc: Exception) -> str:
    cause = exc.__cause__ if exc.__cause__ is not None else exc
    if isinstance(cause, httpx.TimeoutException):
        return "provider_timeout"
    if isinstance(cause, httpx.HTTPStatusError):
        status = cause.response.status_code
        if status >= 500:
            return "provider_5xx"
        if status >= 400:
            return "provider_4xx"
        return "provider_http_error"
    if isinstance(cause, httpx.RequestError):
        return "provider_transport_error"
    detail = exc.detail if isinstance(exc, HTTPException) else exc.args[0] if exc.args else None
    if isinstance(detail, str):
        if detail in {
            "payment_provider_id_conflict", "payment_amount_or_currency_mismatch", "payment_buyer_mismatch",
            "invoice_correlation_ambiguous", "invoice_correlation_mismatch",
        }:
            return "payment_contract_mismatch"
        if detail in {
            "invalid_lava_top_invoice", "invalid_invoice_list", "invoice_lookup_incomplete",
            "invalid_provider_response",
        }:
            return "provider_lookup_inconclusive"
    return "internal_or_unclassified_error"



async def _record_provider_expiry(db: AsyncSession, payment_id: str, invoice: CryptoPayInvoice) -> bool:
    """Record only verified expiry; a concurrent paid webhook always wins."""
    payment = await db.scalar(select(PaymentInvoice).where(
        PaymentInvoice.id == payment_id
    ).with_for_update().execution_options(populate_existing=True))
    if payment is None or payment.provider != "crypto_pay":
        return False
    if payment.provider_invoice_id not in {None, invoice.invoice_id}:
        raise ValueError("payment_provider_id_conflict")
    if invoice.payload not in {None, payment.id} or Decimal(invoice.amount) != payment.requested_rub:
        raise ValueError("payment_amount_or_payload_mismatch")
    if (invoice.status != "expired" or payment.credited_at is not None or payment.paid_at is not None
        or payment.status not in {"active", "expired", "creating", "creation_unknown"}):
        return False
    if payment.status == "expired" and (payment.reconciliation_snapshot or {}).get("provider_status") == "expired":
        return False
    payment.provider_invoice_id = invoice.invoice_id
    payment.status = "expired"
    payment.creation_claimed_until = None
    payment.reconciliation_snapshot = {
        **(payment.reconciliation_snapshot or {}),
        "provider_status": "expired", "provider_status_checked_at": utc_now().isoformat(),
        "source": "provider_invoice_read",
    }
    await db.flush()
    return True


async def reconcile_payments_once(
    *,
    session_factory: async_sessionmaker[AsyncSession] = SessionLocal,
    client: CryptoPayClient,
    limit: int = 20,
    after_id: str | None = None,
) -> str | None:
    expired_cutoff = utc_now() - timedelta(seconds=get_settings().payment_expired_recheck_seconds)
    query = select(PaymentInvoice.id, PaymentInvoice.provider_invoice_id).where(
        PaymentInvoice.provider == "crypto_pay",
        PaymentInvoice.credited_at.is_(None),
        PaymentInvoice.status.in_(("active", "expired", "paid_waiting_credit", "creation_unknown", "creating")),
        or_(
            PaymentInvoice.status != "expired",
            PaymentInvoice.expires_at.is_(None),
            PaymentInvoice.expires_at > expired_cutoff,
            func.coalesce(PaymentInvoice.reconciliation_snapshot["provider_status"].as_string(), "") != "expired",
        ),
        or_(PaymentInvoice.creation_claimed_until.is_(None), PaymentInvoice.creation_claimed_until <= utc_now()),
    )
    if after_id is not None:
        query = query.where(PaymentInvoice.id > after_id)
    async with session_factory() as db:
        candidates = (await db.execute(query.order_by(PaymentInvoice.id).limit(limit))).all()

    for payment_id, provider_id in candidates:
        try:
            # Provider reads are outside the DB transaction. Never create or pay an invoice here.
            invoice = (
                await client.get_invoice(provider_id)
                if provider_id is not None
                else await client.find_invoice_by_payload(payment_id)
            )
            if invoice is None:
                continue
            if (provider_id is not None and invoice.invoice_id != provider_id) or (
                provider_id is None and invoice.payload != payment_id
            ):
                raise ValueError("payment_provider_id_conflict")
            if invoice.status == "expired":
                async with session_factory() as db:
                    changed = await _record_provider_expiry(db, payment_id, invoice)
                    await db.commit()
                if changed:
                    logger.info("payment_expiry_reconciled", extra={"payment_id": payment_id})
            elif invoice.status == "paid":
                async with session_factory() as db:
                    await apply_paid_provider_invoice(db, provider_invoice=invoice)
                    await db.commit()
        except Exception as exc:
            # Session closure rolls back the entire credit. A bad invoice cannot starve the batch.
            logger.warning(
                "payment_reconciliation_failed",
                extra={"payment_id": payment_id, **_safe_error_details(exc)},
            )
    return candidates[-1][0] if len(candidates) == limit else None


async def reconcile_lava_top_payments_once(
    *,
    session_factory: async_sessionmaker[AsyncSession] = SessionLocal,
    client: LavaTopClient,
    limit: int = 20,
    after_id: str | None = None,
) -> str | None:
    async with session_factory() as db:
        await expire_lava_creation_claims(db, limit=limit)
        await db.commit()

    query = select(PaymentInvoice.id, PaymentInvoice.provider_reference, PaymentInvoice.buyer_email).where(
        PaymentInvoice.provider == "lava_top",
        or_(
            PaymentInvoice.provider_reference.is_not(None),
            and_(
                PaymentInvoice.status == "creation_unknown",
                PaymentInvoice.reconciliation_snapshot["creation_correlation_id"].as_string() == PaymentInvoice.id,
                PaymentInvoice.buyer_email.is_not(None),
            ),
        ),
        PaymentInvoice.credited_at.is_(None),
        PaymentInvoice.status.in_(("active", "paid_waiting_credit", "creation_unknown", "creating")),
        or_(PaymentInvoice.creation_claimed_until.is_(None), PaymentInvoice.creation_claimed_until <= utc_now()),
    )
    if after_id is not None:
        query = query.where(PaymentInvoice.id > after_id)
    async with session_factory() as db:
        candidates = (await db.execute(query.order_by(PaymentInvoice.id).limit(limit))).all()

    outcomes: Counter[str] = Counter()
    for payment_id, provider_reference, buyer_email in candidates:
        try:
            if provider_reference is None:
                invoice = await client.find_invoice_by_payment_id(payment_id, buyer_email=buyer_email)
                if invoice is not None and invoice.correlation_id != payment_id:
                    raise ValueError("payment_provider_id_conflict")
            else:
                invoice = await client.get_invoice(provider_reference)
                if invoice is not None and invoice.invoice_id != provider_reference:
                    raise ValueError("payment_provider_id_conflict")
            if invoice is None:
                outcomes["provider_invoice_not_found" if provider_reference else "correlation_no_match"] += 1
                continue
            async with session_factory() as db:
                payment = await sync_lava_provider_invoice(db, provider_invoice=invoice, payment_id=payment_id)
                if provider_reference is None:
                    payment.reconciliation_snapshot = {
                        **(payment.reconciliation_snapshot or {}),
                        "provider_invoice_id": invoice.invoice_id,
                        "recovery_source": "provider_correlation_read",
                        "recovered_at": utc_now().isoformat(),
                    }
                await db.commit()
            outcomes["matched"] += 1
        except Exception as exc:
            outcomes[_lava_lookup_failure_kind(exc)] += 1
            logger.warning(
                "lava_top_payment_reconciliation_failed",
                extra={"payment_id": payment_id, **_safe_error_details(exc)},
            )
    if outcomes:
        logger.info(
            "lava_top_payment_reconciliation_batch",
            extra={"candidate_count": len(candidates), "outcomes": dict(sorted(outcomes.items()))},
        )
    return candidates[-1][0] if len(candidates) == limit else None


async def reconcile_development_payments_once(
    *,
    session_factory: async_sessionmaker[AsyncSession] = SessionLocal,
    client: LavaTopClient,
    limit: int = 20,
    after_id: str | None = None,
) -> str | None:
    query = select(DevelopmentInvoice.id, DevelopmentInvoice.provider_reference).where(
        DevelopmentInvoice.provider == "lava_top",
        DevelopmentInvoice.provider_reference.is_not(None),
        DevelopmentInvoice.settled_at.is_(None),
        DevelopmentInvoice.status.in_(("active", "creation_unknown", "creating")),
        or_(
            DevelopmentInvoice.creation_claimed_until.is_(None),
            DevelopmentInvoice.creation_claimed_until <= utc_now(),
        ),
    )
    if after_id is not None:
        query = query.where(DevelopmentInvoice.id > after_id)
    async with session_factory() as db:
        candidates = (await db.execute(query.order_by(DevelopmentInvoice.id).limit(limit))).all()

    from app.telegram.development_billing import sync_development_invoice

    for invoice_id, provider_reference in candidates:
        try:
            invoice = await client.get_invoice(provider_reference)
            if invoice is None or invoice.invoice_id != provider_reference:
                continue
            async with session_factory() as db:
                await sync_development_invoice(db, provider_invoice=invoice, invoice_id=invoice_id)
                await db.commit()
        except Exception as exc:
            logger.warning(
                "development_payment_reconciliation_failed",
                extra={"development_invoice_id": invoice_id, **_safe_error_details(exc)},
            )
    return candidates[-1][0] if len(candidates) == limit else None


async def payment_reconciliation_loop(stop_event: asyncio.Event) -> None:
    settings = get_settings()
    crypto_enabled = bool(settings.crypto_pay_api_token)
    lava_top_enabled = bool(settings.lava_top_api_key and settings.lava_top_offer_id)
    if not crypto_enabled and not lava_top_enabled:
        return
    crypto_cursor = None
    lava_top_cursor = None
    development_cursor = None
    logger.info("payment_reconciliation_started")
    while not stop_event.is_set():
        try:
            if crypto_enabled:
                crypto_cursor = await reconcile_payments_once(
                    client=get_crypto_pay_client(),
                    limit=settings.payment_reconciliation_batch_size,
                    after_id=crypto_cursor,
                )
            if lava_top_enabled:
                lava_top_cursor = await reconcile_lava_top_payments_once(
                    client=get_lava_top_client(),
                    limit=settings.payment_reconciliation_batch_size,
                    after_id=lava_top_cursor,
                )
                development_cursor = await reconcile_development_payments_once(
                    client=get_lava_top_client(),
                    limit=settings.payment_reconciliation_batch_size,
                    after_id=development_cursor,
                )
        except Exception as exc:
            logger.warning("payment_reconciliation_cycle_failed", extra=_safe_error_details(exc))
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(stop_event.wait(), timeout=settings.payment_reconciliation_interval_seconds)
