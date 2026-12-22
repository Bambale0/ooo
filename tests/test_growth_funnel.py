"""Growth-01: decision-grade milestones from existing durable business records."""

import csv
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import StringIO
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.accounts.models import ApiKey, Partner
from app.billing.models import LedgerEntry
from app.generations.models import Generation
from app.media.models import MediaAsset
from app.payments.models import PaymentInvoice, PaymentRefund

START = datetime(2025, 12, 1, tzinfo=UTC)
END = START + timedelta(days=7)
AS_OF = START + timedelta(days=14)
URL = "/api/v1/reporting/growth/funnel"
PARAMS = {"cohort_from": START.isoformat(), "cohort_to": END.isoformat(), "as_of": AS_OF.isoformat()}


def test_sales_evidence_rejects_duplicate_and_missing_rows():
    from app.reporting.verify_sales import indexed

    with pytest.raises(ValueError, match="coverage"):
        indexed([{"partner_id": "a"}, {"partner_id": "a"}], 2)
    with pytest.raises(ValueError, match="coverage"):
        indexed([], 1)


async def test_sales_evidence_checks_every_page_and_detects_drift(db_session, monkeypatch):
    from app.reporting import verify_sales

    a = await partner(db_session, "private-sales-owner")
    await partner(db_session, "private-sales-empty")
    await key(db_session, a, "private-sales-key")
    await invoice(db_session, a, "private-sales-invoice")
    await db_session.commit()
    before = await db_session.scalar(select(func.count()).select_from(LedgerEntry))
    result = await verify_sales.check_window(db_session, START, END, AS_OF, limit=1)
    assert result["discrepancies"] == []
    assert result["registrations"] == 2 and result["pages"] == 2
    assert a.id not in str(result) and "private-sales" not in str(result)
    original = verify_sales.sales_report

    async def drift(*args, **kwargs):
        page = await original(*args, **kwargs)
        if page["next_cursor"] is None:
            page["items"][0]["margin_usdt"] = "0.000000"
            page["items"][0]["gross_credited_rub"] = "1.01"
        return page

    monkeypatch.setattr(verify_sales, "sales_report", drift)
    result = await verify_sales.check_window(db_session, START, END, AS_OF, limit=1)
    assert result["discrepancies"] == ["cash", "economics"]
    assert await db_session.scalar(select(func.count()).select_from(LedgerEntry)) == before


async def partner(db, name, *, created_at=START, admin=False):
    owner = Partner(company_name=name, project_name="test", created_at=created_at, is_admin=admin)
    db.add(owner)
    await db.flush()
    return owner


async def key(db, owner, name):
    db.add(ApiKey(partner_id=owner.id, name=name, key_hash=f"test-hash-{name}", key_prefix="test", created_at=START))
    await db.flush()


async def gen(db, owner, name, *, status="completed", finalized=None, result=None, charge=None, payload=None,
              mode="chat/completions"):
    g = Generation(
        partner_id=owner.id, model_id="model", model_slug="test", mode=mode, resolution="default",
        idempotency_key=name, partner_price_rub=Decimal("9"), prompt="not for analytics", status=status,
        created_at=START, client_finalized_at=finalized, result_url=result, actual_charge_rub=charge,
        billing_status="charged" if charge is not None else "pending", request_payload=payload,
    )
    db.add(g)
    await db.flush()
    return g


async def ledger(db, owner, op, idem, amount, *, at=START, generation_id=None, note=None):
    db.add(LedgerEntry(partner_id=owner.id, operation_type=op, amount_rub=Decimal(amount),
                       balance_after_rub=Decimal("0"), idempotency_key=idem, created_at=at,
                       generation_id=generation_id, description=note))
    await db.flush()


async def invoice(db, owner, name, *, amount="100", at=START, paid=True, credited=True, proof=True):
    item = PaymentInvoice(partner_id=owner.id, provider="lava_top", provider_reference=name,
                          idempotency_key=name, requested_rub=Decimal(amount), created_at=START,
                          status="credited" if credited else "paid_waiting_credit",
                          paid_at=at if paid else None, credited_at=at if credited else None)
    db.add(item)
    await db.flush()
    if proof:
        await ledger(db, owner, "payment_credit", f"payment-credit-retail:{item.id}", amount, at=at)
    return item


