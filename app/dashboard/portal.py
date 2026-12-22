"""Authenticated browser workflows for the partner portal.

This is a BFF: no machine API key is ever stored in the browser. Every query is
tenant-scoped to the server-side Telegram session, and every mutation uses CSRF.
"""

import csv
import hmac
import io
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select

from app.accounts.models import ApiKey, Partner
from app.api.dependencies import DbSession
from app.billing.models import LedgerEntry
from app.catalog.models import Model, PartnerModelGrant, PartnerPrice, PartnerPriceSnapshot
from app.generations.models import Generation
from app.infrastructure.config import get_settings
from app.payments.models import PaymentInvoice

router = APIRouter(tags=["Partner portal"], include_in_schema=False)
_PAGE_SIZE = 25
_EXPORT_LIMIT = 1000
_MAX_PERIOD = 90
_ALLOWED_SECTIONS = frozenset(
    {
        "overview", "playground", "activity", "logs", "models", "keys",
        "credits", "invoices", "ledger", "settings", "referrals", "integration", "notifications",
    }
)


def _checkout_redirect_url(invoice: PaymentInvoice | None) -> str | None:
    """Only navigate to a known payment provider's HTTPS checkout after a successful create."""
    if invoice is None or invoice.status != "active" or not invoice.invoice_url:
        return None
    url = invoice.invoice_url
    if "\\" in url or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return None
    allowed_hosts = {"lava_top": {"app.lava.top"}, "crypto_pay": {"t.me", "pay.crypt.bot"}}
    try:
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.hostname not in allowed_hosts.get(invoice.provider, set())
            or parts.username is not None
            or parts.password is not None
            or parts.port not in (None, 443)
        ):
            return None
    except ValueError:
        return None
    return url


def _int_value(value: str | None, *, default: int, minimum: int, maximum: int) -> int:
    if value is None or not value.isascii() or not value.isdecimal():
        return default
    return max(minimum, min(maximum, int(value[:9])))


def _period(request: Request) -> int:
    period = _int_value(request.query_params.get("days"), default=30, minimum=1, maximum=_MAX_PERIOD)
    return period if period in (7, 30, 90) else 30


async def _signed_in(request: Request, db: DbSession) -> tuple[Partner, str]:
    from app.dashboard.web import _partner_from_cookie

    partner, session_id = await _partner_from_cookie(request, db)
    if partner is None or session_id is None:
        raise HTTPException(401, "cabinet_not_authenticated")
    return partner, session_id


def _check_write(request: Request, session_id: str, csrf: str) -> None:
    from app.dashboard.web import _csrf_for_session

    settings = get_settings()
    origin = urlsplit(request.headers.get("origin", ""))
    allowed = urlsplit(settings.public_api_base_url.rstrip("/"))
    if (origin.scheme, origin.netloc) != (allowed.scheme, allowed.netloc):
        raise HTTPException(403, "invalid_cabinet_origin")
    expected = _csrf_for_session(session_id, settings.telegram_bot_token or "")
    if not csrf or not hmac.compare_digest(expected, csrf):
        raise HTTPException(403, "invalid_cabinet_csrf")


async def _page_items(db: DbSession, statement, page: int) -> tuple[list, int]:
    # Counting the filtered subquery avoids SQLAlchemy private internals and
    # preserves every tenant and status predicate of the displayed result set.
    count_query = select(func.count()).select_from(statement.order_by(None).subquery())
    total = (await db.execute(count_query)).scalar_one()
    rows = (await db.execute(statement.limit(_PAGE_SIZE).offset((page - 1) * _PAGE_SIZE))).scalars().all()
    return list(rows), total


