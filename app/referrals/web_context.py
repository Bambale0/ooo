"""First-party, short-lived invitation context. No account or ledger writes."""

import hashlib
import re
import secrets
from urllib.parse import quote

import redis.asyncio as redis
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from redis.exceptions import RedisError
from sqlalchemy import select

from app.accounts.models import Partner
from app.api.dependencies import DbSession
from app.infrastructure.config import get_settings
from app.referrals.models import ReferralProfile

router = APIRouter()
COOKIE = "__Host-neironych_ref"
TTL_SECONDS = 86400
_CODE = re.compile(r"[A-Za-z0-9]{8,24}")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def share_link(code: str, *, enabled: bool) -> str:
    settings = get_settings()
    if not enabled:
        return ""
    return f"{settings.public_api_base_url.rstrip('/')}/r/{quote(code, safe='')}"


def _key(token: str) -> str:
    return "referrals:web:" + hashlib.sha256(token.encode()).hexdigest()


def _client():
    settings = get_settings()
    return redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2)


async def _lookup(store, token: str) -> str | None:
    if not _TOKEN.fullmatch(token):
        return None
    code = await store.get(_key(token))
    return code if isinstance(code, str) and _CODE.fullmatch(code) else None


def has_referral_cookie(request: Request) -> bool:
    """Check only cookie shape; never infer that an invitation is still valid."""
    return _TOKEN.fullmatch(request.cookies.get(COOKIE, "")) is not None


async def saved_referral_code(request: Request) -> str | None:
    """Read the opaque browser context; activation must validate the code again."""
    token = request.cookies.get(COOKIE, "")
    if not _TOKEN.fullmatch(token):
        return None
    async with _client() as store:
        return await _lookup(store, token)


@router.get("/r/{code}", include_in_schema=False)
async def invite_landing(code: str, request: Request, db: DbSession):
    from app.referrals.web_switch import web_referrals_enabled

    if not await web_referrals_enabled(db):
        raise HTTPException(404)
    response = RedirectResponse("/cabinet", status_code=303, headers=_HEADERS)
    if not _CODE.fullmatch(code):
        return response
    active_code = await db.scalar(
        select(ReferralProfile.code)
        .join(Partner, Partner.id == ReferralProfile.partner_id)
        .where(ReferralProfile.code == code, Partner.status == "active")
    )
    if active_code is None:
        return response
    try:
        async with _client() as store:
            if await _lookup(store, request.cookies.get(COOKIE, "")) is not None:
                return response
            token = secrets.token_urlsafe(32)
            if not await store.set(_key(token), active_code, ex=TTL_SECONDS, nx=True):
                return PlainTextResponse("Invitation temporarily unavailable.", status_code=503, headers=_HEADERS)
    except RedisError:
        return PlainTextResponse("Invitation temporarily unavailable.", status_code=503, headers=_HEADERS)
    response.set_cookie(COOKIE, token, max_age=TTL_SECONDS, secure=True, httponly=True, samesite="lax", path="/")
    return response


def registration_referral_notice(request: Request | None, *, enabled: bool) -> str:
    """Shared pre-consent disclosure for web signup providers."""
    referral_notice = ""
    if enabled and request is not None and has_referral_cookie(request):
        referral_notice = (
            '<p>При переходе по партнёрской ссылке браузер сохраняет приглашение на 24 часа '
            'с помощью файла cookie. Если приглашение ещё действует, при создании аккаунта '
            'мы закрепим его за вами. Партнёр может получить вознаграждение за подтверждённое '
            'пополнение API-баланса. Ваша цена от этого не меняется.</p>'
        )
    return referral_notice
