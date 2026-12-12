"""Operator composer and tenant-scoped browser inbox."""

import asyncio
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from html import escape

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func, select, update
from starlette.background import BackgroundTask

from app.accounts.models import Partner
from app.api.dependencies import DbSession
from app.broadcasts.models import Attachment, Broadcast, Recipient
from app.broadcasts.service import draft_for, publish, test_publication, validate_link
from app.broadcasts.storage import inspect_file, materialize, store
from app.dashboard.portal import _check_write, _signed_in
from app.dashboard.portal_ui import _heading, _pagination, page_html
from app.dashboard.web import _csrf_for_session
from app.infrastructure.config import get_settings

router = APIRouter(include_in_schema=False)
_URL = re.compile(r"https://[^\s<>\u0000-\u001f]+")


def _e(value) -> str:
    return escape(str(value or ""), quote=True)


def _message_parts(body: str) -> list[dict]:
    """Preserve text and only expose links validated by the existing HTTPS policy."""
    output = []
    end = 0
    for match in _URL.finditer(body):
        raw = match.group().rstrip(".,;:!?)]}")
        try:
            validate_link(raw)
        except ValueError:
            continue
        output.append({"text": body[end:match.start()]})
        output.append({"text": raw, "url": raw})
        end = match.start() + len(raw)
    output.append({"text": body[end:]})
    return output


def _linkified(body: str) -> str:
    return "".join(
        f'<a href="{_e(part["url"])}" target="_blank" rel="noopener noreferrer">{_e(part["text"])}</a>'
        if "url" in part else _e(part["text"])
        for part in _message_parts(body)
    )


def operator(partner: Partner) -> bool:
    configured = get_settings().admin_telegram_id
    return bool(configured and partner.telegram_id == configured)


async def _admin(request, db):
    partner, session = await _signed_in(request, db)
    if not operator(partner):
        raise HTTPException(403, "admin_required")
    return partner, session


def _csrf(session):
    return _csrf_for_session(session, get_settings().telegram_bot_token or "")


def _hidden(csrf):
    return f'<input type="hidden" name="csrf" value="{_e(csrf)}">'


def _redirect(campaign_id=None):
    target = "/cabinet/broadcasts"
    return RedirectResponse(target + (f"/{campaign_id}" if campaign_id else ""), status_code=303)


def _validate_content(title, body, label, url):
    title, body, label, url = (s.strip() for s in (title, body, label, url))
    # Telegram counts UTF-16 code units; keep the whole title/body in one message.
    if not title or len(title) > 160 or len((title + "\n\n" + body).encode("utf-16-le")) // 2 > 4000:
        raise HTTPException(422, "broadcast_invalid_content")
    if len(label) > 64 or bool(label) != bool(url):
        raise HTTPException(422, "broadcast_invalid_button")
    if url:
        try:
            validate_link(url)
        except ValueError as exc:
            raise HTTPException(422, "broadcast_invalid_link") from exc
    return title, body, label or None, url or None


def _visible(now):
    return Broadcast.published_at <= now


async def unread_count(db, partner_id):
    return (await db.execute(
        select(func.count(Recipient.id))
        .join(Broadcast, Broadcast.id == Recipient.broadcast_id)
        .where(Recipient.partner_id == partner_id, Recipient.read_at.is_(None), _visible(datetime.now(UTC)))
    )).scalar_one()


def _message(campaign, files, *, title_id=None):
    media = []
    for item in files:
        url = f"/cabinet/broadcast-files/{_e(item.id)}"
        if item.content_type.startswith("image/"):
            media.append(f'<a href="{url}"><img src="{url}" loading="lazy" alt="{_e(item.file_name)}"></a>')
        elif item.content_type == "video/mp4":
            media.append(
                f'<video controls playsinline preload="none" aria-label="{_e(item.file_name)}" src="{url}"></video>'
            )
        else:
            media.append(f'<a class="button button-secondary" href="{url}">↓ {_e(item.file_name)}</a>')
    button = ""
    if campaign.button_url:
        button = (
            f'<a class="button button-primary" href="{_e(campaign.button_url)}" '
            f'target="_blank" rel="noopener noreferrer">{_e(campaign.button_label)}</a>'
        )
    title_attr = f' id="{_e(title_id)}"' if title_id else ''
    return (
        f'<h2{title_attr}>{_e(campaign.title)}</h2><div class="broadcast-copy">{_linkified(campaign.body)}</div>'
        f'<div class="broadcast-media">{"".join(media)}</div>{button}'
    )


