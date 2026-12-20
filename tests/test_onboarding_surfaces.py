"""Authenticated, one-time navigation between the existing two surfaces."""
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from html import unescape
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import func, select

import tests.test_portal as portal_tests
from app.accounts.models import ApiKey, Partner
from app.infrastructure.config import get_settings
from app.telegram import handlers
from app.telegram.i18n import locale_scope

portal_browser = portal_tests.portal_browser
portal_accounts = portal_tests.portal_accounts
BASE = "/cabinet/onboarding"
ORIGIN = "https://testserver"


@pytest.fixture
def rollout(monkeypatch):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "public_api_base_url", ORIGIN)
    monkeypatch.setattr(cfg, "onboarding_enabled", True)
    monkeypatch.setattr(cfg, "onboarding_cohort_from", datetime.now(UTC) - timedelta(days=1))
    return cfg


async def test_flag_and_existing_cabinet_entry(portal_browser, portal_accounts, rollout):
    own, _, _, _, _ = portal_accounts
    csrf = await portal_tests._authenticate(portal_browser, own)
    entry = await portal_browser.get("/cabinet/workspace-data")
    assert entry.json()["onboardingAvailable"] is True
    page = await portal_browser.get(BASE + "?lang=en")
    assert page.status_code == 200 and '<html lang="en">' in page.text and "Get started" in page.text
    assert "private, no-store" == page.headers["cache-control"]
    assert 'href="/cabinet?section=models&amp;lang=en"' in page.text
    updated = await portal_browser.post(BASE, data={
        "csrf": csrf, "revision": "0", "action": "select_intent", "intent": "migration", "lang": "en",
    }, headers={"origin": ORIGIN})
    assert updated.status_code == 303 and updated.headers["location"] == BASE + "?lang=en"
    chosen = await portal_browser.get(BASE + "?lang=en")
    assert 'aria-pressed="true"' in chosen.text
    rollout.onboarding_enabled = False
    assert (await portal_browser.get(BASE)).status_code == 404
    assert (await portal_browser.get("/cabinet/workspace-data")).json().get("onboardingAvailable") is not True


async def test_web_and_telegram_share_one_actor_and_one_time_context(
    portal_browser, portal_accounts, db_session, rollout, monkeypatch,
):
    from app.onboarding import handoff
    from app.telegram import onboarding

    own, other, _, _, _ = portal_accounts
    own_id, own_tg, other_id = own.id, own.telegram_id, other.id
    answer = []
    data = {}

    class Store:
        async def set(self, key, value, *, ex, nx):
            assert ex == 300 and nx is True
            if key in data:
                return False
            data[key] = value
            return True

        async def get(self, key):
            return data.get(key)

        async def getdel(self, key):
            return data.pop(key, None)

    @asynccontextmanager
    async def store():
        yield Store()

    async def capture(event, text, markup=None, **_):
        answer.append((text, markup))

    monkeypatch.setattr(handoff, "_redis", store)
    monkeypatch.setattr(onboarding, "show", capture)
    csrf = await portal_tests._authenticate(portal_browser, own)
    mutations = {"csrf": csrf, "action": "select_intent", "intent": "migration", "revision": "0", "lang": "en"}
    cross_origin = await portal_browser.post(BASE, data=mutations, headers={"origin": "https://example.invalid"})
    assert cross_origin.status_code == 403
    assert (await portal_browser.post(BASE, data=mutations, headers={"origin": ORIGIN})).status_code == 303
    link = await portal_browser.post(BASE + "/telegram", data={
        "csrf": csrf, "lang": "en", "return_to": "https://example.invalid/",
    }, headers={"origin": ORIGIN})
    target = urlsplit(link.headers["location"])
    assert target.hostname == "t.me" and own.id not in link.headers["location"]
    param = parse_qs(target.query)["start"][0]
    assert param.startswith("onb_")
    assert await handoff.consume(param.removeprefix("onb_"), own.id, "web") is None

    def event(account, *, message="", callback=None):
        return SimpleNamespace(from_user=SimpleNamespace(id=int(account.telegram_id)), text=message, data=callback)

    dialog = SimpleNamespace(state="menu", data={})
    with locale_scope("en"):
        await handlers.handle_message(event(other, message="/start " + param), db_session, None)
        assert "expired" in answer[-1][0].lower() and len(data) == 1
        await handlers.handle_message(event(own, message="/start " + param), db_session, None)
        assert "Migration" in answer[-1][0]
        await handlers.handle_message(event(own, message="/start " + param), db_session, None)
        assert "expired" in answer[-1][0].lower() and not data
        await handlers.handle_callback(event(own, callback="onb:skip:1"), db_session, dialog)
        assert "Skipped" in answer[-1][0]
        await handlers.handle_callback(event(own, callback="onb:resume:2"), db_session, dialog)
        assert "Migration" in answer[-1][0]
        await handlers.handle_callback(event(own, callback="onb:web"), db_session, dialog)
        web = next(btn.url for row in answer[-1][1].inline_keyboard for btn in row if btn.url)
    web_url = urlsplit(web)
    assert web_url.path == BASE and web_url.netloc == "testserver"
    assert re.fullmatch("onb_[A-Za-z0-9_-]{32}", web_url.fragment)
    assert own.id not in web and "onb_" not in web_url.query
    token = web_url.fragment.removeprefix("onb_")
    portal_browser.cookies.clear()
    switched = await portal_tests._authenticate(portal_browser, other)
    foreign = await portal_browser.post(BASE + "/resume-link", data={
        "csrf": switched, "token": token,
    }, headers={"origin": ORIGIN})
    assert foreign.status_code == 404 and len(data) == 1
    portal_browser.cookies.clear()
    login = await portal_browser.get(BASE + "?lang=en")
    assert "Sign in with the Telegram" in login.text and "/cabinet/github/start" not in login.text
    data_with_login_challenge = portal_tests._telegram_data(own_tg)
    match = re.search(r'<meta name="tg-login-csrf" content="([^"]+)"', login.text)
    data_with_login_challenge["csrf"] = unescape(match.group(1))
    verified = await portal_browser.post("/cabinet/telegram", json=data_with_login_challenge,
                                        headers={"origin": ORIGIN})
    assert verified.status_code == 200
    from app.dashboard.web import _SESSION_COOKIE, _csrf_for_session

    own_csrf = _csrf_for_session(portal_browser.cookies.get(_SESSION_COOKIE), rollout.telegram_bot_token)
    resume = await portal_browser.post(BASE + "/resume-link", data={
        "csrf": own_csrf, "token": token,
    }, headers={"origin": ORIGIN})
    assert resume.json()["path"] == BASE + "?lang=en" and not data
    replay = await portal_browser.post(BASE + "/resume-link", data={
        "csrf": own_csrf, "token": token,
    }, headers={"origin": ORIGIN})
    assert replay.status_code == 404
    expired = await handoff.issue(own_id, "web", "en")
    assert expired and len(data) == 1
    data.clear()  # Redis key is absent after TTL, without changing Partner state.
    denied = await portal_browser.post(BASE + "/resume-link", data={
        "csrf": own_csrf, "token": expired,
    }, headers={"origin": ORIGIN})
    assert denied.status_code == 404
    rendered = await portal_browser.get(resume.json()["path"])
    assert 'value="3"' in rendered.text and 'aria-pressed="true"' in rendered.text
    assert token not in rendered.text and other_id not in rendered.text
    assert await db_session.scalar(select(func.count()).select_from(Partner)) == 2
    assert await db_session.scalar(select(func.count()).select_from(ApiKey)) == 2