async def _usage(db: DbSession, partner_id: str, days: int) -> dict:
    start = datetime.now(UTC) - timedelta(days=days)
    by_day = (
        await db.execute(
            select(
                func.date(Generation.created_at).label("day"),
                func.count(Generation.id).label("requests"),
                func.coalesce(func.sum(Generation.actual_charge_rub), 0).label("spent"),
                func.count(Generation.id).filter(Generation.status == "completed").label("completed"),
                func.count(Generation.id).filter(Generation.status.in_(("failed", "cancelled"))).label("failed"),
            )
            .where(Generation.partner_id == partner_id, Generation.created_at >= start)
            .group_by(func.date(Generation.created_at))
            .order_by(func.date(Generation.created_at))
        )
    ).all()
    by_model = (
        await db.execute(
            select(
                Generation.model_slug,
                func.count(Generation.id).label("requests"),
                func.coalesce(func.sum(Generation.actual_charge_rub), 0).label("spent"),
            )
            .where(Generation.partner_id == partner_id, Generation.created_at >= start)
            .group_by(Generation.model_slug)
            .order_by(func.coalesce(func.sum(Generation.actual_charge_rub), 0).desc())
            .limit(15)
        )
    ).all()
    total_requests = sum(row.requests for row in by_day)
    total_spent = sum((Decimal(row.spent) for row in by_day), Decimal("0"))
    return {
        "days": days,
        "daily": [(str(row.day)[:10], int(row.requests), Decimal(row.spent)) for row in by_day],
        "models": [(row.model_slug, int(row.requests), Decimal(row.spent)) for row in by_model],
        "requests": total_requests,
        "completed": sum(row.completed for row in by_day),
        "failed": sum(row.failed for row in by_day),
        "spent": total_spent,
    }


def _workspace_money(value: Decimal | None) -> str | None:
    return format(value, ".2f") if value is not None else None


def _workspace_generation(gen: Generation, *, detail: bool = False) -> dict:
    item = {
        "id": gen.id, "model": gen.model_slug, "status": gen.status,
        "amount": _workspace_money(gen.actual_charge_rub), "createdAt": gen.created_at.isoformat(),
    }
    if detail:
        item.update({
            "mode": gen.mode, "resolution": gen.resolution, "duration": gen.duration_seconds,
            "prompt": (gen.prompt or "")[:1800],
            "finalizedAt": gen.client_finalized_at.isoformat() if gen.client_finalized_at else None,
        })
    return item


def _workspace_usage(usage: dict) -> dict:
    return {
        "days": usage["days"], "requests": usage["requests"], "completed": usage["completed"],
        "failed": usage["failed"], "spent": _workspace_money(usage["spent"]),
        "daily": [{"date": date, "requests": count, "spent": _workspace_money(spent)}
                  for date, count, spent in usage["daily"]],
        "models": [{"model": model, "requests": count, "spent": _workspace_money(spent)}
                   for model, count, spent in usage["models"]],
    }


async def _catalog_rows(request: Request, db: DbSession, partner: Partner) -> tuple[list, str]:
    """Partner-visible tariffs, shared by classic and React catalog views."""
    query = (
        select(Model, PartnerPrice, PartnerPriceSnapshot)
        .join(PartnerPrice, PartnerPrice.model_id == Model.id)
        .outerjoin(
            PartnerPriceSnapshot,
            and_(
                PartnerPriceSnapshot.partner_price_id == PartnerPrice.id,
                PartnerPriceSnapshot.partner_id == partner.id,
            ),
        )
        .outerjoin(
            PartnerModelGrant,
            and_(
                PartnerModelGrant.model_id == Model.id,
                PartnerModelGrant.partner_id == partner.id,
                PartnerModelGrant.revoked_at.is_(None),
            ),
        )
        .where(
            or_(
                Model.status == "production",
                and_(Model.status == "restricted", PartnerModelGrant.id.is_not(None)),
            )
        )
        .order_by(Model.name, PartnerPrice.mode, PartnerPrice.resolution)
    )
    tariff_rows = list((await db.execute(query)).all())
    search = request.query_params.get("q", "")[:80].strip()
    if search:
        tariff_rows = [
            row for row in tariff_rows
            if search.casefold() in (row[0].slug + " " + row[0].name).casefold()
        ]
    return tariff_rows, search


def _workspace_invoice(invoice: PaymentInvoice, language: str = "ru") -> dict:
    from app.dashboard.billing_locale import payment_method_label
    from app.payments.methods import checkout_label, invoice_method

    try:
        checkout = checkout_label(invoice)
    except ValueError:
        # Never substitute RUB for an invalid persisted USD checkout amount.
        checkout = None
    return {
        "id": invoice.id, "createdAt": invoice.created_at.isoformat(),
        "method": payment_method_label(invoice_method(invoice), language, invoice.provider),
        "amount": _workspace_money(invoice.requested_rub), "checkout": checkout,
        "status": invoice.status, "url": _checkout_redirect_url(invoice) if checkout is not None else None,
        "canCancel": invoice.status == "active" and invoice.provider == "crypto_pay",
    }