async def test_growth_funnel_distinguishes_real_milestones_and_cash(client, db_session, admin_headers):
    db = db_session
    a = await partner(db, "first")
    b = await partner(db, "second")
    c = await partner(db, "no-evidence")
    staff = await partner(db, "internal", admin=True)
    outside = await partner(db, "other-cohort", created_at=START - timedelta(days=1))
    await key(db, a, "one")
    await key(db, a, "two")
    await key(db, b, "three")
    # Neither a queued request, failed result, trial, playground nor history with
    # no durable completion timestamp can convert a commercial partner.
    await gen(db, a, "queued", status="queued", finalized=START)
    await gen(db, c, "failed", status="failed", finalized=START)
    await gen(db, c, "trial", finalized=START, payload={"trial_telegram_id": "test"})
    await gen(db, c, "playground:abc", finalized=START)
    await gen(db, c, "legacy-unknown")
    await gen(db, c, "video-without-asset", mode="videos/generations",
              finalized=START, result="https://example.test/unverified")
    await gen(db, a, "first-success", finalized=START + timedelta(days=1))
    paid = await gen(db, a, "second-success", finalized=START + timedelta(days=2), charge=Decimal("9.00"))
    await ledger(db, a, "generation_usage_charge", f"generation-usage:{paid.id}", "-9",
                 generation_id=paid.id, at=START + timedelta(days=2))
    # Historical video asset is durable completion evidence. No guessed created_at fallback.
    video = await gen(db, b, "video", mode="videos/generations", result="https://example.test/result")
    db.add(MediaAsset(generation_id=video.id, partner_id=b.id, kind="video", status="provider_ready",
                      provider="test", provider_content_url="https://example.test/upstream",
                      public_url=video.result_url, created_at=START + timedelta(days=2)))
    await gen(db, staff, "internal", finalized=START)
    await gen(db, outside, "outside", finalized=START)
    first = await invoice(db, a, "first-payment", amount="100", at=START + timedelta(days=3))
    await invoice(db, a, "repeat-payment", amount="200", at=START + timedelta(days=4))
    await invoice(db, b, "single-payment", amount="50", at=START + timedelta(days=2))
    await invoice(db, c, "no-credit", credited=False, proof=False)
    await invoice(db, c, "no-ledger", proof=False)
    missing_ref = await invoice(db, c, "no-external-reference")
    missing_ref.provider_reference = None
    # Legacy confirmed credits may have no paid_at; ledger and external ID still prove credit.
    first.paid_at = None
    await invoice(db, staff, "staff-payment")
    await invoice(db, outside, "outside-payment")
    await invoice(db, b, "future-payment", at=AS_OF + timedelta(days=1))
    # Correction preserves the purchase milestone and changes net, not gross.
    refund = PaymentRefund(payment_invoice_id=first.id, amount_rub=Decimal("40"),
                           idempotency_key="refund", reason="test", created_at=START + timedelta(days=5))
    db.add(refund)
    first.status = "partially_refunded"
    first.refunded_rub = Decimal("40")
    await db.flush()
    await ledger(db, a, "payment_refund_adjustment", f"payment-refund-retail:{refund.id}", "-40",
                 at=START + timedelta(days=5))
    await ledger(db, c, "manual_adjustment", "manual-extra", "999")
    await db.commit()
    response = await client.get(URL, params=PARAMS, headers=admin_headers)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["counts"] == {
        "partner_registered": 3, "first_api_key_created": 2, "first_api_success": 2,
        "first_paid_api_success": 1, "first_topup_credited": 2, "repeat_topup_credited": 1,
        "topup_credited": 3,
    }
    assert result["cash"] == {"gross_credited_rub": "350.00", "refunds_rub": "40.00", "net_credited_rub": "310.00"}
    assert result["data_quality"]["credited_invoices_without_evidence"] == 2
    assert result["data_quality"]["completed_generations_without_timestamp"] == 2
    assert response.headers["cache-control"] == "private, no-store"
    assert (await client.get(URL, params=PARAMS, headers=admin_headers)).json() == result


async def test_growth_funnel_requires_admin_and_bounded_aware_dates(client, admin_headers):
    assert (await client.get(URL, params=PARAMS)).status_code == 401
    assert (await client.get(URL, params=PARAMS, headers={"Authorization": "Bearer partner-key"})).status_code == 401
    invalid = {**PARAMS, "cohort_to": START.isoformat()}
    assert (await client.get(URL, params=invalid, headers=admin_headers)).status_code == 422
    invalid = {**PARAMS, "cohort_from": "2025-12-01T00:00:00"}
    assert (await client.get(URL, params=invalid, headers=admin_headers)).status_code == 422


async def test_growth_uses_real_native_and_credit_replay_paths(client, db_session, admin_headers, monkeypatch):
    import httpx

    from app.payments.service import credit_paid_invoice, record_confirmed_refund
    from tests.test_native_inference import setup

    calls = []

    def handler(request):
        calls.append(request.method)
        return httpx.Response(200, json={
            "id": "private-id", "output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}],
            "usage": {"input_tokens": 10, "output_tokens": 20},
        })

    db = db_session
    owner, headers, upstream = await setup(db, monkeypatch, handler)
    try:
        body = {"model": "gpt-5.4", "input": "Hello"}
        response = await client.post("/v1/responses", headers=headers, json=body)
        assert response.status_code == 200
        assert (await client.post("/v1/responses", headers=headers, json=body)).status_code == 200
        assert calls == ["POST"]
        g = await db.get(Generation, response.json()["id"])
        assert g.request_payload["growth_origin"] == "api"
        payments = []
        for number in (8123, 8124):
            item = PaymentInvoice(partner_id=owner.id, provider="crypto_pay", provider_invoice_id=number,
                                  idempotency_key=f"credit-{number}", requested_rub=Decimal("100"),
                                  status="paid_waiting_credit")
            db.add(item)
            await db.flush()
            await credit_paid_invoice(db, payment_id=item.id)
            await db.commit()
            await credit_paid_invoice(db, payment_id=item.id)
            await db.commit()
            payments.append(item)
        for _ in range(2):
            await record_confirmed_refund(db, payment_id=payments[0].id, amount_rub=Decimal("25"),
                                          idempotency_key="refund-1", reason="test")
            await db.commit()
        end = datetime.now(UTC)
        params = {"cohort_from": (end - timedelta(days=1)).isoformat(), "cohort_to": end.isoformat()}
        result = await client.get(URL, params=params, headers=admin_headers)
        assert result.status_code == 200, result.text
        counts = result.json()["counts"]
        assert counts["first_api_success"] == counts["first_paid_api_success"] == 1
        assert counts["first_topup_credited"] == counts["repeat_topup_credited"] == 1
        assert counts["topup_credited"] == 2
        assert result.json()["cash"] == {"gross_credited_rub": "200.00", "refunds_rub": "25.00",
                                          "net_credited_rub": "175.00"}
    finally:
        await upstream.aclose()


