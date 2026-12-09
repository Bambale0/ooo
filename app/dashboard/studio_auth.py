"""Telegram Studio only: authenticate official signed Mini App launch data."""

import hashlib
import hmac
import json
import re
import secrets
import time
from urllib.parse import parse_qsl, urlsplit

import redis.asyncio as redis
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import RedisError, WatchError
from sqlalchemy import select

from app.accounts.models import Partner
from app.api.dependencies import DbSession
from app.infrastructure.config import get_settings

router = APIRouter(include_in_schema=False)
BOOTSTRAP_PATH = "/cabinet-ui/telegram/session"
CHALLENGE_COOKIE = "__Host-neironych_studio_login"
MAX_AGE = 300
CLOCK_SKEW = 20
_COOKIE_OPTIONS = {"secure": True, "httponly": True, "samesite": "strict", "path": "/"}


class LaunchData(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, strict=True)
    init_data: str = Field(min_length=10, max_length=8192)
    csrf: str = Field(min_length=35, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def validate_init_data(raw: str, bot_token: str, *, now: int | None = None) -> tuple[str, str] | None:
    """Verify the bot-token HMAC; the optional Ed25519 signature stays in the signed fields."""
    if not bot_token or not 10 <= len(raw) <= 8192:
        return None
    try:
        pairs = parse_qsl(raw, strict_parsing=True, errors="strict", keep_blank_values=True, max_num_fields=32)
        fields = dict(pairs)
        if len(pairs) != len(fields) or any(
            not re.fullmatch(r"[a-zA-Z0-9_]{1,48}", k) or "\n" in v or "\r" in v
            for k, v in pairs
        ):
            return None
        provided = fields.pop("hash", "")
        if not re.fullmatch(r"[0-9a-f]{64}", provided):
            return None
        issued = fields.get("auth_date", "")
        if not re.fullmatch(r"[0-9]{1,12}", issued):
            return None
        current = int(time.time()) if now is None else now
        if not current - MAX_AGE <= int(issued) <= current + CLOCK_SKEW:
            return None
        check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
        expected = hmac.new(secret, check.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, provided):
            return None
        profile = json.loads(fields["user"])
        user_id = profile.get("id") if isinstance(profile, dict) else None
        if type(user_id) is not int or not 0 < user_id < 2**52 or profile.get("is_bot") is True:
            return None
        return str(user_id), expected
    except (ValueError, KeyError, RecursionError):
        return None


async def _store_once(digest: str, token: str, partner_id: str, previous: str | None) -> bool:
    """Consume the verified Telegram proof and issue the existing session atomically."""
    from app.dashboard.web import _SESSION_TTL, _session_key

    client = redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=3)
    proof = "cabinet:studio:proof:" + digest
    try:
        async with client.pipeline(transaction=True) as batch:
            await batch.watch(proof)
            if await batch.exists(proof):
                return False
            batch.multi()
            batch.set(proof, "1", ex=MAX_AGE + CLOCK_SKEW + 2)
            batch.set(_session_key(token), partner_id, ex=_SESSION_TTL)
            if previous and len(previous) <= 128:
                batch.delete(_session_key(previous))
            await batch.execute()
            return True
    except WatchError:
        return False
    finally:
        await client.aclose()


@router.get(BOOTSTRAP_PATH)
async def studio_session(request: Request, db: DbSession) -> JSONResponse:
    from app.dashboard.web import _HEADERS, _partner_from_cookie

    headers = {**_HEADERS, "Vary": "Cookie"}
    partner, session_id = await _partner_from_cookie(request, db)
    if partner is not None and session_id is not None:
        return JSONResponse({"authenticated": True}, headers=headers)
    csrf = secrets.token_urlsafe(32)
    response = JSONResponse({"authenticated": False, "csrf": csrf}, headers=headers)
    response.set_cookie(CHALLENGE_COOKIE, csrf, max_age=MAX_AGE, **_COOKIE_OPTIONS)
    return response


@router.post(BOOTSTRAP_PATH)
async def studio_sign_in(request: Request, db: DbSession) -> JSONResponse:
    from app.dashboard.web import _HEADERS, _SESSION_COOKIE, _SESSION_TTL

    headers = {**_HEADERS, "Vary": "Cookie"}
    settings = get_settings()
    origin = urlsplit(settings.public_api_base_url)
    if origin.scheme != "https" or request.headers.get("origin") != f"{origin.scheme}://{origin.netloc}":
        raise HTTPException(403, "invalid_studio_origin", headers=headers)
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "invalid_studio_payload", headers=headers)
    # Do not let framework validation echo raw initData into an error response.
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 16000:
            raise HTTPException(413, "invalid_studio_payload", headers=headers)
        raw.extend(chunk)
    try:
        payload = LaunchData.model_validate_json(raw)
    except ValueError as exc:
        raise HTTPException(422, "invalid_studio_payload", headers=headers) from exc
    challenge = request.cookies.get(CHALLENGE_COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{35,64}", challenge) or not hmac.compare_digest(challenge, payload.csrf):
        raise HTTPException(403, "invalid_studio_challenge", headers=headers)
    verified = validate_init_data(payload.init_data, settings.telegram_bot_token or "")
    if verified is None:
        raise HTTPException(401, "invalid_studio_launch", headers=headers)
    telegram_id, digest = verified
    partner = await db.scalar(select(Partner).where(Partner.telegram_id == telegram_id, Partner.status == "active"))
    if partner is None:
        raise HTTPException(403, "partner_account_not_active", headers=headers)
    token = secrets.token_urlsafe(32)
    try:
        stored = await _store_once(digest, token, partner.id, request.cookies.get(_SESSION_COOKIE))
    except RedisError as exc:
        raise HTTPException(503, "cabinet_session_unavailable", headers=headers) from exc
    if not stored:
        raise HTTPException(409, "studio_launch_already_redeemed", headers=headers)
    response = JSONResponse({"authenticated": True}, headers=headers)
    response.set_cookie(_SESSION_COOKIE, token, max_age=_SESSION_TTL, **_COOKIE_OPTIONS)
    response.delete_cookie(CHALLENGE_COOKIE, **_COOKIE_OPTIONS)
    return response

