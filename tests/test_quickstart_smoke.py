"""One isolated browser-to-public-API journey, with no live credentials or payments."""

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from html import unescape

import httpx
import pytest

from app.dashboard import web
from app.infrastructure.config import get_settings
from app.payments.models import PaymentInvoice
from app.payments.service import credit_paid_invoice
from tests.test_github_signup_flow import ORIGIN, _finish, _start
from tests.test_github_signup_flow import browser as browser  # noqa: F401
from tests.test_github_signup_flow import github as github  # noqa: F401
from tests.test_github_signup_flow import pool as pool  # noqa: F401
from tests.test_native_inference import setup


@pytest.mark.parametrize("locale", ["ru", "en"])
async def test_quickstart_first_verified_external_response(
    locale, browser, github, pool, client, db_session, admin_headers, monkeypatch,
):
    calls = []

    def fixture_response(request):
        calls.append(request.method)
        return httpx.Response(200, json={
            "id": "synthetic-provider-output",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}],
            "usage": {"input_tokens": 10, "output_tokens": 20},
        })

    # Reuse the native inference catalog/provider fixture; the helper's account is
    # not the tester, and is created outside the measured registration cohort.
    setup_owner, _, upstream = await setup(db_session, monkeypatch, fixture_response)
    async with upstream:
        cohort_start = datetime.now(UTC).replace(microsecond=0) - timedelta(seconds=1)
        setup_owner.created_at = cohort_start - timedelta(days=1)
        await db_session.commit()
        model = await browser.get("/models/gpt-5.4", params={"lang": locale})
        assert model.status_code == 200
        link = re.search(r'href="([^"]*/cabinet\?[^"]*model=gpt-5\.4[^"]*)"', model.text)
        assert link
        signup = await _finish(browser, await _start(browser, entry=unescape(link.group(1))))
        assert signup.status_code == 200 and "/cabinet/github/register" in signup.text
        form = await browser.get("/cabinet/github/register")
        assert form.status_code == 200 and f'<html lang="{locale}">' in form.text
        response = await browser.post("/cabinet/github/register", headers={"Origin": ORIGIN}, data={
            "csrf": re.search(r'name="csrf" value="([^"]+)"', form.text).group(1),
            "company_name": "Synthetic smoke", "project_name": "Quick Start",
            "accepted_terms": "yes", "accepted_privacy": "yes",
        })
        assert response.status_code == 200 and "model=gpt-5.4" in response.text

        cohort_end = datetime.now(UTC)
        session = browser.cookies[web._SESSION_COOKIE]
        partner_id = await web._read_session(session)
        csrf = web._csrf_for_session(session, get_settings().telegram_bot_token or "")
        created = await browser.post(
            "/cabinet/action", headers={"Origin": ORIGIN, "Accept": "application/json"},
            data={"action": "create_key", "csrf": csrf, "name": "Quick Start smoke"},
        )
        assert created.status_code == 200 and "no-store" in created.headers["cache-control"]
        secret = created.json()["apiKey"]
        payload = {"model": "gpt-5.4", "input": "Hello", "max_output_tokens": 128}
        external = {"Authorization": f"Bearer {secret}"}
        assert (await client.post(
            "/v1/responses", headers={**external, "Idempotency-Key": "smoke-before-funding"}, json=payload,
        )).status_code == 402
        assert not calls

        # Bring the account to a ready-to-test state through the existing
        # settlement function, using synthetic confirmed payment evidence only.
        payment = PaymentInvoice(
            partner_id=partner_id, provider="crypto_pay", provider_invoice_id=8123,
            idempotency_key="quickstart-smoke-credit", requested_rub=Decimal("100"),
            status="paid_waiting_credit",
        )
        db_session.add(payment)
        await db_session.flush()
        await credit_paid_invoice(db_session, payment_id=payment.id)
        await db_session.commit()
        ready_at = datetime.now(UTC)

        page = await browser.get("/cabinet", params={"section": "playground", "lang": locale})
        assert page.status_code == 200
        playground_headers = {
            "Origin": ORIGIN,
            "X-CSRF-Token": re.search(r'name="playground-csrf" content="([^"]+)"', page.text).group(1),
        }
        catalog = await browser.get("/cabinet/playground/catalog")
        assert catalog.status_code == 200 and secret not in catalog.text
        request = {
            "protocol": "responses", "api_key_id": catalog.json()["keys"][0]["id"],
            "body": payload, "idempotency_key": "quickstart-smoke-playground",
        }
        quote = await browser.post("/cabinet/playground/quote", json=request, headers=playground_headers)
        assert quote.status_code == 200
        playground = await browser.post(
            "/cabinet/playground/run", json={**request, "quote_token": quote.json()["quote_token"]},
            headers=playground_headers,
        )
        assert playground.status_code == 200 and calls == ["POST"]

        async def report(path, *, as_of):
            result = await client.get(f"/api/v1/reporting/growth/{path}", headers=admin_headers, params={
                "cohort_from": cohort_start.isoformat(),
                "cohort_to": cohort_end.isoformat(), "as_of": as_of.isoformat(),
            })
            assert result.status_code == 200
            return result.json()

        before = datetime.now(UTC)
        excluded = await report("funnel", as_of=before)
        assert excluded["counts"]["partner_registered"] == 1
        assert excluded["counts"]["first_api_key_created"] == 1
        assert excluded["counts"]["first_topup_credited"] == 1
        assert excluded["counts"]["first_api_success"] == excluded["counts"]["first_paid_api_success"] == 0

        request_started_at = datetime.now(UTC)
        native = await client.post(
            "/v1/responses", json=payload, headers={**external, "Idempotency-Key": "quickstart-smoke-native"},
        )
        observed_at = datetime.now(UTC)
        assert native.status_code == 200 and calls == ["POST", "POST"]
        assert native.json()["output"][0]["content"][0]["text"] == "OK"
        assert native.json()["id"] != playground.headers["x-request-id"]

        after = observed_at + timedelta(microseconds=1)
        milestones = (await report("milestones", as_of=after))["items"]
        assert len(milestones) == 1 and milestones[0]["partner_id"] == partner_id
        proven = milestones[0]["first_api_success"]
        assert proven["source_id"] == native.json()["id"]
        assert milestones[0]["first_paid_api_success"] == proven
        registered_at = datetime.fromisoformat(milestones[0]["registered_at"])
        finalized_at = datetime.fromisoformat(proven["occurred_at"])
        assert cohort_start <= registered_at <= ready_at <= request_started_at <= finalized_at <= observed_at
        assert (await report("funnel", as_of=before))["counts"]["first_api_success"] == 0
        reconciliation = await report("reconcile", as_of=after)
        assert reconciliation["discrepancies"] == []
        assert reconciliation["counts"]["first_api_success"] == reconciliation["counts"]["first_paid_api_success"] == 1

        # Diagnostic baseline only: no performance threshold or production claim.
        print(
            f"synthetic quickstart {locale}, n=1, failures=0, "
            f"registration_to_success_ms={(finalized_at - registered_at).total_seconds() * 1000:.1f}, "
            f"ready_to_success_ms={(finalized_at - ready_at).total_seconds() * 1000:.1f}"
        )
