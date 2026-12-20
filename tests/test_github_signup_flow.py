"""GitHub cabinet integration using isolated DB/session storage and provider boundary."""

import re
from decimal import Decimal
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
import test_web_cabinet as telegram_tests
import test_yandex_signup as signup_tests
from pydantic import SecretStr
from sqlalchemy import func, select

from app.accounts.models import ConsentAcceptance, Partner, PartnerApplication, PartnerIdentity
from app.catalog.models import Model, PartnerPrice
from app.dashboard import github_login, github_signup, web, yandex
from app.infrastructure.config import get_settings
from app.providers.models import ProviderCredential
from app.referrals import web_context
from app.referrals.models import ReferralAttribution, ReferralProfile
from app.referrals.web_switch import set_web_referrals

browser = telegram_tests.browser
web_partner = telegram_tests.web_partner
pool = signup_tests.pool
ORIGIN = "https://testserver"


@pytest.fixture
def github(monkeypatch, browser):
    settings = get_settings()
    for name, value in {
        "public_api_base_url": ORIGIN,
        "github_oauth_enabled": True,
        "github_client_id": "test-client",
        "github_client_secret": SecretStr("test-client-secret"),
        "github_callback_url": ORIGIN + "/cabinet/github/callback",
        "terms_url": ORIGIN + "/terms",
        "privacy_policy_url": ORIGIN + "/privacy",
    }.items():
        monkeypatch.setattr(settings, name, value)
    flows, signups, tokens = {}, {}, {}

    async def save(state, nonce, data):
        flows[yandex._flow_key(state, nonce)] = data
        if data["mode"] == "link":
            tokens[data["session_key"]] = browser.cookies[web._SESSION_COOKIE]

    async def take(state, nonce):
        return flows.pop(yandex._flow_key(state, nonce), None)

    async def bound(key, *, destroy=False):
        token = tokens.get(key)
        if token is None:
            return None
        partner_id = await web._read_session(token)
        if destroy:
            await web._destroy_session(token)
        return partner_id

    async def subject(self, client, code, verifier):
        assert code.isdecimal() and len(verifier) == 43
        return code

    async def save_signup(token, data):
        signups[token] = data

    async def read_signup(token, *, consume=False):
        return signups.pop(token, None) if consume else signups.get(token)

    monkeypatch.setattr(yandex, "_save_flow", save)
    monkeypatch.setattr(yandex, "_take_flow", take)
    monkeypatch.setattr(yandex, "_bound_session", bound)
    monkeypatch.setattr(github_login.GitHubOAuth, "subject", subject)
    monkeypatch.setattr(github_signup, "_save", save_signup)
    monkeypatch.setattr(github_signup, "_read", read_signup)
    return flows


def test_github_enabled_on_browser_not_telegram_studio(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "telegram_bot_username", "example_api_bot")
    assert b'/cabinet/github/start' not in web._login_page("a" * 43).body
    monkeypatch.setattr(github_login, "available", lambda: True)
    assert b'/cabinet/github/start' in web._login_page("a" * 43).body
    assert b'/cabinet/github/start' not in web._login_page("a" * 43, telegram_studio=True).body


async def _start(browser, mode="login", *, entry=""):
    page = await browser.get(entry or "/cabinet" + ("?section=settings" if mode == "link" else ""))
    if mode == "link":
        assert "Подключить GitHub" in page.text
        csrf = web._csrf_for_session(browser.cookies[web._SESSION_COOKIE], get_settings().telegram_bot_token or "")
    else:
        csrf = re.search(r'<meta name="tg-login-csrf" content="([^"]+)"', page.text).group(1)
    model = re.search(r'name="model" value="([^"]*)"', page.text)
    return await browser.post(
        "/cabinet/github/start", data={"mode": mode, "csrf": csrf, "model": model.group(1) if model else ""},
        headers={"origin": ORIGIN},
    )


