"""Server-rendered partner cabinet with verified Telegram sign-in and revocable sessions."""

import hashlib
import hmac
import re
import secrets
import time
from datetime import UTC, datetime
from decimal import Decimal
from html import escape
from urllib.parse import urlsplit

import redis.asyncio as redis
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import RedisError
from sqlalchemy import exists, select

from app.accounts.models import ApiKey, Partner
from app.api.dependencies import DbSession
from app.dashboard.portal import router as portal_router
from app.infrastructure.config import get_settings
from app.infrastructure.urls import docs_href

router = APIRouter(tags=["Partner web cabinet"])
_SESSION_COOKIE = "__Host-neironych_session"
_LOGIN_COOKIE = "__Host-neironych_login"
_SESSION_TTL = 12 * 3600
_AUTH_TTL = 300
_HEADERS = {
    "Cache-Control": "private, no-store, max-age=0",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
_STATUS = {
    "active": "Активен",
    "queued": "В очереди",
    "submitting": "Отправляется",
    "processing": "В работе",
    "completed": "Готово",
    "failed": "Ошибка",
    "cancelled": "Отменено",
    "paid": "Оплачен",
    "credited": "Зачислен",
    "creating": "Создаётся",
    "expired": "Истёк",
}


class TelegramLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int = Field(gt=0)
    auth_date: int = Field(gt=0)
    hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    csrf: str = Field(min_length=30, max_length=120)
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None
    photo_url: str | None = None


def _verify_telegram_login(data: TelegramLogin, bot_token: str, *, now: int | None = None) -> bool:
    """Verify the Telegram Login Widget HMAC and its short freshness window."""
    timestamp = int(time.time()) if now is None else now
    if data.auth_date < timestamp - _AUTH_TTL or data.auth_date > timestamp + 30:
        return False
    fields = data.model_dump(exclude={"hash", "csrf"}, exclude_none=True)
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret_key = hashlib.sha256(bot_token.encode("utf-8")).digest()
    expected = hmac.new(secret_key, check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, data.hash.lower())


def _csrf_for_session(session_id: str, bot_token: str) -> str:
    return hmac.new(
        hashlib.sha256(("cabinet-csrf:" + bot_token).encode("utf-8")).digest(),
        session_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _session_key(token: str) -> str:
    return "cabinet:session:" + hashlib.sha256(token.encode("utf-8")).hexdigest()


async def _store_session(token: str, partner_id: str) -> None:
    client = redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=3)
    try:
        await client.set(_session_key(token), partner_id, ex=_SESSION_TTL)
    finally:
        await client.aclose()


async def _read_session(token: str) -> str | None:
    client = redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=3)
    try:
        return await client.get(_session_key(token))
    finally:
        await client.aclose()


async def _destroy_session(token: str) -> None:
    client = redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=3)
    try:
        await client.delete(_session_key(token))
    finally:
        await client.aclose()


def _money(value: Decimal | None) -> str:
    return f"{Decimal(value or 0):,.2f}".replace(",", " ") + " ₽"


def _date(value: object) -> str:
    if not isinstance(value, datetime):
        return "—"
    utc_value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return utc_value.strftime("%d.%m.%Y %H:%M UTC")


def _safe(value: object) -> str:
    return escape(str(value if value is not None else "—"), quote=True)


def _document(
    title: str, body: str, *, login: bool = False, csrf: str = "", telegram_studio: bool = False, language: str = "ru",
) -> HTMLResponse:
    extra = (
        '<script src="/ui/cabinet.js?v=5" defer></script>'
        + ('<meta name="tg-studio-login" content="true">' if telegram_studio else '')
        + f'<meta name="tg-login-csrf" content="{escape(csrf, quote=True)}">'
        if login
        else ""
    )
    english = language == "en"
    root_lang = "en" if english else "ru"
    nav = (
        '<nav aria-label="Main navigation"><a href="/?lang=en">Home</a><a href="/prices?lang=en">Pricing</a>'
        f'<a href="{_safe(docs_href("?lang=en"))}">Docs</a>'
        '<a aria-current="page" href="/cabinet?lang=en">Dashboard</a></nav>'
        if english else '<nav aria-label="Основная навигация">'
        '<a href="/">Главная</a><a href="/prices">Тарифы</a>'
        f'<a href="{_safe(docs_href())}">Документация</a>'
        '<a aria-current="page" href="/cabinet">Личный кабинет</a></nav>'
    )
    skip = "Skip to content" if english else "К содержимому"
    footer = "Partner dashboard" if english else "Партнёрский кабинет"
    html = (
        f'<!doctype html><html lang="{root_lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="dark">'
        f'<title>{_safe(title)} — Нейроныч</title>'
        '<link rel="icon" href="/ui/logo-mark.svg" type="image/svg+xml">'
        '<link rel="stylesheet" href="/ui/cabinet.css?v=4">'
        '<link rel="stylesheet" href="/ui/cult.css?v=1">'
        f'{extra}</head><body class="cult-auth"><a class="skip" href="#main">{skip}</a>'
        '<header class="topbar"><a class="brand" href="/">'
        '<img src="/ui/logo-mark.svg" alt="" width="36" height="36"> Нейроныч'
        '<span>API PLATFORM</span></a>'
        f'{nav}</header><main id="main" class="workspace">{body}</main>'
        f'<footer class="footer">Нейроныч · {footer}</footer></body></html>'
    )
    # Native same-origin POST forms need a non-null Origin in real browsers.
    # same-origin still suppresses the referrer on every external navigation.
    return HTMLResponse(html, headers={**_HEADERS, "Referrer-Policy": "same-origin"})