async def test_growth_funnel_empty_cohort(client, admin_headers):
    response = await client.get(URL, params=PARAMS, headers=admin_headers)
    assert response.status_code == 200
    report = response.json()
    assert set(report["counts"].values()) == {0}
    assert set(report["cash"].values()) == {"0.00"}
    assert set(report["data_quality"].values()) == {0}


@pytest.mark.integration
async def test_growth_projection_on_migrated_postgres():
    """Exercise JSON and numeric expressions against actual Postgres, not just SQLite."""
    from app.reporting.growth import growth_economics, growth_funnel, growth_milestones

    url = os.getenv("TEST_POSTGRES_DATABASE_URL")
    if not url:
        pytest.skip("TEST_POSTGRES_DATABASE_URL is not configured")
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tag = str(uuid4())
    cohort_start = datetime(2000, 1, 1, tzinfo=UTC)
    try:
        async with factory() as db:
            owner = await partner(db, tag, created_at=cohort_start)
            await key(db, owner, tag)
            paid = await gen(db, owner, tag, finalized=START, charge=Decimal("9.00"), payload={"growth_origin": "api"})
            await ledger(db, owner, "generation_usage_charge", f"generation-usage:{paid.id}", "-9",
                         generation_id=paid.id)
            await gen(db, owner, f"playground:{tag}", finalized=START, payload={"growth_origin": "playground"})
            first = await invoice(db, owner, f"one-{tag}")
            second = await invoice(db, owner, f"two-{tag}")
            report = await growth_funnel(db, cohort_start, cohort_start + timedelta(days=1), AS_OF)
            assert report["counts"] == {
                "partner_registered": 1, "first_api_key_created": 1, "first_api_success": 1,
                "first_paid_api_success": 1, "first_topup_credited": 1, "repeat_topup_credited": 1,
                "topup_credited": 2,
            }
            assert report["cash"]["gross_credited_rub"] == "200.00"
            paid.actual_provider_cost_usdt = Decimal("0.12")
            paid.rub_per_usdt_snapshot = Decimal("90")
            await db.flush()
            economics = await growth_economics(db, START, END, owner.id)
            assert economics["settled_rub"] == "9.00"
            assert economics["margin_usdt"] == "-0.020000"
            assert economics["margin_percent"] == "-20.00"
            detail = (await growth_milestones(db, cohort_start, cohort_start + timedelta(days=1), AS_OF))["items"][0]
            assert detail["partner_id"] == owner.id
            assert detail["first_api_success"]["source_id"] == paid.id
            assert detail["first_paid_api_success"]["source_id"] == paid.id
            assert [detail[m]["source_id"] for m in ("first_topup_credited", "repeat_topup_credited")] == sorted(
                (first.id, second.id)
            )
            await db.rollback()
    finally:
        await engine.dispose()