async def _finish(browser, started, subject="713"):
    assert started.status_code == 303
    state = parse_qs(urlsplit(started.headers["location"]).query)["state"][0]
    return await browser.get(
        "/cabinet/github/callback", params={"state": state, "code": subject},
        headers={"Cookie": f"{github_login._COOKIE}={browser.cookies.get(github_login._COOKIE, '')}"},
    )


async def test_invite_then_github_signup_and_login_preserve_first_touch(browser, github, pool, db_session, monkeypatch):
    codes = ("INVITEAAAA", "INVITEBBBB")
    owners = [Partner(company_name=code, project_name="Referral") for code in codes]
    owners[1].telegram_id = "523456799"
    db_session.add_all(owners)
    await db_session.flush()
    owner_a = owners[0].id
    db_session.add_all([ReferralProfile(partner_id=p.id, code=c) for p, c in zip(owners, codes, strict=True)])
    sample = Model(slug="happywan", name="HappyWan", modality="video", status="production")
    db_session.add(sample)
    await db_session.flush()
    db_session.add(PartnerPrice(
        model_id=sample.id, price_rub=Decimal("3.50"), provider_cost_usdt=Decimal("0.01"),
        mode="default", resolution="default", billing_unit="generation",
    ))
    await set_web_referrals(db_session, enabled=True, actor_id=None)
    await db_session.commit()
    entries = {}

    class Store:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def get(self, key):
            return entries.get(key)

        async def set(self, key, value, *, ex, nx):
            assert ex == web_context.TTL_SECONDS and nx
            entries[key] = value
            return True

    monkeypatch.setattr(web_context, "_client", Store)
    assert (await browser.get(f"/r/{codes[0]}")).status_code == 303
    code_cookie = browser.cookies[web_context.COOKIE]
    assert (await browser.get(f"/r/{codes[1]}")).status_code == 303
    assert browser.cookies[web_context.COOKIE] == code_cookie
    model = await browser.get("/models/happywan?lang=en")
    assert model.status_code == 200
    launch = re.search(r'href="([^"]*/cabinet\?[^"]*model=happywan[^"]*)"', model.text)
    assert launch
    response = await _finish(browser, await _start(browser, entry=unescape(launch.group(1))))
    assert response.status_code == 200 and "/cabinet/github/register" in response.text
    assert web._SESSION_COOKIE not in browser.cookies
    page = await browser.get("/cabinet/github/register")
    assert page.status_code == 200
    assert await db_session.scalar(select(func.count()).select_from(Partner)) == 2
    data = {
        "csrf": re.search(r'name="csrf" value="([^"]+)"', page.text).group(1),
        "company_name": "Independent Company", "project_name": "GitHub Project",
        "accepted_terms": "yes", "accepted_privacy": "yes",
    }
    assert (await browser.post("/cabinet/github/register", data={**data, "accepted_privacy": ""},
                               headers={"origin": ORIGIN})).status_code == 422
    assert await db_session.scalar(select(func.count()).select_from(PartnerApplication)) == 0
    assert await db_session.scalar(select(ReferralAttribution)) is None
    completed = await browser.post("/cabinet/github/register", data=data, headers={"origin": ORIGIN})
    assert completed.status_code == 200 and "model=happywan" in completed.text
    assert web_context.COOKIE not in browser.cookies
    session = browser.cookies[web._SESSION_COOKIE]
    partner_id = await web._read_session(session)
    partner = await db_session.get(Partner, partner_id)
    identity = await db_session.scalar(select(PartnerIdentity))
    assert (identity.provider, identity.subject, identity.partner_id) == ("github", "713", partner_id)
    application = await db_session.get(PartnerApplication, partner.application_id)
    assert (application.telegram_id, application.yandex_subject, application.github_subject) == (None, None, "713")
    assert partner.telegram_id is None and partner.balance_rub == Decimal("0")
    assert await db_session.scalar(select(func.count()).select_from(ConsentAcceptance)) == 2
    assert await db_session.scalar(select(func.count()).select_from(ProviderCredential)) == 1
    csrf = web._csrf_for_session(session, get_settings().telegram_bot_token or "")
    assert (await browser.post("/cabinet/logout", data={"csrf": csrf})).status_code == 303
    assert (await browser.get(f"/r/{codes[1]}")).status_code == 303
    assert (await _finish(browser, await _start(browser))).status_code == 200
    assert await web._read_session(browser.cookies[web._SESSION_COOKIE]) == partner_id
    assert await db_session.scalar(select(func.count()).select_from(PartnerApplication)) == 1
    assert await db_session.scalar(select(func.count()).select_from(Partner)) == 3
    row = (await db_session.scalars(select(ReferralAttribution))).one()
    assert (row.referrer_partner_id, row.referred_partner_id) == (owner_a, partner_id)
    session = browser.cookies[web._SESSION_COOKIE]
    csrf = web._csrf_for_session(session, get_settings().telegram_bot_token or "")
    assert (await browser.post("/cabinet/logout", data={"csrf": csrf})).status_code == 303
    assert (await telegram_tests._login(browser, 523456799)).status_code == 200
    assert browser.cookies.get(web_context.COOKIE)
    assert (await _finish(browser, await _start(browser, "link"), subject="714")).status_code == 200
    saved = (await db_session.scalars(select(ReferralAttribution))).one()
    assert (saved.referrer_partner_id, saved.referred_partner_id) == (owner_a, partner_id)