@router.get("/cabinet/workspace-data", include_in_schema=False)
async def workspace_data(request: Request, db: DbSession) -> JSONResponse:
    """A read-only, session-bound projection; no provider credentials or internal costs."""
    from app.dashboard.account_locale import account_locale
    from app.dashboard.billing_locale import payment_method_label
    from app.dashboard.web import _HEADERS, _money, _partner_from_cookie
    from app.infrastructure.urls import docs_href

    language = account_locale(request)
    headers = {**_HEADERS, "Vary": "Cookie"}
    partner, session_id = await _partner_from_cookie(request, db)
    if partner is None or session_id is None:
        return JSONResponse({"detail": "cabinet_not_authenticated"}, status_code=401, headers=headers)
    section = request.query_params.get("section", "overview")
    from app.dashboard.react_ui import REACT_WORKSPACE_SECTIONS

    if section not in REACT_WORKSPACE_SECTIONS:
        return JSONResponse({"detail": "section_not_available"}, status_code=404, headers=headers)
    from app.broadcasts.web import dashboard_popup_projection, operator, unread_count

    data = {
        "section": section, "balanceDisplay": _money(partner.balance_rub), "docsUrl": docs_href(),
        "unreadCount": await unread_count(db, partner.id), "canManageBroadcasts": operator(partner),
    }
    page = _int_value(request.query_params.get("page"), default=1, minimum=1, maximum=100000)
    if section in {"overview", "activity"}:
        usage = await _usage(db, partner.id, 30 if section == "overview" else _period(request))
        data["usage"] = _workspace_usage(usage)
        if section == "overview":
            from app.dashboard.web import _csrf_for_session

            data["broadcastPopup"] = await dashboard_popup_projection(
                db, partner.id, _csrf_for_session(session_id, get_settings().telegram_bot_token or ""),
            )
            recent = (await db.execute(
                select(Generation).where(Generation.partner_id == partner.id)
                .order_by(Generation.created_at.desc()).limit(7)
            )).scalars().all()
            keys = (await db.execute(
                select(ApiKey).where(ApiKey.partner_id == partner.id)
                .order_by(ApiKey.created_at.desc()).limit(5)
            )).scalars().all()
            active = (await db.execute(
                select(func.count()).select_from(ApiKey)
                .where(ApiKey.partner_id == partner.id, ApiKey.is_active.is_(True))
            )).scalar_one()
            data.update({
                "availableBalance": _money(partner.available_balance_rub), "activeKeys": active,
                "recent": [_workspace_generation(gen) for gen in recent],
                "keys": [{"name": key.name, "prefix": key.key_prefix, "active": key.is_active} for key in keys],
            })
    elif section == "playground":
        from app.dashboard.web import _csrf_for_session

        data.update({
            "csrf": _csrf_for_session(session_id, get_settings().telegram_bot_token or ""),
            "modelId": request.query_params.get("model", "")[:80],
            "generationId": request.query_params.get("generation_id", "")[:40],
            "scope": partner.id,
        })
    elif section == "notifications":
        from app.broadcasts.web import inbox_projection
        from app.dashboard.web import _csrf_for_session

        data.update(await inbox_projection(db, partner, page))
        data["csrf"] = _csrf_for_session(session_id, get_settings().telegram_bot_token or "")
    elif section == "referrals":
        from urllib.parse import quote

        from app.api.public_ui import telegram_bot_url
        from app.referrals.models import ReferralCommission
        from app.referrals.service import (
            API_TOPUP_RATE,
            DEVELOPMENT_ORDER_RATE,
            get_or_create_profile,
            rate_percent,
            referral_stats,
        )
        from app.referrals.web_context import share_link
        from app.referrals.web_switch import web_referrals_enabled

        profile = await get_or_create_profile(db, partner.id)
        stats = await referral_stats(db, partner.id)
        query = select(ReferralCommission).where(ReferralCommission.referrer_partner_id == partner.id)
        kinds_allowed = ("api_topup", "api_topup_refund", "development_order")
        selected = request.query_params.get("type", "")
        if selected and selected not in kinds_allowed:
            raise HTTPException(422, "unknown_commission_type")
        totals = await db.execute(select(
            ReferralCommission.kind, func.count(), func.sum(ReferralCommission.base_amount_rub),
            func.sum(ReferralCommission.amount_rub),
        ).where(ReferralCommission.referrer_partner_id == partner.id).group_by(ReferralCommission.kind))
        data["totals"] = {
            kind: {"events": count, "base": f"{base:.2f}", "amount": f"{amount:.2f}"}
            for kind, count, base, amount in totals if kind in kinds_allowed
        }
        data["type"] = selected
        if selected:
            query = query.where(ReferralCommission.kind == selected)
        commissions, total = await _page_items(
            db, query.order_by(ReferralCommission.created_at.desc(), ReferralCommission.id.desc()), page,
        )
        bot_url = telegram_bot_url()
        kinds = {
            "api_topup": "Пополнение API",
            "api_topup_refund": "Корректировка пополнения API",
            "development_order": "Заказ на разработку",
        }
        data.update({
            "code": profile.code, "link": f"{bot_url}?start=ref_{quote(profile.code, safe='')}" if bot_url else "",
            "webLink": share_link(profile.code, enabled=await web_referrals_enabled(db)),
            "invited": stats["invited"], "earned": _money(stats["balance_rub"]),
            "topupRate": rate_percent(API_TOPUP_RATE), "developmentRate": rate_percent(DEVELOPMENT_ORDER_RATE),
            "page": page, "pageSize": _PAGE_SIZE, "total": total,
            "rows": [{
                "id": row.id, "createdAt": row.created_at.isoformat(),
                "kindCode": row.kind,
                "kind": kinds.get(row.kind, "Корректировка" if row.amount_rub < 0 else "Вознаграждение"),
                "base": _workspace_money(row.base_amount_rub), "rate": rate_percent(row.rate),
                "amount": _workspace_money(row.amount_rub), "adjustment": row.amount_rub < 0,
            } for row in commissions],
        })
    elif section in {"keys", "settings", "credits", "invoices"}:
        from app.dashboard.web import _csrf_for_session

        data["csrf"] = _csrf_for_session(session_id, get_settings().telegram_bot_token or "")
        data["notice"] = request.query_params.get("notice", "")[:40]
        if section == "keys":
            keys = (await db.execute(
                select(ApiKey).where(ApiKey.partner_id == partner.id)
                .order_by(ApiKey.created_at.desc()).limit(200)
            )).scalars().all()
            data["keys"] = [{
                "id": key.id, "name": key.name, "prefix": key.key_prefix,
                "active": key.is_active, "createdAt": key.created_at.isoformat(),
                "webhookUrl": key.webhook_url or "",
            } for key in keys]
        elif section == "settings":
            from app.accounts.models import PartnerIdentity
            from app.dashboard.github_login import available as github_available
            from app.dashboard.yandex import configuration_errors, configured

            linked = (await db.execute(select(PartnerIdentity.id).where(
                PartnerIdentity.partner_id == partner.id, PartnerIdentity.provider == "yandex",
            ))).scalar_one_or_none() is not None if configured() else False
            github_ready = github_available()
            github_linked = github_ready and await db.scalar(select(PartnerIdentity.id).where(
                PartnerIdentity.partner_id == partner.id, PartnerIdentity.provider == "github",
            )) is not None
            data.update({
                "company": partner.company_name, "project": partner.project_name,
                "partnerId": partner.id, "telegramId": partner.telegram_id,
                "paymentEmail": partner.payment_email or "", "yandexLinked": linked,
                "yandexAvailable": bool(configured() and not configuration_errors()),
                "githubAvailable": github_ready, "githubLinked": github_linked,
            })
        elif section == "credits":
            from app.payments.methods import available_methods

            methods = available_methods()
            default = get_settings().payment_provider
            latest = (await db.execute(
                select(PaymentInvoice).where(PaymentInvoice.partner_id == partner.id)
                .order_by(PaymentInvoice.created_at.desc(), PaymentInvoice.id.desc()).limit(5)
            )).scalars().all()
            data.update({
                "creditLimit": _money(partner.credit_limit_rub),
                "availableBalance": _money(partner.available_balance_rub),
                "paymentEmail": partner.payment_email or "",
                "methods": [{"id": method, "label": payment_method_label(method, language)} for method in methods],
                "defaultMethod": default if default in methods else next(iter(methods), ""),
                "idempotencyKey": secrets.token_urlsafe(24),
                "rows": [_workspace_invoice(invoice, language) for invoice in latest],
            })
        else:
            status = request.query_params.get("status", "")
            query = select(PaymentInvoice).where(PaymentInvoice.partner_id == partner.id)
            if status in {"creating", "active", "paid", "credited", "expired", "refunded", "cancelled"}:
                query = query.where(PaymentInvoice.status == status)
            else:
                status = ""
            invoices, total = await _page_items(
                db, query.order_by(PaymentInvoice.created_at.desc(), PaymentInvoice.id.desc()), page,
            )
            data.update({
                "status": status, "total": total, "page": page, "pageSize": _PAGE_SIZE,
                "rows": [_workspace_invoice(invoice, language) for invoice in invoices],
            })
    elif section == "models":
        from app.dashboard.portal_ui import catalog_tariffs

        tariff_rows, search = await _catalog_rows(request, db, partner)
        data.update({
            "models": await catalog_tariffs(
                db, tariff_rows, minimum_margin=partner.minimum_gross_margin, partner_id=partner.id,
            ),
            "search": search,
        })
    elif section == "logs":
        status = request.query_params.get("status", "")
        model = request.query_params.get("model", "")[:80]
        query = select(Generation).where(Generation.partner_id == partner.id)
        if status in {"queued", "submitting", "processing", "completed", "failed", "cancelled"}:
            query = query.where(Generation.status == status)
        else:
            status = ""
        if model:
            query = query.where(Generation.model_slug == model)
        rows, total = await _page_items(db, query.order_by(Generation.created_at.desc(), Generation.id.desc()), page)
        selected_id = request.query_params.get("generation", "")[:40]
        selected = None
        if selected_id:
            selected = (await db.execute(select(Generation).where(
                Generation.id == selected_id, Generation.partner_id == partner.id,
            ))).scalar_one_or_none()
        data.update({
            "rows": [_workspace_generation(gen) for gen in rows], "total": total,
            "page": page, "pageSize": _PAGE_SIZE, "status": status, "model": model,
            "detail": _workspace_generation(selected, detail=True) if selected else None,
        })
    else:
        operation = request.query_params.get("type", "")[:64]
        query = select(LedgerEntry).where(LedgerEntry.partner_id == partner.id)
        if operation:
            query = query.where(LedgerEntry.operation_type == operation)
        rows, total = await _page_items(db, query.order_by(LedgerEntry.created_at.desc(), LedgerEntry.id.desc()), page)
        data.update({
            "rows": [{"id": row.id, "createdAt": row.created_at.isoformat(), "type": row.operation_type,
                      "amount": _workspace_money(row.amount_rub), "balance": _workspace_money(row.balance_after_rub)}
                     for row in rows],
            "total": total, "page": page, "pageSize": _PAGE_SIZE, "operation": operation,
        })
    return JSONResponse(data, headers=headers)