async def test_growth_milestone_details_choose_earliest_with_stable_ties(client, db_session, admin_headers):
    db = db_session
    a = await partner(db, "detail-a")
    b = await partner(db, "detail-b")
    staff = await partner(db, "detail-staff", admin=True)
    await key(db, a, "details-key")
    first = await gen(db, a, "detail-first", finalized=START + timedelta(days=1))
    tied = await gen(db, a, "detail-tie", finalized=first.client_finalized_at)
    paid = await gen(db, a, "detail-paid", finalized=START + timedelta(days=2),
                     charge=Decimal("3.00"), payload={"growth_origin": "api"})
    await ledger(db, a, "generation_usage_charge", f"generation-usage:{paid.id}", "-3", generation_id=paid.id)
    await gen(db, a, "playground:earlier", finalized=START)
    await gen(db, staff, "detail-staff", finalized=START)
    topups = [
        await invoice(db, a, "detail-one", at=START + timedelta(days=3)),
        await invoice(db, a, "detail-two", at=START + timedelta(days=3)),
    ]
    await invoice(db, a, "detail-later", at=START + timedelta(days=4))
    await invoice(db, b, "detail-unproven", proof=False)
    await db.commit()
    url = "/api/v1/reporting/growth/milestones"
    assert (await client.get(url, params=PARAMS)).status_code == 401
    page = await client.get(url, params={**PARAMS, "limit": 1}, headers=admin_headers)
    assert page.status_code == 200, page.text
    data = page.json()
    assert len(data["items"]) == 1
    assert data["next_cursor"] == data["items"][0]["partner_id"]
    next_page = await client.get(
        url, params={**PARAMS, "limit": 1, "cursor": data["next_cursor"]}, headers=admin_headers,
    )
    assert next_page.status_code == 200
    assert next_page.json()["next_cursor"] is None
    rows = {item["partner_id"]: item for item in data["items"] + next_page.json()["items"]}
    assert set(rows) == {a.id, b.id}
    detail = rows[a.id]
    assert detail["first_api_success"]["source_id"] == min(first.id, tied.id)
    assert detail["first_api_success"]["occurred_at"] == "2025-12-02T00:00:00Z"
    assert detail["first_paid_api_success"]["source_id"] == paid.id
    assert [detail[m]["source_id"] for m in ("first_topup_credited", "repeat_topup_credited")] == sorted(
        p.id for p in topups
    )
    assert detail["first_topup_credited"]["occurred_at"] == "2025-12-04T00:00:00Z"
    assert detail["first_api_key_created"]["source_id"]
    assert rows[b.id]["first_topup_credited"] is None
    assert rows[b.id]["first_api_success"] is None
    assert (await client.get(url, params={**PARAMS, "cursor": "not-a-uuid"}, headers=admin_headers)).status_code == 422
    assert (await client.get(url, params={**PARAMS, "limit": 0}, headers=admin_headers)).status_code == 422
    no_as_of = {k: v for k, v in PARAMS.items() if k != "as_of"}
    assert (await client.get(url, params={**no_as_of, "cursor": a.id}, headers=admin_headers)).status_code == 422
    assert (await client.get(url, params=PARAMS, headers={"Authorization": "Bearer partner-key"})).status_code == 401
    assert page.headers["cache-control"] == "private, no-store"


async def test_growth_insights_and_csv_match_verified_cohort(client, db_session, admin_headers):
    owner = await partner(db_session, "hidden-owner")
    await partner(db_session, "hidden-admin", admin=True)
    await invoice(db_session, owner, "hidden-invoice")
    await invoice(db_session, owner, "hidden-repeat", at=START + timedelta(days=2))
    await invoice(db_session, owner, "unverified", proof=False)
    await db_session.commit()
    for path in ("insights", "funnel.csv"):
        url = "/api/v1/reporting/growth/" + path
        assert (await client.get(url, params=PARAMS)).status_code == 401
        result = await client.get(url, headers=admin_headers, params=PARAMS)
        assert result.status_code == 200
        assert result.headers["cache-control"] == "private, no-store"
        assert owner.id not in result.text and "hidden" not in result.text
        if path == "insights":
            data = result.json()
            assert data["repeat"]["D7"] == {"eligible": 1, "converted": 1}
            assert data["repeat"]["D30"] == {"eligible": 0, "converted": 0}
            assert data["counts"]["partner_registered"] == 1
            assert data["time_seconds"]["repeat"]["median"] == 172800
        else:
            assert result.headers["content-type"].startswith("text/csv")
            assert "counts,repeat_topup_credited,1\r\n" in result.text
            assert "cash,gross_credited_rub,200.00\r\n" in result.text
            assert "data_quality,credited_invoices_without_evidence,1\r\n" in result.text


def test_growth_guards_expensive_payload_filter_with_current_page():
    from sqlalchemy.dialects import postgresql

    from app.reporting.growth import _milestone_projection, _projection

    for statement in (_projection(START, END, AS_OF), _milestone_projection(START, END, AS_OF, None, 1)):
        sql = " ".join(str(statement.compile(dialect=postgresql.dialect())).split())
        # A plain AND lets PostgreSQL evaluate the JSON predicates on unrelated tenants.
        assert "CASE WHEN (generations.partner_id IN (SELECT growth_cohort.id FROM growth_cohort)) THEN" in sql


async def test_growth_activation_partitions_key_holders_without_inventing_failures(client, db_session, admin_headers):
    db = db_session
    idle, attempted, unknown, active, keyless = [
        await partner(db, name) for name in ("idle", "attempted", "unknown", "active", "keyless")
    ]
    for owner in (idle, attempted, unknown, active):
        await key(db, owner, owner.id)
    await key(db, idle, "another")
    await gen(db, idle, "playground:excluded", finalized=START)
    await gen(db, idle, "trial", payload={"trial_telegram_id": "test"})
    future = await gen(db, idle, "future", status="failed")
    future.created_at = AS_OF
    await gen(db, attempted, "failed", status="failed")
    await gen(db, attempted, "pending", status="queued")
    await gen(db, unknown, "legacy")
    await gen(db, unknown, "error", status="failed")
    await gen(db, active, "old")
    await gen(db, active, "valid", finalized=START)
    await gen(db, keyless, "keyless", finalized=START)
    await db.commit()
    data = (await client.get(URL, params=PARAMS, headers=admin_headers)).json()
    assert data["activation"] == {
        "no_recorded_attempt": 1, "attempt_without_success": 1,
        "unverified_completion": 1, "verified_success": 1,
    }
    assert sum(data["activation"].values()) == data["counts"]["first_api_key_created"]
    assert data["counts"]["first_api_success"] == 2
    assert data["data_quality"]["completed_generations_without_timestamp"] == 2
    csv_result = await client.get(URL + ".csv", params=PARAMS, headers=admin_headers)
    assert "activation,no_recorded_attempt,1\r\n" in csv_result.text


