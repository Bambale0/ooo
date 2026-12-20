"""Operator-only activation; never modifies attribution or balances."""

import logging
from html import escape
from typing import Literal

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.api.dependencies import DbSession
from app.broadcasts.web import _admin, _csrf
from app.dashboard.portal import _check_write
from app.dashboard.portal_ui import _heading, page_html
from app.referrals.web_switch import set_web_referrals, web_referrals_enabled

router = APIRouter(include_in_schema=False)
_URL = "/cabinet/admin/web-referrals"
_log = logging.getLogger(__name__)


@router.get(_URL, response_class=HTMLResponse)
async def page(request: Request, db: DbSession):
    admin, session = await _admin(request, db)
    enabled = await web_referrals_enabled(db)
    csrf = _csrf(session)
    heading = _heading("Администрирование", "Веб-рефералы", "Управление новыми регистрациями по веб-ссылке.")
    state = "Включена" if enabled else "Выключена"
    button = "Выключить" if enabled else "Включить"
    body = (
        f'{heading}<section class="panel broadcast-card"><h2>Веб-реферальная программа: {state}</h2>'
        '<p>После включения новые пользователи, пришедшие по веб-ссылке, закрепляются за партнёром '
        'при регистрации через Яндекс ID. Вознаграждение начисляется только после оплаченного пополнения.</p>'
        '<p>Выключение останавливает новые веб-привязки. '
        'Прежние привязки, начисления и ссылки Telegram не меняются.</p>'
        f'<form class="broadcast-form" method="post" action="{_URL}">'
        f'<input type="hidden" name="csrf" value="{escape(csrf, quote=True)}">'
        f'<button class="button button-primary" name="enabled" value="{0 if enabled else 1}">{button}</button>'
        '</form></section>'
    )
    response = page_html(admin, "web-referrals", body, csrf)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post(_URL)
async def update(request: Request, db: DbSession, enabled: Literal["0", "1"] = Form(...), csrf: str = Form(...)):
    admin, session = await _admin(request, db)
    _check_write(request, session, csrf)
    actor_id = admin.id
    await set_web_referrals(db, enabled=enabled == "1", actor_id=actor_id)
    await db.commit()
    _log.info("web_referral_switch_set", extra={"actor_partner_id": actor_id, "enabled": enabled == "1"})
    return RedirectResponse(_URL, status_code=303, headers={"Cache-Control": "no-store"})