async def _inbox_rows(db, partner, page):
    now = datetime.now(UTC)
    query = (
        select(Broadcast, Recipient)
        .join(Recipient, Recipient.broadcast_id == Broadcast.id)
        .where(Recipient.partner_id == partner.id, _visible(now))
        .order_by(Broadcast.published_at.desc(), Broadcast.id)
    )
    total = (await db.execute(select(func.count()).select_from(query.order_by(None).subquery()))).scalar_one()
    rows = (await db.execute(query.offset((page - 1) * 25).limit(25))).all()
    grouped = defaultdict(list)
    if rows:
        files = (await db.execute(select(Attachment).where(
            Attachment.broadcast_id.in_([campaign.id for campaign, _ in rows])
        ).order_by(Attachment.position, Attachment.id))).scalars().all()
        for item in files:
            grouped[item.broadcast_id].append(item)
    return rows, grouped, total


def _projection(campaign, recipient, files):
    button = None
    if campaign.button_url:
        try:
            button = {"label": campaign.button_label, "url": validate_link(campaign.button_url)}
        except ValueError:
            pass
    return {
        "id": recipient.id, "title": campaign.title, "parts": _message_parts(campaign.body),
        "publishedAt": campaign.published_at.isoformat(), "read": recipient.read_at is not None,
        "test": bool(campaign.test_of), "button": button,
        "attachments": [{
            "id": item.id, "name": item.file_name, "contentType": item.content_type,
        } for item in files],
    }


async def _dashboard_popup(db, partner_id):
    row = (await db.execute(
        select(Broadcast, Recipient)
        .join(Recipient, Recipient.broadcast_id == Broadcast.id)
        .where(
            Recipient.partner_id == partner_id, Recipient.read_at.is_(None),
            Broadcast.show_on_dashboard.is_(True), Broadcast.test_of.is_(None), _visible(datetime.now(UTC)),
        )
        .order_by(Broadcast.published_at.desc(), Broadcast.id)
        .limit(1)
    )).first()
    if row is None:
        return None
    campaign, recipient = row
    files = (await db.execute(
        select(Attachment).where(Attachment.broadcast_id == campaign.id).order_by(Attachment.position, Attachment.id)
    )).scalars().all()
    return campaign, recipient, files


async def dashboard_popup_projection(db, partner_id, csrf):
    popup = await _dashboard_popup(db, partner_id)
    return {**_projection(*popup), "csrf": csrf} if popup is not None else None


async def render_dashboard_popup(db, partner_id, csrf):
    popup = await _dashboard_popup(db, partner_id)
    if popup is None:
        return ""
    campaign, recipient, files = popup
    return (
        '<dialog class="dashboard-broadcast-popup" data-dashboard-broadcast aria-labelledby="broadcast-popup-title">'
        '<p class="eyebrow">НОВОЕ В НЕЙРОНЫЧЕ</p>'
        f'{_message(campaign, files, title_id="broadcast-popup-title")}'
        f'<form method="post" action="/cabinet/broadcast-read/{_e(recipient.id)}">'
        f'{_hidden(csrf)}<input type="hidden" name="overview" value="true">'
        '<button class="button button-primary" type="submit" autofocus>Понятно</button></form></dialog>'
    )


async def inbox_projection(db, partner, page):
    rows, grouped, total = await _inbox_rows(db, partner, page)
    messages = [_projection(campaign, recipient, grouped[campaign.id]) for campaign, recipient in rows]
    return {"rows": messages, "total": total, "page": page, "pageSize": 25}