async def test_growth_history_reconciles_pages_and_resumes(client, db_session, admin_headers):
    from app.infrastructure.metrics import GROWTH_RECONCILIATION_BATCHES

    def completed(outcome):
        sample = GROWTH_RECONCILIATION_BATCHES.collect()[0]
        return next((point.value for point in sample.samples
                     if point.name.endswith("_total") and point.labels == {"outcome": outcome}), 0)

    clean, findings = completed("clean"), completed("findings")
    for name in ("early", "other"):
        owner = await partner(db_session, name)
        await key(db_session, owner, name)
        await invoice(db_session, owner, name)
    await gen(db_session, owner, "incomplete")
    await partner(db_session, "late", created_at=START + timedelta(days=2))
    await db_session.commit()
    url = "/api/v1/reporting/growth/reconcile"
    assert (await client.get(url, params=PARAMS)).status_code == 401
    params = {**PARAMS, "batch_days": 2}
    page = await client.get(url, params=params, headers=admin_headers)
    assert page.status_code == 200
    data = page.json()
    assert data["next_from"] == "2025-12-03T00:00:00Z"
    assert data["counts"]["partner_registered"] == 2
    assert data["discrepancies"] == []
    assert data["data_quality"]["completed_generations_without_timestamp"] == 1
    assert data["alerts"] == ["completed_generations_without_timestamp"]
    assert owner.id not in page.text
    assert (await client.get(url, params=params, headers=admin_headers)).json() == data
    final = await client.get(url, params={**PARAMS, "cohort_from": data["next_from"]}, headers=admin_headers)
    assert final.json()["next_from"] is None
    assert final.json()["counts"]["partner_registered"] == 1
    assert final.json()["alerts"] == []
    assert (await client.get(url, params={**PARAMS, "batch_days": 0}, headers=admin_headers)).status_code == 422
    assert (await client.get(url, params={k: v for k, v in PARAMS.items() if k != "as_of"},
                             headers=admin_headers)).status_code == 422

    assert completed("clean") == clean + 1
    assert completed("findings") == findings + 2


async def test_growth_history_detects_orphan_ledger_without_changing_cash(client, db_session, admin_headers):
    owner = await partner(db_session, "orphan")
    await ledger(db_session, owner, "payment_credit", "payment-credit-retail:orphan", "10")
    await ledger(db_session, owner, "payment_refund_adjustment", "payment-refund-retail:orphan", "-3")
    await ledger(db_session, owner, "manual_adjustment", "manual-only", "100")
    await db_session.commit()
    response = await client.get("/api/v1/reporting/growth/reconcile", params=PARAMS, headers=admin_headers)
    result = response.json()
    assert result["discrepancies"] == ["topup_credited", "gross_credited_rub", "refunds_rub"]
    assert result["cash"]["net_credited_rub"] == "0.00"
    assert result["ledger"] == {"topup_credited": 1, "gross_credited_rub": "10.00", "refunds_rub": "3.00"}
    assert response.headers["cache-control"] == "private, no-store"


async def test_funding_uses_posting_period_and_separates_estimates(client, db_session, admin_headers):
    db = db_session
    a = await partner(db, "existing", created_at=START - timedelta(days=30))
    b = await partner(db, "new")
    staff = await partner(db, "staff", admin=True)
    await invoice(db, a, "lava")
    crypto = await invoice(db, b, "crypto", amount="80")
    crypto.provider, crypto.provider_invoice_id = "crypto_pay", 123
    await invoice(db, b, "unverified", proof=False)
    for i, (note, amount) in enumerate([
        (" карта ", "11.25"), ("Крипта", "22"), ("Тест", "10"), ("долг", "7"),
        ("возврат", "3"), ("private@example.com", "4"), ("Карта", "-5"), ("бонус", "2"),
    ]):
        await ledger(db, a, "manual_adjustment", f"manual-{i}", amount, note=note)
    await ledger(db, staff, "manual_adjustment", "staff", "111", note="карта")
    await ledger(db, a, "manual_adjustment", "later", "111", at=END)
    await ledger(db, a, "generation_reserve_release", "reserve", "222")
    await db.commit()
    url = "/api/v1/reporting/growth/funding"
    params = {"date_from": START.isoformat(), "date_to": END.isoformat()}
    for path in (url, url + ".csv"):
        assert (await client.get(path, params=params)).status_code == 401
    result = await client.get(url, params=params, headers=admin_headers)
    assert result.status_code == 200
    assert "private@example.com" not in result.text
    data = result.json()
    assert data["amounts_rub"]["crypto_pay"] == "80.00"
    assert data["amounts_rub"]["lava_top"] == "100.00"
    assert data["amounts_rub"]["manual_credit"] == "59.25"
    assert data["amounts_rub"]["manual_debit"] == "5.00"
    assert data["amounts_rub"]["gross_credits"] == "239.25"
    assert data["amounts_rub"]["net_funding"] == "234.25"
    assert data["amounts_rub"]["estimated_payments"] == "213.25"
    assert data["counts"]["manual_credit"] == 7
    assert data["counts"]["manual_unknown"] == 1
    assert data["counts"]["manual_bonus"] == 1
    assert data["counts"]["unverified_invoice"] == 1
    params["partner_id"] = a.id
    export = await client.get(url + ".csv", params=params, headers=admin_headers)
    assert "amounts_rub,gross_credits,159.25" in export.text
    assert "private@example.com" not in export.text
    assert export.headers["cache-control"] == "private, no-store"
    assert (await client.get(URL, params=PARAMS, headers=admin_headers)).json()["counts"]["topup_credited"] == 1