async def render_portal(request: Request, db: DbSession, partner: Partner, session_id: str) -> HTMLResponse:
    """Render a real, data-backed page, querying only the selected section."""
    from app.dashboard.account_locale import COOKIE as locale_cookie
    from app.dashboard.account_locale import account_locale
    from app.dashboard.portal_ui import (
        activity_view,
        credits_view,
        invoices_view,
        keys_view,
        ledger_view,
        logs_view,
        models_view,
        overview_view,
        page_html,
        referrals_view,
        settings_view,
    )
    from app.dashboard.web import _csrf_for_session

    language = account_locale(request)

    def preserve_language(response):
        if request.query_params.get("lang") in {"en", "ru"}:
            response.set_cookie(
                locale_cookie, language, max_age=31536000, secure=True, httponly=True, samesite="lax", path="/",
            )
        return response

    section = request.query_params.get("section", "overview")
    if section not in _ALLOWED_SECTIONS:
        section = "overview"
    from app.dashboard.react_ui import REACT_WORKSPACE_SECTIONS, available

    if section in REACT_WORKSPACE_SECTIONS and available() and request.query_params.get("ui") != "classic":
        from app.dashboard.web import _HEADERS

        params = {"section": section}
        if language == "en":
            params["lang"] = language
        params.update({key: request.query_params[key][:80]
                       for key in ("days", "page", "status", "model", "generation", "type", "q",
                                   "notice", "generation_id")
                       if key in request.query_params})
        target = "/cabinet-ui/?" + urlencode(params)
        return preserve_language(RedirectResponse(target, status_code=303, headers=_HEADERS))
    csrf = _csrf_for_session(session_id, get_settings().telegram_bot_token or "")
    current_page = _int_value(request.query_params.get("page"), default=1, minimum=1, maximum=100000)
    notice = request.query_params.get("notice", "")[:40]
    period = _period(request)
    from app.broadcasts.web import render_dashboard_popup, render_inbox, unread_count

    if section == "notifications":
        body = await render_inbox(db, partner, csrf, current_page)
    elif section == "playground":
        from app.dashboard.playground_ui import playground_view

        body = playground_view(csrf, model=request.query_params.get("model", "")[:80], language=language)
    elif section == "referrals":
        from app.referrals.models import ReferralCommission
        from app.referrals.service import get_or_create_profile, referral_stats

        profile = await get_or_create_profile(db, partner.id)
        stats = await referral_stats(db, partner.id)
        query = (
            select(ReferralCommission)
            .where(ReferralCommission.referrer_partner_id == partner.id)
            .order_by(ReferralCommission.created_at.desc(), ReferralCommission.id.desc())
        )
        commissions, total = await _page_items(db, query, current_page)
        from app.referrals.web_switch import web_referrals_enabled

        body = referrals_view(
            profile.code, stats, commissions, total, current_page, web_enabled=await web_referrals_enabled(db),
        )
    elif section == "overview":
        usage = await _usage(db, partner.id, 30)
        recent = (
            await db.execute(
                select(Generation).where(Generation.partner_id == partner.id)
                .order_by(Generation.created_at.desc()).limit(7)
            )
        ).scalars().all()
        active_keys = (
            await db.execute(
                select(func.count()).select_from(ApiKey)
                .where(ApiKey.partner_id == partner.id, ApiKey.is_active.is_(True))
            )
        ).scalar_one()
        recent_keys = (
            await db.execute(
                select(ApiKey).where(ApiKey.partner_id == partner.id)
                .order_by(ApiKey.created_at.desc()).limit(5)
            )
        ).scalars().all()
        body = overview_view(partner, usage, recent, active_keys, recent_keys, language=language)
        body += await render_dashboard_popup(db, partner.id, csrf)
    elif section == "activity":
        usage = await _usage(db, partner.id, period)
        body = activity_view(usage, language=language)
    elif section == "logs":
        query = (
            select(Generation).where(Generation.partner_id == partner.id)
            .order_by(Generation.created_at.desc())
        )
        selected_status = request.query_params.get("status", "")
        selected_model = request.query_params.get("model", "")[:80]
        if selected_status in {"queued", "submitting", "processing", "completed", "failed", "cancelled"}:
            query = query.where(Generation.status == selected_status)
        else:
            selected_status = ""
        if selected_model:
            query = query.where(Generation.model_slug == selected_model)
        generations, total = await _page_items(db, query, current_page)
        selected_id = request.query_params.get("generation", "")[:40]
        detail = None
        if selected_id:
            detail = (
                await db.execute(
                    select(Generation).where(Generation.id == selected_id, Generation.partner_id == partner.id)
                )
            ).scalar_one_or_none()
        body = logs_view(
            generations, total, current_page, selected_status, selected_model, detail, language=language,
        )
    elif section == "integration":
        from app.api.model_integration import documented_models, model_download, render_model_selection

        rows = await documented_models(db, partner.id)
        slug = request.query_params.get("model", "")[:80]
        output = request.query_params.get("format", "")
        base_url = get_settings().public_api_base_url.rstrip("/")
        if output:
            return await model_download(rows, slug, base_url, output)
        if slug and not any(row.slug == slug for row in rows):
            raise HTTPException(404, "model_not_available")
        if available() and request.query_params.get("ui") != "classic":
            target = "/cabinet-ui/" + ("?" + urlencode({"model": slug}) if slug else "")
            from app.dashboard.web import _HEADERS

            return RedirectResponse(target, status_code=303, headers=_HEADERS)
        body = '<section class="surface">' + render_model_selection(
            rows, base_url, "/cabinet?section=integration", slug,
        ) + "</section>"
    elif section == "models":
        tariff_rows, search = await _catalog_rows(request, db, partner)
        body = await models_view(
            db, tariff_rows, search, minimum_margin=partner.minimum_gross_margin, partner_id=partner.id,
        )
    elif section == "keys":
        keys = (
            await db.execute(
                select(ApiKey).where(ApiKey.partner_id == partner.id)
                .order_by(ApiKey.created_at.desc()).limit(200)
            )
        ).scalars().all()
        body = keys_view(keys, csrf, language=language)
    elif section == "credits":
        latest = (
            await db.execute(
                select(PaymentInvoice).where(PaymentInvoice.partner_id == partner.id)
                .order_by(PaymentInvoice.created_at.desc()).limit(5)
            )
        ).scalars().all()
        body = credits_view(partner, latest, csrf, secrets.token_urlsafe(24), language=language)
    elif section == "invoices":
        query = select(PaymentInvoice).where(PaymentInvoice.partner_id == partner.id)
        selected_status = request.query_params.get("status", "")
        if selected_status in {"creating", "active", "paid", "credited", "expired", "refunded", "cancelled"}:
            query = query.where(PaymentInvoice.status == selected_status)
        else:
            selected_status = ""
        query = query.order_by(PaymentInvoice.created_at.desc())
        invoices, total = await _page_items(db, query, current_page)
        body = invoices_view(invoices, total, current_page, selected_status, csrf, language=language)
    elif section == "ledger":
        query = select(LedgerEntry).where(LedgerEntry.partner_id == partner.id)
        selected_type = request.query_params.get("type", "")[:64]
        if selected_type:
            query = query.where(LedgerEntry.operation_type == selected_type)
        query = query.order_by(LedgerEntry.created_at.desc())
        entries, total = await _page_items(db, query, current_page)
        body = ledger_view(entries, total, current_page, selected_type)
    else:
        from app.accounts.models import PartnerIdentity
        from app.dashboard.yandex import configured

        linked = False
        if configured():
            linked = (await db.execute(select(PartnerIdentity.id).where(
                PartnerIdentity.partner_id == partner.id, PartnerIdentity.provider == "yandex",
            ))).scalar_one_or_none() is not None
        from app.dashboard.github_login import available as github_available

        github_ready = github_available()
        github_linked = github_ready and await db.scalar(select(PartnerIdentity.id).where(
            PartnerIdentity.partner_id == partner.id, PartnerIdentity.provider == "github",
        )) is not None
        body = settings_view(
            partner, csrf, yandex_linked=linked, github_available=github_ready, github_linked=github_linked,
            language=language,
        )
    return preserve_language(page_html(
        partner, section, body, csrf, notice=notice, unread_count=await unread_count(db, partner.id),
        language=language,
    ))


