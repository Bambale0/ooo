"""Independent web registration after a verified GitHub authorization code exchange."""

import hashlib
import hmac
import json
import logging
import re
import secrets
from html import escape

import redis.asyncio as redis
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from redis.exceptions import RedisError
from sqlalchemy import select

from app.accounts.models import ConsentAcceptance, Partner, PartnerApplication, PartnerIdentity
from app.accounts.router import auto_activate_application
from app.api.dependencies import DbSession
from app.infrastructure.config import get_settings
from app.infrastructure.security import hash_secret
from app.providers.key_pool import lock_key_hashes

router = APIRouter()
_COOKIE = "__Host-neironych_github_signup"
_TTL = 600
_log = logging.getLogger(__name__)


def _key(token: str) -> str:
    return "cabinet:github-signup:" + hashlib.sha256(token.encode()).hexdigest()


async def _save(token: str, data: dict) -> None:
    client = redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=3)
    try:
        await client.set(_key(token), json.dumps(data), ex=_TTL)
    finally:
        await client.aclose()


async def _read(token: str, *, consume: bool = False) -> dict | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    client = redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=3)
    try:
        value = await client.getdel(_key(token)) if consume else await client.get(_key(token))
        return json.loads(value) if value else None
    finally:
        await client.aclose()


async def begin_signup(subject: str, *, model: str = "", language: str = "ru") -> HTMLResponse:
    from app.dashboard.github_login import _COOKIE as oauth_cookie
    from app.dashboard.web import _HEADERS, _LOGIN_COOKIE

    token = secrets.token_urlsafe(32)
    await _save(token, {
        "subject": subject, "csrf": secrets.token_urlsafe(32),
        "legal_version": get_settings().legal_document_version,
        "language": language,
        **({"model": model} if model else {}),
    })
    # A same-origin document allows the following navigation to send Strict cookies.
    english = language == "en"
    label = "Registration" if english else "Регистрация"
    next_label = "Continue registration" if english else "Продолжить регистрацию"
    html_lang = "en" if english else "ru"
    response = HTMLResponse(
        f'<!doctype html><html lang="{html_lang}"><head><meta charset="utf-8">'
        '<meta http-equiv="refresh" content="0;url=/cabinet/github/register">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<link rel="stylesheet" href="/ui/cabinet.css?v=4">'
        '<link rel="stylesheet" href="/ui/cult.css?v=1">'
        f'<title>{label}</title></head><body class="cult-auth">'
        f'<main class="workspace"><section class="login-card"><h1>{label}</h1>'
        f'<a class="primary" href="/cabinet/github/register">{next_label}</a></section></main></body></html>',
        headers=_HEADERS,
    )
    response.set_cookie(_COOKIE, token, max_age=_TTL, secure=True, httponly=True, samesite="strict", path="/")
    response.delete_cookie(oauth_cookie, secure=True, httponly=True, samesite="lax", path="/")
    response.delete_cookie(_LOGIN_COOKIE, secure=True, httponly=True, samesite="strict", path="/")
    return response