async def render_inbox(db, partner, csrf, page):
    rows, grouped, total = await _inbox_rows(db, partner, page)
    cards = []
    for campaign, recipient in rows:
        action = ""
        if recipient.read_at is None:
            action = (
                f'<form method="post" action="/cabinet/broadcast-read/{_e(recipient.id)}">'
                f'{_hidden(csrf)}<button class="button button-secondary">Отметить прочитанным</button></form>'
            )
        cards.append(
            f'<article class="panel broadcast-card"><p class="eyebrow">'
            f'{"Новое" if recipient.read_at is None else "Прочитано"} · {_e(str(campaign.published_at)[:10])}</p>'
            f'{"<p>Тестовая публикация</p>" if campaign.test_of else ""}'
            f'{_message(campaign, grouped[campaign.id])}{action}</article>'
        )
    return (
        _heading("Аккаунт", "Уведомления", "Новости, обновления и важные сообщения от Нейроныч API.")
        + ("".join(cards) if cards else '<div class="panel empty">Пока нет уведомлений.</div>')
        + _pagination("notifications", total, page)
    )


@router.post("/cabinet/broadcast-read/{recipient_id}")
async def read_notification(
    recipient_id: str, request: Request, db: DbSession, csrf: str = Form(...), overview: bool = Form(False),
):
    partner, session = await _signed_in(request, db)
    _check_write(request, session, csrf)
    now = datetime.now(UTC)
    result = await db.execute(
        update(Recipient).where(
            Recipient.id == recipient_id, Recipient.partner_id == partner.id,
            Recipient.broadcast_id.in_(select(Broadcast.id).where(_visible(now))),
        ).values(read_at=func.coalesce(Recipient.read_at, now))
    )
    if not result.rowcount:
        raise HTTPException(404, "notification_not_found")
    if request.headers.get("Accept") == "application/json":
        return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    section = "overview&ui=classic" if overview else "notifications"
    return RedirectResponse("/cabinet?section=" + section, status_code=303)


def _content_form(campaign=None):
    return (
        '<label>Заголовок<input name="title" maxlength="160" required '
        f'value="{_e(campaign.title if campaign else "")}"></label>'
        '<label>Сообщение<textarea name="body" rows="8" maxlength="3800">'
        f'{_e(campaign.body if campaign else "")}</textarea></label>'
        '<label>Текст кнопки (необязательно)<input name="button_label" maxlength="64" '
        f'value="{_e(campaign.button_label if campaign else "")}"></label>'
        '<label>Ссылка кнопки (HTTPS)<input name="button_url" type="url" maxlength="2048" '
        f'value="{_e(campaign.button_url if campaign else "")}"></label>'
    )


@router.get("/cabinet/broadcasts", response_class=HTMLResponse)
async def admin_list(request: Request, db: DbSession):
    admin, session = await _admin(request, db)
    csrf = _csrf(session)
    rows = (await db.execute(
        select(Broadcast).where(Broadcast.created_by == admin.id).order_by(Broadcast.created_at.desc()).limit(100)
    )).scalars().all()
    history = "".join(
        f'<li><a href="/cabinet/broadcasts/{_e(item.id)}">{_e(item.title)}</a> — '
        f'{"Тест" if item.test_of else "Опубликована / запланирована" if item.published_at else "Черновик"}</li>'
        for item in rows
    )
    body = (
        _heading("Администрирование", "Рассылки", "Сервисные сообщения в Telegram и личном кабинете.")
        + '<section class="panel broadcast-card"><h2>Новая рассылка</h2>'
        + f'<form class="broadcast-form" method="post">{_hidden(csrf)}{_content_form()}'
        + '<button class="button button-primary">Создать черновик</button></form></section>'
        + f'<section class="panel broadcast-card"><h2>История</h2><ul>{history}</ul></section>'
    )
    return page_html(admin, "broadcasts", body, csrf, unread_count=await unread_count(db, admin.id))


