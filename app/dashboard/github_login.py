"""Default-off browser routes for existing, explicitly bound GitHub identities."""

import hmac
import re
import secrets

import httpx
from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.dashboard.github_oauth import GitHubOAuth, GitHubOAuthError
from app.infrastructure.config import get_settings

router = APIRouter()
_COOKIE = "__Host-neironych_github_oauth"
_TTL = 300
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_FLOW_PREFIX = "github:"


class _FlowUnavailable(RuntimeError):
    """The cabinet flow store is unavailable."""


def _transport() -> GitHubOAuth | None:
    settings = get_settings()
    if not settings.github_oauth_enabled:
        return None
    try:
        return GitHubOAuth(
            settings.github_client_id or "",
            settings.github_client_secret.get_secret_value() if settings.github_client_secret else "",
            settings.github_callback_url or "",
            settings.public_api_base_url,
        )
    except ValueError:
        return None


def _failure(code: int, detail: str):
    return JSONResponse({"detail": detail}, status_code=code, headers=_HEADERS)


def _clear(response):
    response.delete_cookie(_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


def _valid_nonce(value: str) -> bool:
    return re.fullmatch(r"[A-Za-z0-9_-]{43}", value) is not None


async def _save(state: str, browser: str, verifier: str) -> None:
    from redis.exceptions import RedisError

    from app.dashboard.yandex import _save_flow

    try:
        await _save_flow(_FLOW_PREFIX + state, browser, {"verifier": verifier})
    except RedisError:
        raise _FlowUnavailable from None


async def _take(state: str, browser: str) -> dict | None:
    from redis.exceptions import RedisError

    from app.dashboard.yandex import _take_flow

    try:
        return await _take_flow(_FLOW_PREFIX + state, browser)
    except RedisError:
        raise _FlowUnavailable from None


def _login_cookie(request: Request) -> str:
    from app.dashboard.web import _LOGIN_COOKIE

    return request.cookies.get(_LOGIN_COOKIE, "")


async def _login(subject: str):
    from redis.exceptions import RedisError
    from sqlalchemy import select

    from app.accounts.models import Partner, PartnerIdentity
    from app.dashboard.web import _store_session
    from app.dashboard.yandex import session_response
    from app.infrastructure.database import SessionLocal

    async with SessionLocal() as db:
        partner_id = await db.scalar(
            select(Partner.id)
            .join(PartnerIdentity, PartnerIdentity.partner_id == Partner.id)
            .where(
                PartnerIdentity.provider == "github",
                PartnerIdentity.subject == subject,
                Partner.status == "active",
            )
        )
    if partner_id is None:
        return _failure(403, "github_identity_not_linked")
    token = secrets.token_urlsafe(32)
    try:
        await _store_session(token, partner_id)
    except RedisError:
        raise _FlowUnavailable from None
    return session_response(token)


@router.post("/cabinet/github/start", include_in_schema=False)
async def github_start(request: Request, csrf: str = Form("")):
    transport = _transport()
    if transport is None:
        return _failure(404, "github_login_unavailable")
    if request.headers.get("origin") != transport.public_base_url.rstrip("/"):
        return _failure(403, "invalid_login_origin")
    challenge = _login_cookie(request)
    if not _valid_nonce(csrf) or not _valid_nonce(challenge) or not hmac.compare_digest(csrf, challenge):
        return _failure(403, "invalid_login_challenge")
    state, browser, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    try:
        await _save(state, browser, verifier)
    except _FlowUnavailable:
        return _failure(503, "cabinet_session_unavailable")
    response = RedirectResponse(transport.authorization_url(state, verifier), status_code=303, headers=_HEADERS)
    response.set_cookie(_COOKIE, browser, max_age=_TTL, path="/", secure=True, httponly=True, samesite="lax")
    return response


@router.get("/cabinet/github/callback", include_in_schema=False)
async def github_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    transport = _transport()
    if transport is None:
        return _failure(404, "github_login_unavailable")
    browser = request.cookies.get(_COOKIE, "")
    if not _valid_nonce(state) or not _valid_nonce(browser):
        return _failure(403, "invalid_or_expired_oauth_state")
    try:
        flow = await _take(state, browser)
    except _FlowUnavailable:
        return _failure(503, "cabinet_session_unavailable")
    if not isinstance(flow, dict) or not isinstance(flow.get("verifier"), str):
        return _failure(403, "invalid_or_expired_oauth_state")
    if error or not code:
        return _clear(_failure(400, "github_authorization_cancelled"))
    try:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            subject = await transport.subject(client, code, flow["verifier"])
    except (GitHubOAuthError, ValueError):
        return _clear(_failure(502, "github_identity_unavailable"))
    try:
        return _clear(await _login(subject))
    except _FlowUnavailable:
        return _clear(_failure(503, "cabinet_session_unavailable"))