def _form(
    data: dict, request: Request | None = None, *, referrals_enabled: bool = False,
    message: str = "", status: int = 200,
) -> HTMLResponse:
    from app.dashboard.github_login import _failure
    from app.dashboard.web import _document
    from app.referrals.web_context import registration_referral_notice

    settings = get_settings()
    if not settings.terms_url or not settings.privacy_policy_url:
        return _failure(503, "github_registration_unavailable")
    referral_notice = registration_referral_notice(request, enabled=referrals_enabled)
    from app.dashboard.account_locale import account_locale, english_signup

    if account_locale(request, data.get("language", "")) == "en":
        response = _document(
            "Create an account",
            english_signup("github", data, settings, bool(referral_notice), message),
            language="en",
        )
        response.status_code = status
        return response
    csrf, version = escape(data["csrf"], quote=True), escape(data["legal_version"])
    response = _document("Регистрация через GitHub", (
        '<section class="login-card"><h1>Регистрация через GitHub</h1>'
        '<p>GitHub подтверждён. Telegram для регистрации и входа не требуется.</p>'
        '<p>Если у вас уже есть аккаунт с балансом, войдите в него и подключите GitHub '
        'в настройках. Эта регистрация создаёт отдельный аккаунт.</p>'
        f'{referral_notice}<p role="status">{escape(message)}</p>'
        '<form class="signup-form" method="post" action="/cabinet/github/register">'
        f'<input type="hidden" name="csrf" value="{csrf}">'
        '<label>Компания или имя<input name="company_name" required minlength="2" maxlength="255"></label>'
        '<label>Название проекта<input name="project_name" required minlength="2" maxlength="255"></label>'
        f'<p>Версия документов: {version}</p>'
        '<label class="consent"><input type="checkbox" name="accepted_terms" value="yes" required> <span>'
        f'Принимаю <a href="{escape(settings.terms_url, quote=True)}" target="_blank" rel="noopener noreferrer">'
        'условия использования</a></span></label>'
        '<label class="consent"><input type="checkbox" name="accepted_privacy" value="yes" required> <span>'
        f'Принимаю <a href="{escape(settings.privacy_policy_url, quote=True)}" target="_blank" '
        'rel="noopener noreferrer">политику конфиденциальности</a></span></label>'
        '<button class="primary" type="submit">Создать аккаунт</button></form>'
        '<a href="/cabinet">Вернуться ко входу</a></section>'
    ))
    response.status_code = status
    return response


@router.get("/cabinet/github/register", include_in_schema=False)
async def registration_page(request: Request, db: DbSession):
    from app.dashboard.github_login import _failure, available

    if not available():
        return _failure(503, "github_registration_unavailable")
    try:
        data = await _read(request.cookies.get(_COOKIE, ""))
    except RedisError:
        return _failure(503, "cabinet_session_unavailable")
    if not data:
        return _failure(403, "invalid_or_expired_oauth_state")
    from app.referrals.web_switch import web_referrals_enabled

    return _form(data, request, referrals_enabled=await web_referrals_enabled(db))