async def test_funding_refund_is_counted_by_own_date(client, db_session, admin_headers):
    owner = await partner(db_session, "old", created_at=START - timedelta(days=10))
    old = await invoice(db_session, owner, "prior", at=START - timedelta(days=1))
    old.status = "partially_refunded"
    refund = PaymentRefund(payment_invoice_id=old.id, amount_rub=Decimal("15"),
                           idempotency_key="later-refund", reason="test", created_at=START)
    db_session.add(refund)
    await db_session.flush()
    await ledger(db_session, owner, "payment_refund_adjustment", f"payment-refund-retail:{refund.id}", "-15")
    await db_session.commit()
    params = {"date_from": START.isoformat(), "date_to": END.isoformat()}
    url = "/api/v1/reporting/growth/funding"
    response = await client.get(url, params=params, headers=admin_headers)
    amounts = response.json()["amounts_rub"]
    assert amounts["gross_credits"] == "0.00"
    assert amounts["net_funding"] == "-15.00"
    assert amounts["provider_refund"] == "15.00"


async def test_manual_purpose_separates_declared_payments_from_notes(client, db_session, admin_headers):
    db = db_session
    a = await partner(db, "mixed", created_at=START - timedelta(days=2))
    b = await partner(db, "bonus")
    await invoice(db, a, "before", at=START - timedelta(days=1))
    await ledger(db, a, "manual_adjustment", "typed-a", "200", note="[funding:v1:card] Оплата картой")
    await ledger(db, a, "manual_adjustment", "third", "20", note="[funding:v1:cash] Оплата наличными")
    await ledger(db, b, "manual_adjustment", "typed-b", "50", note="[funding:v1:bonus] Бонус")
    await ledger(db, b, "manual_adjustment", "legacy", "100", note="карта")
    await ledger(db, b, "manual_adjustment", "bad", "-5", note="[funding:v1:card] Оплата картой")
    await ledger(db, b, "manual_adjustment", "unknown", "5", note="[funding:v1:card] другое")
    await db.commit()
    params = {"date_from": START.isoformat(), "date_to": END.isoformat()}
    url = "/api/v1/reporting/growth/funding"
    data = (await client.get(url, params=params, headers=admin_headers)).json()
    assert data["amounts_rub"]["manual_declared_payment"] == "220.00"
    assert data["amounts_rub"]["estimated_payments"] == "320.00"
    assert data["amounts_rub"]["manual_bonus"] == "50.00"
    assert data["counts"]["first_including_declared"] == 0
    assert data["counts"]["repeat_including_declared"] == 1
    assert data["counts"]["manual_declared_payment"] == 2
    assert data["counts"]["manual_unknown"] == 1


def test_reserved_purpose_is_not_free_text():
    from pydantic import ValidationError

    from app.billing.schemas import ManualAdjustmentCreate

    with pytest.raises(ValidationError, match="reserved_funding_marker"):
        ManualAdjustmentCreate(
            partner_id=str(uuid4()), amount_rub=Decimal("10"), idempotency_key="manual-test",
            description="[funding:v1:card] Оплата картой",
        )


async def test_two_manual_payments_same_period_count_both_milestones(client, db_session, admin_headers):
    owner = await partner(db_session, "twice")
    for i in range(3):
        await ledger(db_session, owner, "manual_adjustment", f"tx{i}", "10",
                     note="[funding:v1:crypto] Оплата криптовалютой")
    await db_session.commit()
    params = {"date_from": START.isoformat(), "date_to": END.isoformat()}
    data = (await client.get("/api/v1/reporting/growth/funding", params=params, headers=admin_headers)).json()
    assert data["counts"]["first_including_declared"] == data["counts"]["repeat_including_declared"] == 1
    assert data["amounts_rub"]["manual_declared_payment"] == "30.00"


