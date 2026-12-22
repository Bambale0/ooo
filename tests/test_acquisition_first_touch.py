import re

import pytest
import test_github_signup_flow as github_tests
from sqlalchemy import select

from app.acquisition import context
from app.acquisition.models import PartnerAcquisition
from app.dashboard import web
from app.infrastructure.config import get_settings
from app.referrals.models import ReferralAttribution

browser = github_tests.browser
github = github_tests.github
pool = github_tests.pool
ORIGIN = "https://testserver"


@pytest.fixture
def capture_store(monkeypatch):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "public_api_base_url", ORIGIN)
    monkeypatch.setattr(cfg, "acquisition_enabled", True)
    entries = {}

    class Store:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def get(self, key):
            return entries.get(key)

        async def getdel(self, key):
            return entries.pop(key, None)

        async def set(self, key, value, *, nx, ex):
            assert nx and ex > 0
            if key in entries:
                return False
            entries[key] = value
            return True

    monkeypatch.setattr(context, "_store", Store)
    return entries


async def consent(browser, source, *, target="web"):
    return await browser.post("/a", data={
        "target": target, "utm_source": source, "utm_medium": "cpc", "utm_campaign": "public-pilot",
    }, headers={"origin": ORIGIN})


async def test_explicit_opt_in_and_first_touch_survive_github_signup(browser, github, pool, db_session, capture_store):
    landing = await browser.get("/a?utm_source=alpha&gclid=discarded")
    assert landing.status_code == 200 and "без сохранения" in landing.text
    assert "discarded" not in landing.text and not capture_store and "set-cookie" not in landing.headers
    wrong = await browser.post("/a", data={"target": "web", "utm_source": "alpha"}, headers={
        "origin": "https://other.invalid",
    })
    assert wrong.status_code == 403 and not capture_store
    assert (await consent(browser, "private@example.org")).status_code == 303 and not capture_store
    accepted = await consent(browser, "alpha")
    assert accepted.status_code == 303 and "HttpOnly" in accepted.headers["set-cookie"]
    assert "set-cookie" not in (await consent(browser, "beta")).headers
    assert len(capture_store) == 1
    response = await github_tests._finish(browser, await github_tests._start(browser, entry="/cabinet?lang=en"))
    assert response.status_code == 200 and '<html lang="en">' in response.text
    page = await browser.get("/cabinet/github/register")
    assert "Russian originals below are authoritative" in page.text
    data = {
        "csrf": re.search(r'name="csrf" value="([^"]+)"', page.text).group(1),
        "company_name": "Company", "project_name": "Sample",
        "accepted_terms": "yes", "accepted_privacy": "",
    }
    assert (await browser.post("/cabinet/github/register", data=data, headers={"origin": ORIGIN})).status_code == 422
    assert await db_session.scalar(select(PartnerAcquisition)) is None
    data["accepted_privacy"] = "yes"
    assert (await browser.post("/cabinet/github/register", data=data, headers={"origin": ORIGIN})).status_code == 200
    row = (await db_session.scalars(select(PartnerAcquisition))).one()
    assert (row.source, row.medium, row.campaign, row.channel) == ("alpha", "cpc", "public-pilot", "web")
    assert await web._read_session(browser.cookies[web._SESSION_COOKIE]) == row.partner_id
    referrer = await db_session.scalar(select(ReferralAttribution))
    assert referrer is None or referrer.referrer_partner_id is None


async def test_handoff_does_not_replace_first_and_is_single_use(browser, capture_store, monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_bot_username", "example_api_bot")
    assert (await consent(browser, "alpha")).status_code == 303
    link = (await consent(browser, "beta", target="telegram")).headers["location"]
    assert link.startswith("https://t.me/example_api_bot?start=acq_")
    token = link.split("acq_", 1)[1]
    await context.accept_telegram_handoff(token, "701")
    await context.accept_telegram_handoff(token, "702")
    assert (await context.load_context(telegram_id="701"))["source"] == "alpha"
    assert await context.load_context(telegram_id="702") is None
