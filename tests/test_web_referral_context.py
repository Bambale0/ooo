from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from redis.exceptions import RedisError

from app.accounts.models import Partner
from app.infrastructure.config import get_settings
from app.infrastructure.database import get_db_session
from app.main import app
from app.referrals.models import ReferralProfile
from app.referrals.web_switch import set_web_referrals


@pytest.fixture
async def web_referral(db_session, monkeypatch):
    for code, state in (("ACTIVE123", "active"), ("ANOTHER12", "active"), ("BLOCKED12", "blocked")):
        owner = Partner(company_name=code, project_name="Example", status=state)
        db_session.add(owner)
        await db_session.flush()
        db_session.add(ReferralProfile(partner_id=owner.id, code=code))
    await set_web_referrals(db_session, enabled=True, actor_id=None)
    await db_session.commit()

    async def override_db():
        yield db_session

    app.dependency_overrides[get_db_session] = override_db
    redis_url = get_settings().redis_url
    data = {}
    failed = False

    class Store:
        async def get(self, key):
            return data.get(key)

        async def set(self, key, value, *, ex, nx):
            if failed:
                raise RedisError()
            assert nx and ex == 86400
            data[key] = value
            return True

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

    def fake_redis(url, **kwargs):
        assert url == redis_url
        return Store()

    def fail():
        nonlocal failed
        failed = True

    monkeypatch.setattr("redis.asyncio.from_url", fake_redis)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://testserver") as client:
        yield SimpleNamespace(http=client, data=data, fail=fail)
    app.dependency_overrides.pop(get_db_session, None)


async def test_valid_invite_sets_opaque_first_touch_and_discards_external_return(web_referral):
    client = web_referral.http
    r = await client.get("/r/ACTIVE123?next=https://elsewhere.test/")
    assert r.status_code == 303
    assert r.headers["location"] == "/cabinet"
    cookie = r.headers["set-cookie"]
    assert all(value in cookie for value in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"))
    assert "ACTIVE123" not in cookie
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    r = await client.get("/r/ANOTHER12")
    assert r.status_code == 303
    assert "set-cookie" not in r.headers
    assert list(web_referral.data.values()) == ["ACTIVE123"]


@pytest.mark.parametrize("code", ["unknown123", "BLOCKED12", "short"])
async def test_invalid_or_inactive_invite_does_not_set_cookie(web_referral, code):
    r = await web_referral.http.get(f"/r/{code}")
    assert r.status_code == 303
    assert "set-cookie" not in r.headers
    assert not web_referral.data


async def test_storage_failure_is_not_reported_as_a_saved_invite(web_referral):
    web_referral.fail()
    r = await web_referral.http.get("/r/ACTIVE123")
    assert r.status_code == 503
    assert "set-cookie" not in r.headers


async def test_disabled_gate_keeps_route_closed(web_referral, db_session):
    await set_web_referrals(db_session, enabled=False, actor_id=None)
    await db_session.commit()
    r = await web_referral.http.get("/r/ACTIVE123")
    assert r.status_code == 404
    assert not web_referral.data


async def test_expired_cookie_allows_a_new_invitation(web_referral):
    client = web_referral.http
    assert (await client.get("/r/ACTIVE123")).status_code == 303
    web_referral.data.clear()
    r = await client.get("/r/ANOTHER12")
    assert "set-cookie" in r.headers
    assert list(web_referral.data.values()) == ["ANOTHER12"]


@pytest.mark.integration
async def test_real_redis_preserves_first_touch_until_expiry(client, db_session):
    import os

    import redis.asyncio as redis
    from starlette.requests import Request

    from app.referrals import web_context

    if not os.getenv("TEST_POSTGRES_DATABASE_URL"):
        pytest.skip("CI Redis is not configured")
    store_url = get_settings().redis_url
    await set_web_referrals(db_session, enabled=True, actor_id=None)
    for code in ("LIVEFIRST1", "LIVESECOND2"):
        owner = Partner(company_name=code, project_name="Example")
        db_session.add(owner)
        await db_session.flush()
        db_session.add(ReferralProfile(partner_id=owner.id, code=code))
    await db_session.commit()
    tokens = []
    async with redis.from_url(store_url, decode_responses=True) as store:
        try:
            assert (await client.get("https://testserver/r/LIVEFIRST1")).status_code == 303
            first_token = client.cookies[web_context.COOKIE]
            tokens.append(first_token)
            first_key = web_context._key(first_token)
            assert 0 < await store.ttl(first_key) <= web_context.TTL_SECONDS
            # A second click must not extend the first invitation's TTL.
            assert await store.expire(first_key, 120)
            second = await client.get("https://testserver/r/LIVESECOND2")
            assert "set-cookie" not in second.headers
            assert 0 < await store.ttl(first_key) <= 120
            request = Request({
                "type": "http",
                "headers": [(b"cookie", f"{web_context.COOKIE}={first_token}".encode())],
            })
            assert await web_context.saved_referral_code(request) == "LIVEFIRST1"
            assert await store.expire(first_key, 0)
            assert await web_context.saved_referral_code(request) is None
            assert (await client.get("https://testserver/r/LIVESECOND2")).status_code == 303
            new_token = client.cookies[web_context.COOKIE]
            tokens.append(new_token)
            assert new_token != first_token
            assert await store.get(web_context._key(new_token)) == "LIVESECOND2"
        finally:
            if tokens:
                await store.delete(*(web_context._key(token) for token in tokens))