async def test_growth_economics_reconciles_usage_and_historical_fx(client, db_session, admin_headers):
    db = db_session
    a = await partner(db, "paying")
    b = await partner(db, "incomplete")
    staff = await partner(db, "staff", admin=True)
    for owner, name, fx, cost, amount, at in (
        (a, "legacy", "100", "0.05", "1", START),
        (a, "regular", "50", "0.1", "-8", START),
        (a, "excluded", "100", "1", "-8", END),
        (a, "playground:excluded", "100", "1", "-8", START),
        (staff, "internal", "100", "1", "-8", START),
        (b, "no-cost", "50", None, "-8", START),
        (b, "no-fx", "0", "0.1", "-8", START),
        (b, "incorrect", "100", "0.01", "-7", START),
    ):
        g = await gen(db, owner, name, finalized=at, charge=Decimal("8"))
        g.rub_per_usdt_snapshot = Decimal(fx)
        g.actual_provider_cost_usdt = Decimal(cost) if cost else None
        op = "generation_usage_charge"
        if name == "legacy":
            await ledger(db, a, "generation_reserve", "old", "-9", generation_id=g.id, at=START - timedelta(days=1))
            op = "generation_usage_adjustment"
        await ledger(db, owner, op, f"generation-usage:{g.id}", amount, generation_id=g.id, at=at)
    await invoice(db, a, "not-consumption")
    await db.commit()
    url = "/api/v1/reporting/growth/economics"
    params = {"date_from": START.isoformat(), "date_to": END.isoformat()}
    for path in (url, url + ".csv"):
        assert (await client.get(path, params=params)).status_code == 401
    result = (await client.get(url, params=params, headers=admin_headers)).json()
    assert result["settled_rub"] == "32.00"
    assert result["unverified"] == 1
    assert result["missing_snapshots"] == 2
    assert result["margin_usdt"] is result["margin_percent"] is None
    params["partner_id"] = a.id
    response = await client.get(url, params=params, headers=admin_headers)
    assert "no-store" in response.headers["cache-control"]
    data = response.json()
    assert data["settled"] == 2
    assert data["settled_rub"] == "16.00"
    assert data["revenue_usdt"] == "0.240000"
    assert data["cost_usdt"] == "0.150000"
    assert data["margin_usdt"] == "0.090000"
    assert data["margin_percent"] == "37.50"
    export = await client.get(url + ".csv", params=params, headers=admin_headers)
    assert "margin_usdt,0.090000" in export.text
    assert a.id not in export.text
    params["partner_id"] = str(uuid4())
    empty = (await client.get(url, params=params, headers=admin_headers)).json()
    assert empty["settled"] == 0 and empty["margin_percent"] is None


async def test_sales_cohort_retention_and_quality(client, db_session, admin_headers, monkeypatch):
    from app.infrastructure.config import get_settings

    db = db_session
    a = await partner(db, "private-a")
    b = await partner(db, "private-b")
    await partner(db, "staff", admin=True)
    await key(db, a, "private-key")
    await key(db, a, "private-key2")
    await invoice(db, b, "private-invoice")
    await gen(db, b, "playground:excluded", finalized=START)
    for n in (0, 7):
        at = START + timedelta(days=n)
        g = await gen(db, a, f"paid{n}", finalized=at, charge=Decimal("3.45"))
        await ledger(db, a, "generation_usage_charge", f"generation-usage:{g.id}", "-3.45",
                     generation_id=g.id, at=at)
    await db.commit()
    url = URL.replace("funnel", "sales")
    assert (await client.get(url, params=PARAMS)).status_code == 401
    res = await client.get(url, params=PARAMS, headers=admin_headers)
    assert res.status_code == 200
    assert "private-" not in res.text and "not for analytics" not in res.text
    report = res.json()
    assert report["registered"] == 2
    assert report["settled_rub"] == "6.90"
    assert report["usage_retention"] == {"D7": {"eligible": 1, "converted": 1},
                                         "D30": {"eligible": 0, "converted": 0}}
    items = {x["partner_id"]: x for x in report["items"]}
    assert items[a.id]["share_percent"] == "100.00"
    assert items[a.id]["margin_usdt"] is None
    assert items[b.id]["priority"] == "paid_without_success"
    assert items[b.id]["gross_credited_rub"] == "100.00"
    assert items[b.id]["stage"] == "no_key"
    first = (await client.get(url, params=dict(PARAMS, limit=1), headers=admin_headers)).json()
    second = (await client.get(url, params=dict(PARAMS, limit=1, cursor=first["next_cursor"]),
                               headers=admin_headers)).json()
    assert first["items"] + second["items"] == report["items"]
    assert second["next_cursor"] is None
    assert first["settled_rub"] == second["settled_rub"]
    filtered = await client.get(url, params=dict(PARAMS, priority="paid_without_success"), headers=admin_headers)
    assert filtered.json()["items"] == [items[b.id]]
    assert (await client.get(url, params=dict(PARAMS, limit=101), headers=admin_headers)).status_code == 422
    monkeypatch.setattr(get_settings(), "founder_sales_enabled", False)
    assert (await client.get(url, params=PARAMS, headers=admin_headers)).status_code == 404


async def test_sales_cabinet_owner_only(client, db_session, monkeypatch):
    from app.dashboard import web
    from app.infrastructure.config import get_settings

    path = "/cabinet/admin/sales"
    assert (await client.get(path)).status_code == 401
    owner = await partner(db_session, "owner", admin=True)
    monkeypatch.setattr(get_settings(), "admin_telegram_id", "901")

    async def session(request, db):
        return owner, "user-session"

    monkeypatch.setattr(web, "_partner_from_cookie", session)
    assert (await client.get(path)).status_code == 403
    owner.telegram_id = "901"
    response = await client.get(path, params={"lang": "en"})
    assert response.status_code == 200 and "No matches" in response.text
    assert "no-store" in response.headers["cache-control"]