@router.post("/cabinet/action", include_in_schema=False)
async def portal_action(
    request: Request,
    db: DbSession,
    action: str = Form(...),
    csrf: str = Form(...),
    key_id: str = Form(""),
    name: str = Form(""),
    webhook_url: str = Form(""),
    webhook_secret: str = Form(""),
    requested_rub: str = Form(""),
    idempotency_key: str = Form(""),
    buyer_email: str = Form(""),
    payment_method: str = Form(""),
    payment_id: str = Form(""),
) -> Response:
    from app.dashboard.account_locale import account_locale
    from app.dashboard.portal_ui import secret_page
    from app.dashboard.web import _HEADERS

    partner, session_id = await _signed_in(request, db)
    _check_write(request, session_id, csrf)
    if action == "create_key":
        from app.dashboard.router import create_new_api_key
        from app.dashboard.schemas_extended import ApiKeyCreate

        try:
            payload = ApiKeyCreate(name=name.strip())
        except ValidationError as exc:
            raise HTTPException(422, "invalid_api_key_name") from exc
        result = await create_new_api_key(payload, db, partner)
        if request.headers.get("accept") == "application/json":
            return JSONResponse({"apiKey": result.api_key}, headers={**_HEADERS, "Vary": "Cookie, Accept"})
        return secret_page(partner, csrf, result.api_key, language=account_locale(request))
    if action == "revoke_key":
        from app.dashboard.router import deactivate_api_key

        await deactivate_api_key(key_id, db, partner)
        destination = "keys"
    elif action == "set_webhook":
        from app.dashboard.router import update_api_key_webhook
        from app.dashboard.schemas_extended import ApiKeyWebhookUpdate

        try:
            payload = ApiKeyWebhookUpdate(
                webhook_url=webhook_url.strip() or None,
                webhook_secret=webhook_secret or None,
            )
        except ValidationError as exc:
            raise HTTPException(422, "invalid_webhook_configuration") from exc
        await update_api_key_webhook(key_id, payload, db, partner)
        destination = "keys"
    elif action == "update_email":
        from app.payments.schemas import normalize_buyer_email

        if not buyer_email.strip():
            partner.payment_email = None
        else:
            try:
                partner.payment_email = normalize_buyer_email(buyer_email)
            except ValueError as exc:
                raise HTTPException(422, "invalid_payment_email") from exc
        await db.flush()
        destination = "settings"
    elif action == "create_invoice":
        from app.payments.router import create_invoice
        from app.payments.schemas import PaymentInvoiceCreate

        try:
            amount = int(requested_rub)
            payload = PaymentInvoiceCreate(
                requested_rub=amount,
                idempotency_key=idempotency_key,
                buyer_email=buyer_email.strip() or None,
                payment_method=payment_method or None,
            )
        except (ValueError, ValidationError) as exc:
            raise HTTPException(422, "invalid_invoice_request") from exc
        try:
            invoice = await create_invoice(payload, db, partner)
        except HTTPException as exc:
            notices = {
                "payment_provider_temporarily_unavailable": "payment_unavailable",
                "payment_provider_not_configured": "payment_unavailable",
                "payment_fx_unavailable": "payment_fx_unavailable",
                "buyer_email_required": "payment_email_required",
                "buyer_email_rejected_by_provider": "payment_email_rejected",
            }
            notice = notices.get(str(exc.detail))
            if notice is None:
                raise
            await db.rollback()
            return RedirectResponse(
                f"/cabinet?section=credits&notice={notice}", status_code=303, headers=_HEADERS,
            )
        checkout_url = _checkout_redirect_url(invoice)
        if checkout_url:
            # Persist the invoice before the browser leaves our origin.
            await db.commit()
            return RedirectResponse(checkout_url, status_code=303, headers=_HEADERS)
        destination = "invoices"
    elif action == "cancel_invoice":
        from app.payments.router import cancel_invoice

        await cancel_invoice(payment_id, db, partner)
        destination = "invoices"
    else:
        raise HTTPException(422, "unknown_cabinet_action")

    return RedirectResponse(
        f"/cabinet?section={destination}&notice=updated",
        status_code=303,
        headers=_HEADERS,
    )


