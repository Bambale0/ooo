import logging
from json import JSONDecodeError
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.billing.models import LedgerEntry
from app.payments.lava_top import LavaTopError
from app.payments.reconciliation import reconcile_lava_top_payments_once
from tests.test_reconciliation_release import lava_fixture


@pytest.mark.parametrize(("scenario", "expected"), [
    ("known_reference", "provider_invoice_not_found"),
    ("correlation", "correlation_no_match"),
    ("timeout", "provider_timeout"),
    ("service_unavailable", "provider_5xx"),
    ("unauthorized", "provider_4xx"),
    ("conflict", "payment_contract_mismatch"),
    ("incomplete", "provider_lookup_inconclusive"),
    ("bad_json", "provider_lookup_inconclusive"),
    ("unknown", "internal_or_unclassified_error"),
])
async def test_worker_reports_lookup_outcomes_without_affecting_accounting(db_session, caplog, scenario, expected):
    partner, payment, fake, _ = await lava_fixture(db_session)
    correlation_only = scenario == "correlation"
    if correlation_only:
        payment.reconciliation_snapshot = {**payment.reconciliation_snapshot, "creation_correlation_id": payment.id}
    else:
        payment.provider_reference = str(uuid4())
        payment.status = "active"
    await db_session.commit()
    observed = (payment.status, payment.provider_reference, payment.credited_at, partner.balance_rub)
    calls = []

    async def lookup(_identifier, **_kwargs):
        calls.append("lookup")
        request = httpx.Request("GET", "https://example.invalid/invoices/DO_NOT_LOG")
        if scenario == "timeout":
            raise LavaTopError("ReadTimeout") from httpx.ReadTimeout("DO_NOT_LOG", request=request)
        if scenario in {"service_unavailable", "unauthorized"}:
            code = 503 if scenario == "service_unavailable" else 401
            response = httpx.Response(code, request=request)
            raise LavaTopError("HTTPStatusError") from httpx.HTTPStatusError(
                "DO_NOT_LOG", request=request, response=response,
            )
        if scenario == "conflict":
            raise HTTPException(409, detail="payment_amount_or_currency_mismatch")
        if scenario == "incomplete":
            raise LavaTopError("invoice_lookup_incomplete")
        if scenario == "bad_json":
            raise LavaTopError("invalid_provider_response") from JSONDecodeError("DO_NOT_LOG", "", 0)
        if scenario == "unknown":
            raise RuntimeError("DO_NOT_LOG")
        return None

    fake.get_invoice = lookup
    fake.find_invoice_by_payment_id = lookup
    with caplog.at_level(logging.INFO, logger="app.payments.reconciliation"):
        await reconcile_lava_top_payments_once(
            session_factory=async_sessionmaker(db_session.bind, expire_on_commit=False), client=fake,
        )

    records = [row for row in caplog.records if row.msg == "lava_top_payment_reconciliation_batch"]
    assert len(records) == 1
    assert records[0].candidate_count == 1 and records[0].outcomes == {expected: 1}
    assert not ({"payment_id", "buyer_email", "provider_reference", "invoice_url"} & vars(records[0]).keys())
    assert "DO_NOT_LOG" not in repr(vars(records[0]))
    assert calls == ["lookup"]
    await db_session.refresh(payment)
    await db_session.refresh(partner)
    assert (payment.status, payment.provider_reference, payment.credited_at, partner.balance_rub) == observed
    assert await db_session.scalar(select(func.count()).select_from(LedgerEntry)) == 0