async def test_commercial_v1_reconciles_one_fixture_across_reports(client, db_session, admin_headers):
    """One exact synthetic cohort compared across all existing read-only surfaces."""
    db = db_session
    a = await partner(db, "cp07-private-name")
    b = await partner(db, "cp07-unverified")
    staff = await partner(db, "cp07-staff", admin=True)
    boundary = await partner(db, "cp07-cohort-end", created_at=END)
    await key(db, a, "cp07-private-key")
    await key(db, a, "cp07-duplicate-key")
    await key(db, staff, "cp07-staff-key")
    await gen(db, b, "playground:cp07-excluded", finalized=START)
    await gen(db, b, "cp07-cutoff", finalized=AS_OF)
    await gen(db, boundary, "cp07-outside-cohort", finalized=END)
    success = await gen(db, a, "cp07-first-success", finalized=START + timedelta(days=2))
    paid = await gen(db, a, "cp07-first-paid", finalized=START + timedelta(days=3), charge=Decimal("3.45"))
    await ledger(db, a, "generation_usage_charge", f"generation-usage:{paid.id}", "-3.45",
                 generation_id=paid.id, at=START + timedelta(days=3))
    first = await invoice(db, a, "cp07-private-first", amount="100", at=START + timedelta(days=1))
    second = await invoice(db, a, "cp07-private-second", amount="40", at=START + timedelta(days=4))
    await invoice(db, b, "cp07-unproven-invoice", proof=False)
    await invoice(db, b, "cp07-invoice-at-cutoff", at=AS_OF)
    await ledger(db, b, "manual_adjustment", "cp07-private-manual", "500")
    refund_at = START + timedelta(days=5)
    refund = PaymentRefund(payment_invoice_id=first.id, amount_rub=Decimal("10"),
                           idempotency_key="cp07-refund", reason="synthetic", created_at=refund_at)
    db.add(refund)
    first.status = "partially_refunded"
    first.refunded_rub = Decimal("10")
    await db.flush()
    await ledger(db, a, "payment_refund_adjustment", f"payment-refund-retail:{refund.id}", "-10", at=refund_at)
    await db.commit()

    counts = {
        "partner_registered": 2, "first_api_key_created": 1, "first_api_success": 1,
        "first_paid_api_success": 1, "first_topup_credited": 1, "repeat_topup_credited": 1,
    }
    cash = {"gross_credited_rub": "140.00", "refunds_rub": "10.00", "net_credited_rub": "130.00"}
    prefix = URL.removesuffix("funnel")

    async def report(name, **params):
        response = await client.get(prefix + name, params=dict(PARAMS, **params), headers=admin_headers)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
        return response

    before = tuple([await db.scalar(select(func.count()).select_from(table))
                    for table in (LedgerEntry, PaymentInvoice, PaymentRefund)])
    funnel = await report("funnel")
    insights = await report("insights")
    exported = await report("funnel.csv")
    page = (await report("milestones", limit=1)).json()
    last = (await report("milestones", limit=1, cursor=page["next_cursor"])).json()
    rows = {item["partner_id"]: item for item in page["items"] + last["items"]}
    assert last["next_cursor"] is None
    assert set(rows) == {a.id, b.id}
    assert rows[a.id]["first_api_success"]["source_id"] == success.id
    assert rows[a.id]["first_paid_api_success"]["source_id"] == paid.id
    assert rows[a.id]["first_topup_credited"]["source_id"] == first.id
    assert rows[a.id]["repeat_topup_credited"]["source_id"] == second.id
    assert {name: sum(item[name] is not None for item in rows.values())
            for name in counts if name != "partner_registered"} == {
        name: count for name, count in counts.items() if name != "partner_registered"
    }
    assert {payload["definition_version"] for payload in (funnel.json(), insights.json(), page, last)} == {1}
    assert funnel.json()["counts"] == {**counts, "topup_credited": 2}
    assert insights.json()["counts"] == counts
    assert insights.json()["time_seconds"]["success"] == {"n": 1, "median": 172800, "p90": 172800}
    assert insights.json()["repeat"] == {"D7": {"eligible": 1, "converted": 1},
                                         "D30": {"eligible": 0, "converted": 0}}
    assert funnel.json()["cash"] == cash
    csv_values = {(row["section"], row["metric"]): row["value"] for row in csv.DictReader(StringIO(exported.text))}
    assert csv_values["meta", "definition_version"] == "1"
    assert csv_values["meta", "as_of"] == "2025-12-15T00:00:00Z"
    assert {name: int(csv_values["counts", name]) for name in funnel.json()["counts"]} == funnel.json()["counts"]
    assert {name: csv_values["cash", name] for name in cash} == cash
    for response in (funnel, insights, exported):
        assert a.id not in response.text and first.id not in response.text and "cp07-private" not in response.text
    assert (await report("funnel")).json() == funnel.json()
    assert before == tuple([await db.scalar(select(func.count()).select_from(table))
                            for table in (LedgerEntry, PaymentInvoice, PaymentRefund)])
