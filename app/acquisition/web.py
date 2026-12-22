"""Explicit consent landing for campaign links, isolated from direct and referral traffic."""

from html import escape

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.acquisition.context import COOKIE, TTL, capture, normalize
from app.api.public_ui import telegram_bot_url
from app.infrastructure.config import get_settings

router = APIRouter(include_in_schema=False)
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "strict-origin", "X-Robots-Tag": "noindex, nofollow"}


@router.get("/a", response_class=HTMLResponse)
async def landing(utm_source: str = "", utm_medium: str = "", utm_campaign: str = ""):
    tags = normalize(utm_source, utm_medium, utm_campaign)
    if not get_settings().acquisition_enabled or tags is None:
        return RedirectResponse("/cabinet", status_code=303, headers=_HEADERS)
    fields = "".join(
        f'<input type="hidden" name="utm_{key}" value="{escape(value, quote=True)}">'
        for key, value in tags.items()
    )
    telegram = ('<button name="target" value="telegram">Сохранить и открыть Telegram</button>'
                if telegram_bot_url() else "")
    return HTMLResponse(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        '<title>Переход в Нейроныч API</title><main><h1>Переход в Нейроныч API</h1>'
        '<p>По желанию можно сохранить источник и код кампании на 30 дней. '
        'После новой регистрации источник сохранится в вашем аккаунте для внутренней статистики. '
        'Это не влияет на доступ, оплату и партнёрское вознаграждение.</p>'
        '<a href="/cabinet">Продолжить без сохранения</a>'
        f'<form method="post" action="/a">{fields}'
        '<button name="target" value="web">Сохранить и открыть кабинет</button>'
        f'{telegram}</form></main></html>', headers=_HEADERS,
    )


@router.post("/a")
async def consent(
    request: Request, target: str = Form(""), utm_source: str = Form(""),
    utm_medium: str = Form(""), utm_campaign: str = Form(""),
):
    settings = get_settings()
    default = RedirectResponse("/cabinet", status_code=303, headers=_HEADERS)
    if not settings.acquisition_enabled:
        return default
    if request.headers.get("origin") != settings.public_api_base_url.rstrip("/"):
        raise HTTPException(403, "invalid_campaign_consent_origin")
    tags = normalize(utm_source, utm_medium, utm_campaign)
    if tags is None or target not in {"web", "telegram"}:
        return default
    bot_url = telegram_bot_url() if target == "telegram" else ""
    if target == "telegram" and not bot_url:
        return default
    token = await capture(tags, request.cookies.get(COOKIE, ""), telegram=bool(bot_url))
    if bot_url:
        return RedirectResponse(bot_url + ("?start=acq_" + token if token else ""), status_code=303, headers=_HEADERS)
    if token:
        default.set_cookie(COOKIE, token, max_age=TTL, secure=True, httponly=True, samesite="lax", path="/")
    return default