def _login_page(
    csrf: str, *, model: str = "", telegram_studio: bool = False, language: str = "ru",
    onboarding_login: bool = False,
) -> HTMLResponse:
    from app.dashboard.github_login import available as github_available
    from app.dashboard.yandex import configuration_errors, configured

    bot = get_settings().telegram_bot_username or ""
    telegram_ready = bool(re.fullmatch(r"[A-Za-z0-9_]{5,32}", bot))
    allow_oauth = not telegram_studio and not onboarding_login
    yandex_ready = allow_oauth and configured() and not configuration_errors()
    github_ready = allow_oauth and github_available()
    if language == "en" and not telegram_studio:
        from app.dashboard.account_locale import english_login

        return _document(
            "Sign in", english_login(csrf, model, bot if telegram_ready else "", yandex_ready, github_ready),
            login=True, csrf=csrf, language="en",
        )
    if not telegram_ready and not yandex_ready and not github_ready:
        body = (
            '<section class="login-card"><p class="eyebrow">Личный кабинет</p>'
            '<h1>Вход временно недоступен</h1>'
            '<p>Telegram-бот ещё не настроен для авторизации на сайте.</p></section>'
        )
        return _document("Вход", body)
    heading = "Вход в API Studio" if telegram_studio else "Личный кабинет"
    body = (
        '<section class="login-card"><p class="eyebrow">Партнёрам</p>'
        f'<h1>{heading}</h1>'
    )
    if telegram_ready:
        body += (
            '<p>Войдите через Telegram, привязанный к вашему партнёрскому аккаунту. '
            'Пароль и API-ключ не потребуются.</p>'
            '<div class="telegram-widget">'
            '<script async src="https://telegram.org/js/telegram-widget.js?22"'
            f' data-telegram-login="{escape(bot, quote=True)}"'
            ' data-size="large" data-radius="8" data-userpic="false"'
            ' data-onauth="NeironychTelegramAuth(user)"></script></div>'
            '<p id="login-error" class="error" role="alert" hidden></p>'
            f'<p class="hint">Нет доступа? Откройте <a href="https://t.me/{escape(bot, quote=True)}"'
            ' target="_blank" rel="noopener noreferrer">бота Нейроныч</a> '
            'и проверьте статус партнёрского аккаунта.</p>'
        )
    else:
        body += '<p>Войдите или создайте партнёрский аккаунт.</p>'
    if yandex_ready:
        body += (
            '<form class="login-options" method="post" action="/cabinet/yandex/start">'
            f'<input type="hidden" name="csrf" value="{escape(csrf, quote=True)}">'
            f'<input type="hidden" name="model" value="{escape(model, quote=True)}">'
            '<button type="submit" name="mode" value="login" class="outline">Войти с Яндекс ID</button>'
            '<button type="submit" name="mode" value="register" class="outline">'
            'Зарегистрироваться с Яндекс ID</button></form>'
            '<p class="hint">Войдите или создайте аккаунт через Яндекс ID. Telegram не требуется.</p>'
        )
    if github_ready:
        body += (
            '<form class="login-options" method="post" action="/cabinet/github/start">'
            f'<input type="hidden" name="csrf" value="{escape(csrf, quote=True)}">'
            f'<input type="hidden" name="model" value="{escape(model, quote=True)}">'
            '<button type="submit" class="outline">Продолжить с GitHub</button></form>'
        )
    if not telegram_studio:
        body += '<a href="/cabinet?lang=en" lang="en">English</a>'
    body += '</section>'
    return _document("Вход", body, login=True, csrf=csrf, telegram_studio=telegram_studio)