@router.post("/cabinet/broadcasts")
async def create_draft(
    request: Request, db: DbSession, csrf: str = Form(...), title: str = Form(...),
    body: str = Form(""), button_label: str = Form(""), button_url: str = Form(""),
):
    admin, session = await _admin(request, db)
    _check_write(request, session, csrf)
    title, body, label, url = _validate_content(title, body, button_label, button_url)
    campaign = Broadcast(created_by=admin.id, title=title, body=body, button_label=label, button_url=url)
    db.add(campaign)
    await db.flush()
    return _redirect(campaign.id)


@router.get("/cabinet/broadcasts/{campaign_id}", response_class=HTMLResponse)
async def admin_detail(campaign_id: str, request: Request, db: DbSession):
    admin, session = await _admin(request, db)
    campaign = await draft_for(db, campaign_id, admin.id)
    csrf = _csrf(session)
    files = (await db.execute(
        select(Attachment).where(Attachment.broadcast_id == campaign.id).order_by(Attachment.position, Attachment.id)
    )).scalars().all()
    content = _heading(
        "Рассылки", campaign.title, "Предпросмотр сообщения", '<a href="/cabinet/broadcasts">← История</a>',
    )
    content += f'<section class="panel broadcast-card">{_message(campaign, files)}</section>'
    action = f"/cabinet/broadcasts/{_e(campaign.id)}"
    if campaign.published_at:
        counts = (await db.execute(
            select(Recipient.telegram_status, func.count(), func.count(Recipient.read_at))
            .where(Recipient.broadcast_id == campaign.id).group_by(Recipient.telegram_status)
        )).all()
        labels = {
            "pending": "В очереди", "sending": "Отправляется", "sent": "Доставлено",
            "failed": "Ошибка", "unknown": "Неопределённый результат", "skipped": "Не требуется",
        }
        stats = "".join(f'<li>{_e(labels.get(status, status))}: {count}</li>' for status, count, _ in counts)
        content += (
            f'<section class="panel broadcast-card"><h2>Статистика</h2><p>Публикация (UTC): '
            f'{_e(campaign.published_at)}</p>'
            f'<p>Показ на главной: {"включён" if campaign.show_on_dashboard else "выключен"}.</p>'
            f'<p>Получателей на сайте: {sum(c for _, c, _ in counts)} · '
            f'Прочитано: {sum(c for _, _, c in counts)}</p><h3>Telegram</h3><ul>{stats}</ul></section>'
        )
    else:
        recipients = (await db.execute(
            select(Partner).where(Partner.status == "active").order_by(Partner.company_name, Partner.id)
        )).scalars().all()
        options = "".join(
            f'<option value="{_e(p.id)}">{_e(p.company_name)} — {_e(p.project_name)}</option>' for p in recipients
        )
        remove = "".join(
            f'<form method="post" action="{action}/remove">{_hidden(csrf)}'
            f'<input type="hidden" name="attachment_id" value="{_e(f.id)}">'
            f'<span>{_e(f.file_name)}</span> <button class="button button-secondary">Удалить</button>'
            f'<button class="button button-secondary" formaction="{action}/move" '
            'name="direction" value="up">↑</button>'
            f'<button class="button button-secondary" formaction="{action}/move" '
            'name="direction" value="down">↓</button>'
            '</form>'
            for f in files
        )
        content += (
            '<section class="panel broadcast-card"><h2>Редактор</h2>'
            f'<form class="broadcast-form" method="post" action="{action}/edit">'
            f'{_hidden(csrf)}{_content_form(campaign)}<button class="button button-secondary">Сохранить</button>'
            '</form></section><section class="panel broadcast-card"><h2>Вложения</h2>'
            f'{remove}<form method="post" enctype="multipart/form-data" action="{action}/upload">'
            f'{_hidden(csrf)}<input type="file" name="files" multiple required '
            'accept=".jpg,.jpeg,.png,.webp,.mp4,.pdf,.docx,.xlsx">'
            '<button class="button button-secondary">Загрузить</button></form></section>'
            '<section class="panel broadcast-card"><h2>Публикация</h2>'
            f'<form method="post" action="{action}/test">{_hidden(csrf)}'
            '<button class="button button-secondary">Отправить тест себе</button></form>'
            '<p>Повторный тест без изменений не отправляется повторно.</p>'
            f'<form class="broadcast-form" method="post" action="{action}/publish">{_hidden(csrf)}'
            '<label>Аудитория<select name="audience" required><option value="">Выберите аудиторию</option>'
            f'<option value="all">Все активные ({len(recipients)})</option>'
            '<option value="selected">Выбранные партнёры</option></select></label>'
            f'<label>Выбор партнёров<select name="recipient_ids" multiple size="6">{options}</select></label>'
            '<label>Запланировать (UTC, необязательно)<input type="datetime-local" name="scheduled_at"></label>'
            '<label><input type="checkbox" name="show_on_dashboard" value="true">'
            ' Показать всплывающее объявление на главной кабинета</label>'
            '<p>Каналы: сайт и Telegram (если подключён). Только сервисные уведомления. Публикация необратима.</p>'
            '<label><input type="checkbox" name="confirm" value="yes" required> Подтверждаю отправку</label>'
            '<button class="button button-primary">Опубликовать рассылку</button></form></section>'
        )
    return page_html(admin, "broadcasts", content, csrf, unread_count=await unread_count(db, admin.id))


