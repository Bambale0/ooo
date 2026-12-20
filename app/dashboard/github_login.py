"""Default-off GitHub OAuth sign-in, signup and authenticated linking."""

import hashlib
import hmac
import logging
import re
import secrets
import time

import httpx
from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.accounts.models import Partner, PartnerIdentity
from app.api.dependencies import DbSession
from app.dashboard.github_oauth import GitHubOAuth, GitHubOAuthError
from app.infrastructure.config import get_settings

router = APIRouter()
_COOKIE = "__Host-neironych_github_oauth"
_TTL = 300
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_FLOW_PREFIX = "github:"
_RECENT_COOKIE = "__Host-neironych_recent_oauth"
_log = logging.getLogger(__name__)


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


def available() -> bool:
    return _transport() is not None


def _signature(session: str, issued: str, secret: str) -> str:
    return hmac.new(secret.encode(), f"cabinet-recent:{issued}:{session}".encode(), hashlib.sha256).hexdigest()


def set_recent_oauth(response, session: str) -> None:
    config = get_settings()
    if not config.github_oauth_enabled or not config.github_client_secret:
        return
    secret = config.github_client_secret.get_secret_value()
    if not secret:
        return
    issued = str(int(time.time()))
    response.set_cookie(
        _RECENT_COOKIE, f"{issued}.{_signature(session, issued, secret)}", max_age=_TTL,
        secure=True, httponly=True, samesite="strict", path="/",
    )


def _recent_auth(request: Request, session: str) -> bool:
    from app.dashboard.yandex import _recent_telegram

    config = get_settings()
    if config.telegram_bot_token and _recent_telegram(request, session):
        return True
    if not config.github_client_secret:
        return False
    secret = config.github_client_secret.get_secret_value()
    issued, _, signature = request.cookies.get(_RECENT_COOKIE, "").partition(".")
    return bool(
        secret and re.fullmatch(r"[0-9]{1,12}", issued) and re.fullmatch(r"[0-9a-f]{64}", signature)
        and 0 <= time.time() - int(issued) <= _TTL
        and hmac.compare_digest(_signature(session, issued, secret), signature)
    )


def _failure(code: int, detail: str):
    return JSONResponse({"detail": detail}, status_code=code, headers=_HEADERS)