def telegram_studio_login() -> HTMLResponse:
    """Use the existing Telegram login proof and session, in this WebView."""
    csrf = secrets.token_urlsafe(32)
    response = _login_page(csrf, telegram_studio=True)
    response.set_cookie(
        _LOGIN_COOKIE, csrf, max_age=_AUTH_TTL, secure=True, httponly=True, samesite="strict", path="/",
    )
    response.headers["Vary"] = "Cookie"
    return response


async def _partner_from_cookie(request: Request, db: DbSession) -> tuple[Partner | None, str | None]:
    session_id = request.cookies.get(_SESSION_COOKIE)
    if not session_id or len(session_id) > 128:
        return None, None
    try:
        partner_id = await _read_session(session_id)
    except RedisError as exc:
        raise HTTPException(503, "cabinet_session_unavailable") from exc
    if not partner_id:
        return None, None
    partner = await db.get(Partner, partner_id)
    if partner is None or partner.status != "active":
        return None, None
    return partner, session_id


def _table(headers: tuple[str, ...], rows: list[tuple[str, ...]], empty: str) -> str:
    if not rows:
        return f'<div class="empty">{_safe(empty)}</div>'
    head = "".join(f"<th scope=\"col\">{_safe(name)}</th>" for name in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


@router.get("/cabinet", response_class=HTMLResponse, include_in_schema=False)
async def cabinet(request: Request, db: DbSession) -> HTMLResponse:
    partner, session_id = await _partner_from_cookie(request, db)
    if partner is None or session_id is None:
        csrf = secrets.token_urlsafe(32)
        model = (
            request.query_params.get("model", "")[:80] if request.query_params.get("section") == "playground" else ""
        )
        from app.dashboard.account_locale import COOKIE as locale_cookie
        from app.dashboard.account_locale import account_locale

        language = account_locale(request)
        response = _login_page(csrf, model=model, language=language)
        if request.query_params.get("lang") in {"en", "ru"}:
            response.set_cookie(
                locale_cookie, language, max_age=31536000, secure=True, httponly=True, samesite="lax", path="/",
            )
        response.set_cookie(
            _LOGIN_COOKIE, csrf, max_age=_AUTH_TTL, secure=True, httponly=True, samesite="strict", path="/"
        )
        return response

    from app.dashboard.portal import render_portal

    return await render_portal(request, db, partner, session_id)

@router.get("/cabinet/integration-data", include_in_schema=False)
async def integration_data(request: Request, db: DbSession) -> JSONResponse:
    """Read-only projection of the existing session-scoped integration catalogue."""
    from app.api.agent_guides import render_agent_guides
    from app.api.model_integration import agent_instructions, documented_models, model_document
    from app.dashboard.account_locale import account_locale

    headers = {**_HEADERS, "Vary": "Cookie"}
    partner, session_id = await _partner_from_cookie(request, db)
    if partner is None or session_id is None:
        return JSONResponse({"detail": "cabinet_not_authenticated"}, status_code=401, headers=headers)
    from app.broadcasts.web import operator, unread_count
    from app.onboarding.service import can_access_onboarding

    rows = await documented_models(db, partner.id)
    slug = request.query_params.get("model", "")
    selected = next((row for row in rows if row.slug == slug), None)
    if slug and selected is None:
        return JSONResponse({"detail": "model_not_available"}, status_code=404, headers=headers)
    base_url = get_settings().public_api_base_url.rstrip("/")
    model = quick_start = None
    if selected is not None:
        owned_active_key = exists().where(ApiKey.partner_id == partner.id, ApiKey.is_active.is_(True))
        balance = partner.available_balance_rub
        quick_start = {
            "hasActiveKey": bool(await db.scalar(select(owned_active_key))),
            "availableBalance": _money(balance),
            "hasAvailableBalance": balance > 0,
        }
        doc = model_document(selected.slug, selected.name, base_url)
        model = {
            "id": doc.slug, "name": doc.name, "endpoint": doc.endpoint, "category": doc.category,
            "details": list(doc.details), "agentInstructions": agent_instructions(doc),
            "public": selected.status == "production",
            "examples": [{"method": f"POST /v1/{protocol}", "body": body} for protocol, body in doc.examples],
        }
    return JSONResponse({
        "apiBaseUrl": base_url,
        "docsUrl": docs_href(),
        "balanceDisplay": _money(partner.balance_rub),
        "unreadCount": await unread_count(db, partner.id), "canManageBroadcasts": operator(partner),
        "onboardingAvailable": await can_access_onboarding(db, partner.id),
        "models": [{"id": row.slug, "name": row.name, "category": row.modality} for row in rows],
        "model": model,
        "quickStart": quick_start,
        "agentGuidesHtml": render_agent_guides(base_url, account_locale(request), [row.slug for row in rows],
                                               in_cabinet=True) if selected is None else None,
    }, headers=headers)


@router.post("/cabinet/telegram", include_in_schema=False)
async def telegram_login(request: Request, payload: TelegramLogin, db: DbSession) -> JSONResponse:
    settings = get_settings()
    allowed = urlsplit(settings.public_api_base_url.rstrip("/"))
    origin = urlsplit(request.headers.get("origin", ""))
    if (origin.scheme, origin.netloc) != (allowed.scheme, allowed.netloc):
        raise HTTPException(403, "invalid_login_origin")
    csrf_cookie = request.cookies.get(_LOGIN_COOKIE, "")
    if not csrf_cookie or not hmac.compare_digest(csrf_cookie, payload.csrf):
        raise HTTPException(403, "invalid_login_challenge")
    if not settings.telegram_bot_token or not _verify_telegram_login(payload, settings.telegram_bot_token):
        raise HTTPException(401, "invalid_telegram_login")

    partner = (
        await db.execute(select(Partner).where(Partner.telegram_id == str(payload.id), Partner.status == "active"))
    ).scalar_one_or_none()
    if partner is None:
        raise HTTPException(403, "partner_account_not_active")

    token = secrets.token_urlsafe(32)
    try:
        await _store_session(token, partner.id)
        previous = request.cookies.get(_SESSION_COOKIE)
        if previous:
            await _destroy_session(previous)
    except RedisError as exc:
        raise HTTPException(503, "cabinet_session_unavailable") from exc
    response = JSONResponse({"redirect": "/cabinet"}, headers=_HEADERS)
    response.set_cookie(
        _SESSION_COOKIE, token, max_age=_SESSION_TTL, secure=True, httponly=True, samesite="strict", path="/"
    )
    response.delete_cookie(_LOGIN_COOKIE, secure=True, httponly=True, samesite="strict", path="/")
    from app.dashboard.yandex import _PROOF_COOKIE, telegram_proof

    response.set_cookie(
        _PROOF_COOKIE, telegram_proof(token), max_age=_AUTH_TTL,
        secure=True, httponly=True, samesite="strict", path="/",
    )
    return response


@router.post("/cabinet/logout", include_in_schema=False)
async def logout(request: Request, db: DbSession, csrf: str = Form(...)) -> RedirectResponse:
    partner, session_id = await _partner_from_cookie(request, db)
    if partner is None or session_id is None:
        raise HTTPException(401, "cabinet_not_authenticated")
    expected = _csrf_for_session(session_id, get_settings().telegram_bot_token or "")
    if not hmac.compare_digest(expected, csrf):
        raise HTTPException(403, "invalid_csrf")
    try:
        await _destroy_session(session_id)
    except RedisError as exc:
        raise HTTPException(503, "cabinet_session_unavailable") from exc
    response = RedirectResponse("/cabinet", status_code=303, headers=_HEADERS)
    response.delete_cookie(_SESSION_COOKIE, secure=True, httponly=True, samesite="strict", path="/")
    from app.dashboard.github_login import _RECENT_COOKIE
    from app.dashboard.yandex import _PROOF_COOKIE

    response.delete_cookie(_PROOF_COOKIE, secure=True, httponly=True, samesite="strict", path="/")
    response.delete_cookie(_RECENT_COOKIE, secure=True, httponly=True, samesite="strict", path="/")
    return response


# Keep the Telegram session router as the single mounted entrypoint.
from app.dashboard.yandex import router as yandex_router  # noqa: E402

router.include_router(yandex_router)
router.include_router(portal_router)

from app.dashboard.onboarding import router as onboarding_router  # noqa: E402

router.include_router(onboarding_router)

from app.dashboard.github_login import router as github_login_router  # noqa: E402

router.include_router(github_login_router)

from app.dashboard.playground import router as playground_router  # noqa: E402

router.include_router(playground_router)

from app.broadcasts.web import router as broadcast_router  # noqa: E402

router.include_router(broadcast_router)