def _csv_safe(value: object) -> str:
    """Neutralize spreadsheet formulas without corrupting numeric values."""
    result = str(value if value is not None else "")
    if result and result[0] in "=+@\t\r\n":
        return "'" + result
    if result.startswith("-") and not result[1:].replace(".", "", 1).isdigit():
        return "'" + result
    return result


@router.get("/cabinet/export/{kind}", include_in_schema=False)
async def portal_export(kind: str, request: Request, db: DbSession) -> Response:
    partner, _ = await _signed_in(request, db)
    writer_buffer = io.StringIO()
    writer = csv.writer(writer_buffer)
    if kind == "logs":
        writer.writerow(("ID", "Date UTC", "Model", "Mode", "Resolution", "Status", "Charged RUB"))
        rows = (
            await db.execute(
                select(Generation).where(Generation.partner_id == partner.id)
                .order_by(Generation.created_at.desc()).limit(_EXPORT_LIMIT)
            )
        ).scalars()
        for item in rows:
            writer.writerow(
                [_csv_safe(x) for x in (
                    item.id, item.created_at, item.model_slug, item.mode, item.resolution,
                    item.status, item.actual_charge_rub,
                )]
            )
    elif kind == "ledger":
        writer.writerow(("Date UTC", "Operation", "Amount RUB", "Balance after RUB"))
        rows = (
            await db.execute(
                select(LedgerEntry).where(LedgerEntry.partner_id == partner.id)
                .order_by(LedgerEntry.created_at.desc()).limit(_EXPORT_LIMIT)
            )
        ).scalars()
        for item in rows:
            writer.writerow(
                [_csv_safe(x) for x in (
                    item.created_at, item.operation_type, item.amount_rub, item.balance_after_rub
                )]
            )
    elif kind == "invoices":
        writer.writerow(("ID", "Date UTC", "Provider", "Status", "Requested RUB", "Credited UTC"))
        rows = (
            await db.execute(
                select(PaymentInvoice).where(PaymentInvoice.partner_id == partner.id)
                .order_by(PaymentInvoice.created_at.desc()).limit(_EXPORT_LIMIT)
            )
        ).scalars()
        for item in rows:
            writer.writerow(
                [_csv_safe(x) for x in (
                    item.id, item.created_at, item.provider, item.status, item.requested_rub, item.credited_at
                )]
            )
    else:
        raise HTTPException(404, "unknown_export")
    return Response(
        content="\ufeff" + writer_buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="neironych-{kind}.csv"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