async def _locked_draft(request, db, csrf, campaign_id):
    admin, session = await _admin(request, db)
    _check_write(request, session, csrf)
    campaign = await draft_for(db, campaign_id, admin.id, lock=True)
    if campaign.published_at:
        raise HTTPException(409, "broadcast_already_published")
    return campaign


@router.post("/cabinet/broadcasts/{campaign_id}/edit")
async def edit_draft(
    campaign_id: str, request: Request, db: DbSession, csrf: str = Form(...), title: str = Form(...),
    body: str = Form(""), button_label: str = Form(""), button_url: str = Form(""),
):
    campaign = await _locked_draft(request, db, csrf, campaign_id)
    campaign.title, campaign.body, campaign.button_label, campaign.button_url = _validate_content(
        title, body, button_label, button_url
    )
    return _redirect(campaign.id)


@router.post("/cabinet/broadcasts/{campaign_id}/upload")
async def upload(
    campaign_id: str, request: Request, db: DbSession,
    csrf: str = Form(...), files: list[UploadFile] = File(...),
):
    campaign = await _locked_draft(request, db, csrf, campaign_id)
    settings = get_settings()
    count = (await db.execute(select(func.count(Attachment.id)).where(
        Attachment.broadcast_id == campaign.id
    ))).scalar_one()
    if not files or count + len(files) > settings.broadcast_max_attachments:
        raise HTTPException(422, "broadcast_attachment_count")
    validated = []
    for file in files:
        try:
            validated.append(await asyncio.to_thread(
                inspect_file, file.file, file.filename or "", max_bytes=settings.broadcast_attachment_max_bytes
            ))
        except ValueError as exc:
            raise HTTPException(422, "broadcast_invalid_attachment") from exc
    highest = (await db.execute(select(func.max(Attachment.position)).where(
        Attachment.broadcast_id == campaign.id
    ))).scalar_one()
    for position, (file, (name, mime, size)) in enumerate(
        zip(files, validated, strict=True), start=(highest if highest is not None else -1) + 1,
    ):
        item = Attachment(
            broadcast_id=campaign.id, file_name=name, content_type=mime, size_bytes=size, position=position,
        )
        db.add(item)
        await db.flush()
        await store(item.id, file.file, mime)
    return _redirect(campaign.id)


@router.post("/cabinet/broadcasts/{campaign_id}/remove")
async def remove_attachment(
    campaign_id: str, request: Request, db: DbSession, csrf: str = Form(...), attachment_id: str = Form(...),
):
    campaign = await _locked_draft(request, db, csrf, campaign_id)
    item = await db.get(Attachment, attachment_id)
    if not item or item.broadcast_id != campaign.id:
        raise HTTPException(404, "attachment_not_found")
    await db.delete(item)
    # Object deletion is intentionally deferred to offline orphan reconciliation.
    return _redirect(campaign.id)


