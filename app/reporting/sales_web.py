"""Private operator navigation. No outbound actions or client data in query strings."""

from datetime import UTC, datetime, timedelta
from html import escape
from typing import Literal
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Query, Request

from app.api.dependencies import DbSession
from app.broadcasts.web import _admin, _csrf
from app.dashboard.portal_ui import page_html
from app.reporting.sales import Priority, sales_report

router = APIRouter(include_in_schema=False)
LABELS = {
    "no_key": ("Нет ключа", "No key"),
    "no_recorded_attempt": ("Нет записанных попыток", "No recorded attempt"),
    "unverified_completion": ("Нет подтверждения результата", "Unverified result"),
    "attempt_without_success": ("Попытка без успеха", "Attempt without success"),
    "verified_success": ("Успешный запрос", "Verified success"),
    "paid_without_success": ("Пополнение без успеха", "Funded without success"),
    "inactive": ("Давно нет успехов", "No recent success"),
}


@router.get("/cabinet/admin/sales")
async def sales_page(request: Request, db: DbSession, days: int = Query(30, ge=1, le=93),
                     lang: Literal["ru", "en"] = "ru", priority: Priority | None = None,
                     as_of: datetime | None = None, cursor: UUID | None = None):
    admin, session = await _admin(request, db)
    end = as_of or datetime.now(UTC)
    report = await sales_report(db, end - timedelta(days=days), end, end, cursor, 25, priority)

    def t(ru, en):
        return ru if lang == "ru" else en

    def link(label, **options):
        params = dict(days=days, lang=lang, as_of=end.isoformat()) | options
        query = urlencode({k: v for k, v in params.items() if v is not None})
        return f'<a class="button" href="?{escape(query)}">{escape(label)}</a> '

    body = (
        f'<section class="panel"><h1>{t("Активация и расход", "Activation and usage")}</h1>'
        f'<p>{end.date()} UTC · {days} {t("дн.", "days")} · n = {report["registered"]} · '
        f'{report["settled_rub"]} ₽</p>'
        f'{link(t("7 дней", "7 days"), days=7)}{link(t("30 дней", "30 days"), days=30)}'
        f'{link("EN" if lang == "ru" else "RU", lang="en" if lang == "ru" else "ru")}'
        f'<form><input type="hidden" name="lang" value="{lang}">'
        f'<label>{t("Период в днях", "Days")} <input name="days" type="number" min="1" max="93" value="{days}">'
        f'</label><button class="button">{t("Применить", "Apply")}</button></form>'
        f'<p>{link(t("Все", "All"))}'
    )
    for key, title in LABELS.items():
        body += link(f"{t(*title)} · {report['queues'].get(key, 0)}", priority=key)
    body += '</p></section>'
    if not report["items"]:
        body += f'<p role="status">{t("Нет совпадений", "No matches")}</p>'
    for item in report["items"]:
        body += (
            f'<details class="panel"><summary>{t(*LABELS[item["priority"]])} · '
            f'{escape(str(item["partner_id"])[:8])} · {item["settled_rub"]} ₽</summary>'
            f'<p><code>{escape(str(item["partner_id"]))}</code> · {t(*LABELS[item["stage"]])}</p>'
            f'<p>{t("Расход / доля когорты", "Usage / cohort share")} · {item["settled_rub"]} ₽ / '
            f'{item["share_percent"] or "—"}% · {t("Маржа", "Margin")} {item["margin_usdt"] or "—"} USDT</p>'
            f'<p>{t("Пополнения / возвраты", "Deposits / refunds")} · '
            f'{item["gross_credited_rub"]} / {item["refunds_rub"]} ₽</p>'
            f'<p>{t("Без сверки / без снимка", "Unverified / missing snapshot")} · '
            f'{item["unverified"]} / {item["missing_snapshots"]}</p>'
        )
        for field, ru, en in (
            ("created_at", "Регистрация", "Registration"), ("first_api_key_created_at", "Ключ", "Key"),
            ("first_api_success_at", "Первый успех", "First success"),
            ("last_success_at", "Последний успех", "Last success"),
            ("first_paid_api_success_at", "Первый платный успех", "First paid success"),
            ("first_topup_credited_at", "Пополнение", "Deposit"),
            ("repeat_topup_credited_at", "Повтор", "Repeat"),
        ):
            body += f'<p>{t(ru, en)} · {item[field] or "—"}</p>'
        body += '</details>'
    if report["next_cursor"]:
        body += link(t("Далее", "Next"), priority=priority, cursor=report["next_cursor"])
    response = page_html(admin, "sales", body, _csrf(session), language=lang)
    response.headers["Cache-Control"] = "private, no-store"
    return response
