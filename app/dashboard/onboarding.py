"""Opt-in onboarding within the existing cabinet session. No new identity paths."""
import re
import secrets
from html import escape

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import ValidationError

from app.api.dependencies import DbSession
from app.api.public_ui import telegram_bot_url
from app.dashboard.account_locale import account_locale
from app.dashboard.portal import _check_write, _signed_in
from app.infrastructure.config import get_settings
from app.onboarding import handoff
from app.onboarding.navigation import PATH, cabinet_path, intent_label, label, steps
from app.onboarding.service import (
    OnboardingCommand,
    OnboardingIntent,
    OnboardingVersionConflict,
    can_access_onboarding,
    read_onboarding,
    transition_onboarding,
)

router = APIRouter(include_in_schema=False)
_HEADERS = {"Cache-Control": "private, no-store", "Referrer-Policy": "same-origin", "Vary": "Cookie"}


def _gate() -> None:
    cfg = get_settings()
    if not cfg.onboarding_enabled or cfg.onboarding_cohort_from is None:
        raise HTTPException(404, "onboarding_unavailable", headers=_HEADERS)


def _redirect(language: str, notice: str = "") -> RedirectResponse:
    return RedirectResponse(cabinet_path(language) + notice, status_code=303, headers=_HEADERS)


def _hidden(name: str, value: str) -> str:
    return f'<input type="hidden" name="{name}" value="{escape(value, quote=True)}">'


def _render(snapshot, language: str, csrf: str, *, linked: bool, notice: str) -> str:
    def word(key: str) -> str:
        return escape(label(key, language))

    def form(extra: str, buttons: str, *, target: str = PATH) -> str:
        return (
            f'<form class="signup-form" method="post" action="{target}">'
            + _hidden("csrf", csrf) + _hidden("lang", language) + extra + buttons + "</form>"
        )

    def button(action: str, text: str, *, active: bool = False) -> str:
        pressed = ' aria-pressed="true"' if active else ""
        return f'<button type="submit" class="outline" name="action" value="{action}"{pressed}>{text}</button>'

    revision = _hidden("revision", str(snapshot.revision))
    choices = ""
    if snapshot.status == "skipped":
        choices = f'<p>{word("skipped")}</p>' + form(revision, button("resume", word("resume")))
    else:
        for intent in OnboardingIntent:
            choices += form(
                revision + _hidden("intent", intent.value),
                button("select_intent", escape(intent_label(intent, language)), active=snapshot.intent == intent),
            )
        choices += form(revision, button("skip", word("skip")))
    milestones = snapshot.milestones.model_dump()
    links = "".join(
        f'<li><a href="{escape(url, quote=True)}">{word(name)}</a>'
        + (f' · {word("done" if milestones[field] else "not_done")}' if field else "") + "</li>"
        for name, url, field in steps(language)
    )
    telegram = form(
        "", f'<button type="submit" class="primary">{word("telegram")}</button>', target=PATH + "/telegram",
    ) if linked else ""
    return (
        '<script src="/ui/cabinet.js?v=5" defer></script>'
        f'<section class="login-card"><h1>{word("title")}</h1><p>{word("choose")}</p>'
        f'<p id="onboarding-link-status" data-csrf="{escape(csrf, quote=True)}"'
        f' data-error="{word("expired")}" role="status">{word(notice) if notice else ""}</p>'
        f'{choices}<ol>{links}</ol>{telegram}'
        f'<a href="/cabinet?lang={language}">{word("back")}</a></section>'
    )


@router.get(PATH)
async def page(request: Request, db: DbSession) -> HTMLResponse:
    from app.dashboard.web import (
        _AUTH_TTL,
        _LOGIN_COOKIE,
        _csrf_for_session,
        _document,
        _login_page,
        _partner_from_cookie,
    )

    _gate()
    language = account_locale(request)
    partner, session_id = await _partner_from_cookie(request, db)
    if partner is None or session_id is None:
        csrf = secrets.token_urlsafe(32)
        response = _login_page(csrf, language=language, onboarding_login=True)
        response.set_cookie(
            _LOGIN_COOKIE, csrf, max_age=_AUTH_TTL, secure=True, httponly=True, samesite="strict", path="/",
        )
    else:
        snapshot = await read_onboarding(db, actor_partner_id=partner.id)
        if snapshot is None:
            raise HTTPException(404, "onboarding_unavailable", headers=_HEADERS)
        csrf = _csrf_for_session(session_id, get_settings().telegram_bot_token or "")
        notice = request.query_params.get("notice", "")
        body = _render(
            snapshot, language, csrf, linked=bool(partner.telegram_id and telegram_bot_url()),
            notice=notice if notice in ("changed", "try_again") else "",
        )
        response = _document(label("title", language), body, language=language)
    response.headers.update(_HEADERS)
    return response


@router.post(PATH)
async def action(
    request: Request, db: DbSession, csrf: str = Form(""), action: str = Form(""),
    revision: str = Form(""), intent: str = Form(""), lang: str = Form(""),
):
    _gate()
    partner, session = await _signed_in(request, db)
    _check_write(request, session, csrf)
    if re.fullmatch(r"[0-9]{1,9}", revision) is None:
        raise HTTPException(422, "invalid_onboarding_action", headers=_HEADERS)
    try:
        command = OnboardingCommand(action=action, expected_revision=int(revision), intent=intent or None)
    except ValidationError:
        raise HTTPException(422, "invalid_onboarding_action", headers=_HEADERS) from None
    language = handoff.locale(lang)
    try:
        snapshot = await transition_onboarding(db, actor_partner_id=partner.id, command=command)
    except OnboardingVersionConflict:
        return _redirect(language, "&notice=changed")
    if snapshot is None:
        raise HTTPException(404, "onboarding_unavailable", headers=_HEADERS)
    await db.commit()
    return _redirect(language)


@router.post(PATH + "/telegram")
async def to_telegram(request: Request, db: DbSession, csrf: str = Form(""), lang: str = Form("")):
    _gate()
    partner, session = await _signed_in(request, db)
    _check_write(request, session, csrf)
    bot_url = telegram_bot_url()
    if not partner.telegram_id or not bot_url or not await can_access_onboarding(db, partner.id):
        raise HTTPException(404, "onboarding_unavailable", headers=_HEADERS)
    token = await handoff.issue(partner.id, "telegram", handoff.locale(lang))
    if token is None:
        return _redirect(handoff.locale(lang), "&notice=try_again")
    return RedirectResponse(
        bot_url + "?start=onb_" + token, status_code=303, headers={**_HEADERS, "Referrer-Policy": "no-referrer"},
    )


@router.post(PATH + "/resume-link")
async def resume_link(request: Request, db: DbSession, csrf: str = Form(""), token: str = Form("")):
    _gate()
    partner, session = await _signed_in(request, db)
    _check_write(request, session, csrf)
    if not await can_access_onboarding(db, partner.id):
        raise HTTPException(404, "onboarding_unavailable", headers=_HEADERS)
    language = await handoff.consume(token, partner.id, "web")
    if language is None:
        raise HTTPException(404, "onboarding_link_unavailable", headers=_HEADERS)
    return JSONResponse({"path": cabinet_path(language)}, headers=_HEADERS)