@router.post("/cabinet/github/register", include_in_schema=False)
async def register(
    request: Request, db: DbSession, csrf: str = Form(""), company_name: str = Form(""),
    project_name: str = Form(""), accepted_terms: str = Form(""), accepted_privacy: str = Form(""),
):
    from app.acquisition.context import COOKIE as ACQUISITION_COOKIE
    from app.acquisition.context import load_context
    from app.dashboard.github_login import _failure, available
    from app.dashboard.web import _partner_from_cookie, _store_session
    from app.dashboard.yandex import session_response
    from app.referrals.service import claim_web_attribution
    from app.referrals.web_context import COOKIE as REFERRAL_COOKIE
    from app.referrals.web_context import saved_referral_code
    from app.referrals.web_switch import web_referrals_enabled

    settings = get_settings()
    if not available():
        return _failure(503, "github_registration_unavailable")
    if request.headers.get("origin", "") != settings.public_api_base_url.rstrip("/"):
        return _failure(403, "invalid_login_origin")
    token = request.cookies.get(_COOKIE, "")
    try:
        signed_in, _ = await _partner_from_cookie(request, db)
        if signed_in is not None:
            return _failure(409, "cabinet_already_signed_in")
        data = await _read(token)
        if not data or not csrf or not hmac.compare_digest(data["csrf"], csrf):
            return _failure(403, "invalid_login_challenge")
        if data["legal_version"] != settings.legal_document_version:
            return _failure(403, "invalid_or_expired_oauth_state")
        if not settings.terms_url or not settings.privacy_policy_url:
            return _failure(503, "github_registration_unavailable")
        referral_activation = await web_referrals_enabled(db)
        company_name, project_name = company_name.strip(), project_name.strip()
        if (not (2 <= len(company_name) <= 255 and 2 <= len(project_name) <= 255)
                or any(ord(ch) < 32 for ch in company_name + project_name)):
            return _form(
                data, request, referrals_enabled=referral_activation,
                message="Укажите имя или компанию и проект (от 2 до 255 символов).", status=422,
            )
        if accepted_terms != "yes" or accepted_privacy != "yes":
            return _form(
                data, request, referrals_enabled=referral_activation,
                message="Для регистрации примите оба документа.", status=422,
            )
        subject = data["subject"]
        # The same lock is used by activation and pool assignment. Concurrent
        # browser flows for one subject cannot create accounts or claim keys twice.
        await lock_key_hashes(db, [hash_secret(f"partner-registration:github:{subject}")])
        identity = await db.scalar(select(PartnerIdentity).where(
            PartnerIdentity.provider == "github", PartnerIdentity.subject == subject,
        ))
        partner = await db.get(Partner, identity.partner_id) if identity else None
        if identity is None:
            application = await db.scalar(
                select(PartnerApplication).where(PartnerApplication.github_subject == subject)
            )
            if application is None:
                application = PartnerApplication(
                    telegram_id=None, github_subject=subject, company_name=company_name, project_name=project_name,
                    terms_version=data["legal_version"], privacy_policy_version=data["legal_version"],
                )
                db.add(application)
                await db.flush()
                for kind in ("terms", "privacy_policy"):
                    db.add(ConsentAcceptance(
                        telegram_id=None, partner_application_id=application.id, document_type=kind,
                        document_version=data["legal_version"],
                    ))
            if application.status != "pending":
                return _failure(403, "partner_account_not_active")
            application.company_name, application.project_name = company_name, project_name
            if application.terms_version != data["legal_version"]:
                application.terms_version = application.privacy_policy_version = data["legal_version"]
                for kind in ("terms", "privacy_policy"):
                    db.add(ConsentAcceptance(
                        telegram_id=None, partner_application_id=application.id, document_type=kind,
                        document_version=data["legal_version"],
                    ))
            try:
                attribution = await load_context(request.cookies.get(ACQUISITION_COOKIE, ""))
                async with db.begin_nested():
                    partner = await auto_activate_application(
                        application.id, db, **({"acquisition": attribution} if attribution else {}),
                    )
                    if referral_activation:
                        await claim_web_attribution(db, partner, code=await saved_referral_code(request))
                    await db.flush()
            except HTTPException as exc:
                if exc.status_code not in {409, 503}:
                    raise
                await db.commit()
                return _form(
                    data, request, referrals_enabled=referral_activation,
                    message="Регистрация временно недоступна. Повторите попытку позже.", status=503,
                )
        if partner is None or partner.status != "active":
            return _failure(403, "partner_account_not_active")
        if await _read(token, consume=True) != data:
            await db.rollback()
            return _failure(403, "invalid_or_expired_oauth_state")
        await db.commit()
        if identity is None:
            _log.info("cabinet_github_registration_completed", extra={"partner_id": partner.id})
        session = secrets.token_urlsafe(32)
        await _store_session(session, partner.id)
        response = session_response(session, model=data.get("model", ""), registered=identity is None)
        from app.dashboard.account_locale import COOKIE as locale_cookie
        from app.dashboard.account_locale import account_locale

        if account_locale(request, data.get("language", "")) == "en":
            response.set_cookie(
                locale_cookie, "en", max_age=31536000, secure=True, httponly=True, samesite="lax", path="/",
            )
        if referral_activation and identity is None:
            response.delete_cookie(REFERRAL_COOKIE, secure=True, httponly=True, samesite="lax", path="/")
        response.delete_cookie(_COOKIE, secure=True, httponly=True, samesite="strict", path="/")
        return response
    except RedisError:
        await db.rollback()
        return _failure(503, "cabinet_session_unavailable")