def _clear(response):
    response.delete_cookie(_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    return response


def _valid_nonce(value: str) -> bool:
    return re.fullmatch(r"[A-Za-z0-9_-]{43}", value) is not None


async def _save(state: str, browser: str, flow: dict) -> None:
    from redis.exceptions import RedisError

    from app.dashboard.yandex import _save_flow

    try:
        await _save_flow(_FLOW_PREFIX + state, browser, flow)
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


async def _login(db, subject: str, *, model: str, language: str = "ru"):
    from app.dashboard.github_signup import begin_signup
    from app.dashboard.web import _store_session
    from app.dashboard.yandex import session_response

    identity = await _identity(db, subject)
    if identity is None:
        return await begin_signup(subject, model=model, language=language)
    partner = await db.get(Partner, identity.partner_id)
    if partner is None or partner.status != "active":
        return _failure(403, "partner_account_not_active")
    token = secrets.token_urlsafe(32)
    await _store_session(token, partner.id)
    return session_response(token, model=model)


async def _identity(db, subject: str):
    return await db.scalar(select(PartnerIdentity).where(
        PartnerIdentity.provider == "github", PartnerIdentity.subject == subject,
    ))


async def _link(db, subject: str, flow: dict):
    from app.dashboard.web import _store_session
    from app.dashboard.yandex import _bound_session, session_response
    from app.infrastructure.security import hash_secret
    from app.providers.key_pool import lock_key_hashes

    await lock_key_hashes(db, [hash_secret(f"partner-registration:github:{subject}")])
    partner = await db.get(Partner, flow["partner_id"], with_for_update=True)
    if partner is None or partner.status != "active":
        return _failure(403, "partner_account_not_active")
    identity = await _identity(db, subject)
    another = await db.scalar(select(PartnerIdentity.subject).where(
        PartnerIdentity.partner_id == partner.id, PartnerIdentity.provider == "github",
    ))
    if (identity is not None and identity.partner_id != partner.id) or (another is not None and another != subject):
        return _failure(409, "identity_already_linked")
    # Consume the exact initiating session to prevent a revoked session from
    # binding a new login and rotate it upon success. Strict cookies are not
    # expected on the cross-site callback itself.
    if await _bound_session(flow["session_key"], destroy=True) != partner.id:
        return _failure(403, "link_session_expired")
    if identity is None:
        try:
            async with db.begin_nested():
                db.add(PartnerIdentity(partner_id=partner.id, provider="github", subject=subject))
                await db.flush()
        except IntegrityError:
            return _failure(409, "identity_already_linked")
    await db.commit()
    _log.info("cabinet_github_identity_linked", extra={"partner_id": partner.id})
    token = secrets.token_urlsafe(32)
    await _store_session(token, partner.id)
    return session_response(token)


@router.post("/cabinet/github/start", include_in_schema=False)
async def github_start(
    request: Request, db: DbSession, csrf: str = Form(""), mode: str = Form("login"), model: str = Form(""),
):
    from app.dashboard.playground_ui import playground_return
    from app.dashboard.portal import _check_write
    from app.dashboard.web import _partner_from_cookie, _session_key

    transport = _transport()
    if transport is None:
        return _failure(404, "github_login_unavailable")
    from app.dashboard.account_locale import account_locale

    flow: dict[str, str] = {"mode": mode, "language": account_locale(request)}
    if mode == "link":
        partner, session = await _partner_from_cookie(request, db)
        if partner is None or session is None:
            return _failure(401, "cabinet_not_authenticated")
        _check_write(request, session, csrf)
        if not _recent_auth(request, session):
            return _failure(403, "sign_in_again_before_linking")
        flow.update(partner_id=partner.id, session_key=_session_key(session))
    elif mode == "login":
        if request.headers.get("origin") != transport.public_base_url.rstrip("/"):
            return _failure(403, "invalid_login_origin")
        challenge = _login_cookie(request)
        if not _valid_nonce(csrf) or not _valid_nonce(challenge) or not hmac.compare_digest(csrf, challenge):
            return _failure(403, "invalid_login_challenge")
        partner, _ = await _partner_from_cookie(request, db)
        if partner is not None:
            return RedirectResponse("/cabinet", status_code=303, headers=_HEADERS)
        if model and len(model) <= 80 and playground_return(model) != "/cabinet?section=settings":
            flow["model"] = model
    else:
        return _failure(400, "invalid_login_mode")
    state, browser, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    try:
        await _save(state, browser, {**flow, "verifier": verifier})
    except _FlowUnavailable:
        return _failure(503, "cabinet_session_unavailable")
    response = RedirectResponse(
        transport.authorization_url(state, verifier, choose_account=mode == "link"),
        status_code=303, headers=_HEADERS,
    )
    response.set_cookie(_COOKIE, browser, max_age=_TTL, path="/", secure=True, httponly=True, samesite="lax")
    return response


@router.get("/cabinet/github/callback", include_in_schema=False)
async def github_callback(request: Request, db: DbSession, state: str = "", code: str = "", error: str = ""):
    transport = _transport()
    if transport is None:
        return _failure(404, "github_login_unavailable")
    browser = request.cookies.get(_COOKIE, "")
    if (not _valid_nonce(state) or not _valid_nonce(browser)
            or any(len(request.query_params.getlist(key)) > 1 for key in ("state", "code", "error"))):
        return _failure(403, "invalid_or_expired_oauth_state")
    try:
        flow = await _take(state, browser)
    except _FlowUnavailable:
        return _failure(503, "cabinet_session_unavailable")
    if not isinstance(flow, dict) or not isinstance(flow.get("verifier"), str):
        return _failure(403, "invalid_or_expired_oauth_state")
    if error or not code or len(code) > 2048:
        return _clear(_failure(400, "github_authorization_cancelled"))
    try:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            subject = await transport.subject(client, code, flow["verifier"])
    except (GitHubOAuthError, ValueError):
        return _clear(_failure(502, "github_identity_unavailable"))
    try:
        if flow.get("mode") == "link":
            return _clear(await _link(db, subject, flow))
        if flow.get("mode") != "login":
            return _clear(_failure(403, "invalid_or_expired_oauth_state"))
        return _clear(await _login(db, subject, model=flow.get("model", ""), language=flow.get("language", "ru")))
    except (_FlowUnavailable, RedisError):
        return _clear(_failure(503, "cabinet_session_unavailable"))


from app.dashboard.github_signup import router as signup_router  # noqa: E402

router.include_router(signup_router)
