"""Security and cold-start scope for the dedicated Telegram Studio session exchange."""

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from app.dashboard import studio_auth, web
from app.infrastructure.config import get_settings
from tests.test_portal import portal_accounts as portal_accounts  # noqa: F401
from tests.test_portal import portal_browser as portal_browser  # noqa: F401

_ORIGIN = "https://testserver"


def signed(user_id, timestamp, token, *, query="current-native-launch"):
    fields = {
        "auth_date": str(timestamp),
        "query_id": query,
        "user": json.dumps({"id": user_id, "first_name": "Studio User"}, separators=(",", ":")),
        "signature": "opaque-optional-ed25519-field",
    }
    message = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    return urlencode({**fields, "hash": hmac.new(secret, message.encode(), hashlib.sha256).hexdigest()})


def test_native_signer_preserves_encoded_telegram_fields_and_rejects_rewrites():
    token, now = "isolated-studio-test-token", 1784117000
    data = signed(12345, now, token, query="unicode&complex+ Ω")
    verified = studio_auth.validate_init_data(data, token, now=now)
    assert verified and verified[0] == "12345"
    for invalid in (
        data.replace("12345", "99999"), data + "&user=duplicate", data + "&fake=value",
        signed(True, now, token), signed(-12, now, token), signed(2**52, now, token),
        signed(12345, now - studio_auth.MAX_AGE - 1, token),
        signed(12345, now + studio_auth.CLOCK_SKEW + 1, token),
        signed(12345, now, token, query="injected\nline"),
        "bad=%FF&malformed", data.replace("signature=", "unexpected="),
    ):
        assert studio_auth.validate_init_data(invalid, token, now=now) is None
    assert studio_auth.validate_init_data(data, token + "-wrong", now=now) is None


async def test_fresh_mini_app_gets_same_scoped_session_and_proof_cannot_replay(
    portal_browser, portal_accounts, monkeypatch,
):
    own, _, _, _, raw_secret = portal_accounts
    monkeypatch.setattr(get_settings(), "public_api_base_url", _ORIGIN)
    consumed = set()

    async def once(digest, token, partner_id, previous):
        assert partner_id == own.id
        if digest in consumed:
            return False
        consumed.add(digest)
        await web._store_session(token, partner_id)
        return True

    monkeypatch.setattr(studio_auth, "_store_once", once)
    browser = portal_browser
    endpoint = studio_auth.BOOTSTRAP_PATH
    assert (await browser.get("/cabinet/workspace-data?section=overview")).status_code == 401
    challenge = await browser.get(endpoint)
    assert challenge.json()["authenticated"] is False
    assert "httponly" in challenge.headers["set-cookie"].lower()
    assert "no-store" in challenge.headers["cache-control"].lower()
    proof = signed(int(own.telegram_id), int(time.time()), get_settings().telegram_bot_token)
    body = {"init_data": proof, "csrf": challenge.json()["csrf"]}
    for origin in ("null", "https://outside.example", ""):
        denied = await browser.post(endpoint, json=body, headers={"Origin": origin})
        assert denied.status_code == 403
    wrong_csrf = await browser.post(endpoint, json={**body, "csrf": "x"*43}, headers={"Origin": _ORIGIN})
    assert wrong_csrf.status_code == 403
    bad_proof = await browser.post(
        endpoint, json={**body, "init_data": proof.replace(own.telegram_id, "55555555")}, headers={"Origin": _ORIGIN},
    )
    assert bad_proof.status_code == 401 and proof not in bad_proof.text
    for data, status in (
        (signed(99999999, int(time.time()), get_settings().telegram_bot_token), 403),
        (signed(int(own.telegram_id), int(time.time()) - 301, get_settings().telegram_bot_token), 401),
    ):
        denied = await browser.post(endpoint, json={**body, "init_data": data}, headers={"Origin": _ORIGIN})
        assert denied.status_code == status
    bad_payload = await browser.post(
        endpoint, json={**body, "init_data": "sensitive-launch-marker" * 400}, headers={"Origin": _ORIGIN},
    )
    assert bad_payload.status_code == 422 and "sensitive-launch-marker" not in bad_payload.text
    assert not browser.cookies.get(web._SESSION_COOKIE) and not consumed
    accepted = await browser.post(endpoint, json=body, headers={"Origin": _ORIGIN})
    assert accepted.status_code == 200 and accepted.json() == {"authenticated": True}
    assert browser.cookies.get(web._SESSION_COOKIE)
    assert (await browser.get(endpoint)).json() == {"authenticated": True}
    workspace = await browser.get("/cabinet/workspace-data?section=overview")
    assert workspace.status_code == 200
    assert "Foreign Tenant Secret" not in workspace.text and raw_secret not in workspace.text
    browser.cookies.clear()
    fresh = await browser.get(endpoint)
    denied = await browser.post(
        endpoint, json={**body, "csrf": fresh.json()["csrf"]}, headers={"Origin": _ORIGIN},
    )
    assert denied.status_code == 409
    assert (await browser.get("/cabinet/workspace-data?section=overview")).status_code == 401


async def test_atomic_storage_rejects_a_concurrent_redemption(monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    from redis.exceptions import WatchError

    transaction = MagicMock()
    transaction.watch = AsyncMock()
    transaction.exists = AsyncMock(return_value=0)
    transaction.execute = AsyncMock(side_effect=WatchError("proof modified before commit"))
    pipeline = MagicMock()
    pipeline.__aenter__ = AsyncMock(return_value=transaction)
    pipeline.__aexit__ = AsyncMock(return_value=False)
    client = MagicMock()
    client.aclose = AsyncMock()
    client.pipeline.return_value = pipeline
    monkeypatch.setattr(studio_auth.redis, "from_url", MagicMock(return_value=client))
    assert not await studio_auth._store_once("0"*64, "new-session", "synthetic-partner", "old-session")
    transaction.watch.assert_awaited_once()
    transaction.multi.assert_called_once()
    assert transaction.set.call_count == 2
    transaction.delete.assert_called_once_with(web._session_key("old-session"))
    client.aclose.assert_awaited_once()



async def test_two_parallel_native_requests_issue_only_one_session_in_ci_redis():
    """Exercise WATCH/EXEC on the test-only GitHub Actions Redis service."""
    import asyncio
    import os
    import secrets
    from urllib.parse import urlsplit

    import pytest
    import redis.asyncio as redis

    url = get_settings().redis_url
    if not os.getenv("CI") or not os.getenv("TEST_POSTGRES_DATABASE_URL") or urlsplit(url).hostname != "localhost":
        pytest.skip("requires the isolated local Redis service in CI")
    digest = secrets.token_hex(32)
    tokens = [secrets.token_urlsafe(32), secrets.token_urlsafe(32)]
    cleanup = redis.from_url(url, decode_responses=True, socket_timeout=3)
    try:
        exchanges = (studio_auth._store_once(digest, token, "test-partner", None) for token in tokens)
        result = await asyncio.gather(*exchanges)
        assert sorted(result) == [False, True]
        stored = [await cleanup.get(web._session_key(token)) for token in tokens]
        assert stored.count("test-partner") == 1 and stored.count(None) == 1
    finally:
        await cleanup.delete("cabinet:studio:proof:" + digest, *(web._session_key(token) for token in tokens))
        await cleanup.aclose()