@router.post("/cabinet/broadcasts/{campaign_id}/move")
async def move_attachment(
    campaign_id: str, request: Request, db: DbSession, csrf: str = Form(...),
    attachment_id: str = Form(...), direction: str = Form(...),
):
    campaign = await _locked_draft(request, db, csrf, campaign_id)
    files = list((await db.execute(
        select(Attachment).where(Attachment.broadcast_id == campaign.id).order_by(Attachment.position, Attachment.id)
    )).scalars().all())
    index = next((i for i, item in enumerate(files) if item.id == attachment_id), None)
    if index is None:
        raise HTTPException(404, "attachment_not_found")
    if direction not in {"up", "down"}:
        raise HTTPException(422, "invalid_direction")
    target = index + (-1 if direction == "up" else 1)
    if 0 <= target < len(files):
        files[index], files[target] = files[target], files[index]
        for position, item in enumerate(files):
            item.position = position
    return _redirect(campaign.id)


@router.post("/cabinet/broadcasts/{campaign_id}/test")
async def send_test(campaign_id: str, request: Request, db: DbSession, csrf: str = Form(...)):
    admin, session = await _admin(request, db)
    _check_write(request, session, csrf)
    test = await test_publication(db, campaign_id, admin.id)
    return _redirect(test.id)


@router.post("/cabinet/broadcasts/{campaign_id}/publish")
async def publish_draft(
    campaign_id: str, request: Request, db: DbSession, csrf: str = Form(...),
    confirm: str = Form(""), audience: str = Form(""), recipient_ids: list[str] | None = Form(None),
    scheduled_at: str = Form(""), show_on_dashboard: bool = Form(False),
):
    admin, session = await _admin(request, db)
    _check_write(request, session, csrf)
    if confirm != "yes" or audience not in {"all", "selected"}:
        raise HTTPException(422, "broadcast_confirmation_required")
    if audience == "selected" and not recipient_ids:
        raise HTTPException(422, "broadcast_no_recipients")
    if audience == "all" and recipient_ids:
        raise HTTPException(422, "broadcast_ambiguous_audience")
    planned = None
    if scheduled_at:
        try:
            planned = datetime.fromisoformat(scheduled_at)
            if planned.tzinfo is not None:
                raise ValueError
            planned = planned.replace(tzinfo=UTC)
            now = datetime.now(UTC)
            if not now < planned < now + timedelta(days=365):
                raise ValueError
        except ValueError as exc:
            raise HTTPException(422, "broadcast_invalid_schedule") from exc
    await publish(
        db, campaign_id, admin.id, recipient_ids if audience == "selected" else None,
        scheduled_at=planned, show_on_dashboard=show_on_dashboard,
    )
    return _redirect(campaign_id)


@router.get("/cabinet/broadcast-files/{attachment_id}")
async def file_download(attachment_id: str, request: Request, db: DbSession):
    partner, _ = await _signed_in(request, db)
    item = await db.get(Attachment, attachment_id)
    if item is None:
        raise HTTPException(404, "attachment_not_found")
    campaign = await db.get(Broadcast, item.broadcast_id)
    allowed = operator(partner) and campaign.created_by == partner.id
    if not allowed:
        allowed = (await db.execute(
            select(Recipient.id).join(Broadcast, Broadcast.id == Recipient.broadcast_id).where(
                Recipient.broadcast_id == campaign.id, Recipient.partner_id == partner.id, _visible(datetime.now(UTC))
            )
        )).scalar_one_or_none() is not None
    if not allowed:
        raise HTTPException(404, "attachment_not_found")
    context = materialize(item.object_id or item.id)
    path = await context.__aenter__()
    if not path.is_file():
        await context.__aexit__(None, None, None)
        raise HTTPException(404, "attachment_not_found")
    inline = item.content_type.startswith(("image/", "video/"))
    return FileResponse(
        path, media_type=item.content_type, filename=item.file_name,
        content_disposition_type="inline" if inline else "attachment",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        background=BackgroundTask(context.__aexit__, None, None, None),
    )