async def test_expired_session_and_identity_conflict(browser, github, web_partner, db_session):
    own, other, _ = web_partner
    assert (await telegram_tests._login(browser, int(own.telegram_id))).status_code == 200
    original = browser.cookies[web._SESSION_COOKIE]
    stale = await _start(browser, "link")
    await web._destroy_session(original)
    assert (await _finish(browser, stale)).status_code == 403
    assert await db_session.scalar(select(PartnerIdentity)) is None

    assert (await telegram_tests._login(browser, int(own.telegram_id))).status_code == 200
    old_session = browser.cookies[web._SESSION_COOKIE]
    response = await _finish(browser, await _start(browser, "link"))
    assert response.status_code == 200
    assert await web._read_session(old_session) is None
    assert await web._read_session(browser.cookies[web._SESSION_COOKIE]) == own.id
    assert "GitHub подключён" in (await browser.get("/cabinet?section=settings")).text
    saved_id, second_id = own.id, int(other.telegram_id)
    session = browser.cookies[web._SESSION_COOKIE]
    csrf = web._csrf_for_session(session, get_settings().telegram_bot_token or "")
    assert (await browser.post("/cabinet/logout", data={"csrf": csrf})).status_code == 303
    assert (await telegram_tests._login(browser, second_id)).status_code == 200
    assert (await _finish(browser, await _start(browser, "link"))).status_code == 409
    identity = await db_session.scalar(select(PartnerIdentity))
    assert identity.partner_id == saved_id


async def test_english_signup_keeps_bound_locale_and_authoritative_consent(browser, github):
    from app.dashboard.account_locale import COOKIE

    started = await _start(browser, entry="/cabinet?lang=en")
    assert browser.cookies[COOKIE] == "en"
    browser.cookies.delete(COOKIE)
    callback = await _finish(browser, started)
    assert callback.status_code == 200 and '<html lang="en">' in callback.text
    form = await browser.get("/cabinet/github/register")
    assert form.status_code == 200
    assert "Russian originals below are authoritative" in form.text
    assert 'name="accepted_terms" value="yes" required' in form.text
    assert 'name="accepted_privacy" value="yes" required' in form.text
    assert f'href="{ORIGIN}/terms"' in form.text
    token = re.search(r'name="csrf" value="([^"]+)"', form.text).group(1)
    response = await browser.post(
        "/cabinet/github/register", headers={"origin": ORIGIN},
        data={"csrf": token, "company_name": "Company", "project_name": "Project"},
    )
    assert response.status_code == 422 and "Accept both documents" in response.text
