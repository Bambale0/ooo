"""Server-rendered, accessible OpenRouter-style partner control panel.

No templates, API bearer tokens, inline executable scripts or untrusted HTML.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from html import escape
from urllib.parse import quote

from fastapi import HTTPException
from fastapi.responses import HTMLResponse

from app.accounts.models import ApiKey, Partner
from app.billing.models import LedgerEntry
from app.catalog.happywan_pricing import MODEL as HAPPYWAN_MODEL
from app.catalog.happywan_pricing import happywan_rate
from app.catalog.video_edit_pricing import EDIT_MODE, EDIT_MODEL, edit_markup, retail_rate
from app.generations.models import Generation
from app.infrastructure.config import get_settings
from app.infrastructure.urls import docs_href
from app.payments.models import PaymentInvoice

_SECTIONS = (
    ("overview", "Обзор", "▦", "Рабочее пространство"),
    ("playground", "Песочница API", "▷", "Рабочее пространство"),
    ("activity", "Аналитика", "◫", "Использование"),
    ("logs", "Запросы", "≡", "Использование"),
    ("models", "Модели и тарифы", "◇", "Использование"),
    ("integration", "Интеграция моделей", "⌗", "Использование"),
    ("keys", "API-ключи", "⌘", "Управление"),
    ("credits", "Баланс и пополнение", "◉", "Биллинг"),
    ("invoices", "Счета", "▤", "Биллинг"),
    ("ledger", "История операций", "⇄", "Биллинг"),
    ("referrals", "Партнёрская программа", "◇", "Партнёрство"),
    ("notifications", "Уведомления", "◉", "Аккаунт"),
    ("settings", "Настройки", "⚙", "Аккаунт"),
)
_PORTAL_EN = {
    'Обзор': 'Overview',
    'Песочница API': 'API Playground',
    'Аналитика': 'Analytics',
    'Запросы': 'Requests',
    'Модели и тарифы': 'Models and pricing',
    'Интеграция моделей': 'Model integration',
    'API-ключи': 'API keys',
    'Баланс и пополнение': 'Balance and top-up',
    'Счета': 'Invoices',
    'История операций': 'Transaction history',
    'Партнёрская программа': 'Referral program',
    'Уведомления': 'Notifications',
    'Настройки': 'Settings',
    'Рабочее пространство': 'Workspace',
    'Использование': 'Usage',
    'Управление': 'Management',
    'Биллинг': 'Billing',
    'Партнёрство': 'Referrals',
    'Аккаунт': 'Account',
    'Разработчикам': 'Developers',
    'Документация': 'Documentation',
    'Каталог моделей': 'Model catalog',
    'К содержимому': 'Skip to content',
    'Разделы кабинета': 'Dashboard sections',
    'Telegram-поддержка': 'Telegram support',
    'Открыть меню': 'Open menu',
    'Партнёрский кабинет': 'Partner dashboard',
    'Баланс': 'Balance',
    'Пополнить': 'Top up',
    'Тарифы': 'Pricing',
    'Все суммы в ₽': 'All amounts in ₽',
    'Профиль организации': 'Organization profile',
    'Партнёрский аккаунт': 'Partner account',
    'Активен': 'Active',
    'Компания': 'Company',
    'Проект': 'Project',
    'Не подключён': 'Not linked',
    'Платёжные данные': 'Billing details',
    'Адрес для чеков и уведомлений о пополнении.': 'Email address for receipts and top-up notifications.',
    'Email для чеков': 'Receipt email',
    'Сохранить': 'Save',
    'Изменения сохранены': 'Changes saved',
    'Безопасность': 'Security',
    'Выйти из аккаунта': 'Sign out',
}


def _portal_label(value: str, language: str) -> str:
    return _PORTAL_EN.get(value, value) if language == "en" else value


_TITLES = {id_: label for id_, label, _, _ in _SECTIONS}
_STATUS = {
    "active": "Ожидает оплаты",
    "creating": "Создаётся",
    "paid": "Оплачен",
    "paid_waiting_credit": "Ожидает зачисления",
    "credited": "Зачислен",
    "completed": "Завершено",
    "processing": "Выполняется",
    "submitting": "Отправляется",
    "queued": "В очереди",
    "failed": "Ошибка",
    "cancelled": "Отменено",
    "expired": "Истёк",
    "refunded": "Возвращён",
    "partially_refunded": "Частичный возврат",
    "creation_unknown": "Уточняется",
}
_SUCCESS = {"completed", "credited", "paid"}
_ERROR = {"failed", "cancelled", "expired", "refunded"}


def _e(value: object) -> str:
    return escape(str("—" if value is None else value), quote=True)


def _rub(value: Decimal | None) -> str:
    return f"{Decimal(value or 0):,.2f}".replace(",", " ") + " ₽"


def _dt(value: object) -> str:
    if not isinstance(value, datetime):
        return "—"
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.strftime("%d.%m.%Y %H:%M")


def _status(value: str, language: str = "ru", *, display: str | None = None) -> str:
    from app.dashboard.billing_locale import EN_STATUS

    label = display or (EN_STATUS.get(value) if language == "en" else None)
    style = "positive" if value in _SUCCESS else "negative" if value in _ERROR else "neutral"
    return f'<span class="tag tag-{style}">{_e(label or _STATUS.get(value, value))}</span>'


def _table(columns: tuple[str, ...], rows: list[tuple[str, ...]], message: str,
           *, empty_heading: str = "Пока пусто", table_label: str = "Таблица данных") -> str:
    if not rows:
        return (
            f'<div class="empty"><span class="empty-mark">◇</span><strong>{_e(empty_heading)}</strong>'
            f'<p>{_e(message)}</p></div>'
        )
    heads = "".join(f'<th scope="col">{_e(c)}</th>' for c in columns)
    cells = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return (
        f'<div class="responsive-table" role="region" aria-label="{_e(table_label)}" tabindex="0">'
        f'<table><thead><tr>{heads}</tr></thead><tbody>{cells}</tbody></table></div>'
    )


def _pagination(section: str, total: int, current: int, *, extra: str = "", language: str = "ru") -> str:
    english = language == "en"
    total_pages = max(1, (total + 24) // 25)
    if total_pages <= 1:
        summary = f"Total: {total}" if english else f"Всего записей: {total}"
        return f'<p class="pagination-hint">{summary}</p>'
    previous = max(1, current - 1)
    following = min(total_pages, current + 1)
    base = f"/cabinet?section={section}" + extra
    next_label = "Next →" if english else "Вперёд →"
    summary = (f"Page {current} of {total_pages} · Total: {total}" if english
               else f"Страница {current} из {total_pages} · {total} записей")
    return (
        '<div class="pagination">'
        f'<span>{summary}</span>'
        f'<a class="button button-secondary" href="{base}&page={previous}"'
        f' {"aria-disabled=true tabindex=-1" if current <= 1 else ""}>{"← Previous" if english else "← Назад"}</a>'
        f'<a class="button button-secondary" href="{base}&page={following}"'
        f' {"aria-disabled=true tabindex=-1" if current >= total_pages else ""}>{next_label}</a>'
        '</div>'
    )


def _nav(active: str, language: str = "ru") -> str:
    previous_group = ""
    items = []
    for name, label, symbol, group in _SECTIONS:
        if group != previous_group:
            items.append(f'<div class="nav-caption">{_e(_portal_label(group, language))}</div>')
            previous_group = group
        items.append(
            f'<a href="/cabinet?section={name}" class="nav-item {"active" if name == active else ""}"'
            f' {"aria-current=page" if name == active else ""}>'
            f'<span class="nav-symbol" aria-hidden="true">{symbol}</span>{_e(_portal_label(label, language))}</a>'
        )
    items.append(f'<div class="nav-caption">{_portal_label("Разработчикам", language)}</div>')
    items.append(
        f'<a href="{_e(docs_href("?lang=" + language, legacy_path="/guide"))}" class="nav-item">'
        f'<span class="nav-symbol" aria-hidden="true">⌗</span>{_portal_label("Документация", language)} ↗</a>'
    )
    items.append(
        f'<a href="/prices?lang={language}" class="nav-item">'
        f'<span class="nav-symbol" aria-hidden="true">▦</span>{_portal_label("Каталог моделей", language)} ↗</a>'
    )
    return "".join(items)


def page_html(
    partner: Partner,
    active: str,
    body: str,
    csrf: str,
    *,
    notice: str = "",
    unread_count: int = 0,
    language: str = "ru",
    onboarding_available: bool = False,
) -> HTMLResponse:
    title = {"broadcasts": "Рассылки", "web-referrals": "Веб-рефералы"}.get(active, _TITLES.get(active, "Обзор"))
    title = _portal_label(title, language)

    def label(value: str) -> str:
        return _portal_label(value, language)

    settings = get_settings()
    bot = settings.telegram_bot_username or "apineurobrobot"
    info = (
        '<div class="toast-success" role="status">'
        f'<span aria-hidden="true">✓</span> {label("Изменения сохранены")}</div>'
        if notice == "updated"
        else ""
    )
    payment_notices = {
        "payment_unavailable": (
            "Не удалось создать счёт. Проверьте раздел счетов или выберите другой способ оплаты."
        ),
        "payment_fx_unavailable": "Не удалось получить актуальный курс доллара. Повторите попытку позже.",
        "payment_email_required": "Укажите email для чека.",
        "payment_email_rejected": "Платёжный сервис не принял email. Укажите другой адрес.",
    }
    if notice in payment_notices:
        info = f'<div class="toast-error" role="alert">{_e(payment_notices[notice])}</div>'
    admin_link = (
        '<a href="/cabinet/broadcasts" class="nav-item">Рассылки · админ</a>'
        '<a href="/cabinet/admin/web-referrals" class="nav-item">Веб-рефералы · админ</a>'
        if settings.admin_telegram_id and partner.telegram_id == settings.admin_telegram_id else ""
    )
    if admin_link and settings.founder_sales_enabled:
        admin_link += f'<a href="/cabinet/admin/sales?lang={language}" class="nav-item">Sales · admin</a>'
    onboarding_link = ""
    if onboarding_available:
        from app.onboarding.navigation import cabinet_path
        from app.onboarding.navigation import label as onboarding_label

        onboarding_link = (
            f'<a class="nav-item" href="{_e(cabinet_path(language))}">'
            f'{_e(onboarding_label("title", language))}</a>'
        )
    notification_label = label("Уведомления") + (f" ({unread_count})" if unread_count else "")
    other_locale = "ru" if language == "en" else "en"
    other_label = "Русский" if language == "en" else "English"
    docs_url = _e(docs_href("?lang=" + language, legacy_path="/guide"))
    html = (
        f'<!doctype html><html lang="{language}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="dark">'
        f'<title>{_e(title)} — Нейроныч API</title>'
        '<meta name="robots" content="noindex,nofollow">'
        '<link rel="icon" href="/ui/logo-mark.svg" type="image/svg+xml">'
        '<link rel="stylesheet" href="/ui/portal.css?v=5">'
        '<link rel="stylesheet" href="/ui/cult.css?v=1">'
        '<script src="/ui/portal.js?v=2" defer></script></head>'
        '<body class="portal-body">'
        f'<a class="skip-link" href="#content">{label("К содержимому")}</a>'
        '<div class="portal-shell">'
        '<aside class="portal-sidebar" id="portal-sidebar">'
        '<a class="portal-brand" href="/cabinet"><span class="brand-symbol">'
        '<img src="/ui/logo-mark.svg" width="34" height="34" alt=""></span>'
        '<span>нейроныч<small>API CONTROL PLANE</small></span></a>'
        '<div class="workspace-chip"><span class="workspace-icon">N</span><span>'
        f'<strong>{_e(partner.project_name)}</strong><small>{label("Рабочее пространство")}</small></span>'
        '<span class="workspace-chevron">⌄</span></div>'
        f'<nav class="sidebar-nav" aria-label="{label("Разделы кабинета")}">'
        f'{_nav(active, language)}{onboarding_link}{admin_link}</nav>'
        '<div class="sidebar-bottom"><span class="online-dot"></span> API PLATFORM · ONLINE'
        f'<a href="https://t.me/{_e(bot)}" target="_blank" rel="noopener noreferrer">'
        f'{label("Telegram-поддержка")} ↗</a></div></aside>'
        '<div class="portal-main">'
        '<header class="portal-topbar">'
        '<div class="topbar-leading"><button id="menu-toggle" class="icon-button mobile-menu"'
        ' type="button" aria-controls="portal-sidebar" aria-expanded="false"'
        f' aria-label="{label("Открыть меню")}">☰</button>'
        f'<span class="breadcrumb-root">{label("Партнёрский кабинет")}</span>'
        f'<span class="breadcrumb-divider">/</span><span class="breadcrumb-active">{_e(title)}</span></div>'
        '<div class="topbar-actions">'
        f'<a href="/cabinet?section={_e(active)}&amp;ui=classic&amp;lang={other_locale}"'
        f' lang="{other_locale}">{other_label}</a>'
        '<a class="button button-secondary" href="/cabinet?section=notifications" '
        f'aria-label="{_e(notification_label)}">'
        f'🔔{f" {unread_count}" if unread_count else ""}</a>'
        f'<a class="button button-secondary topbar-docs" href="{docs_url}">'
        f'{label("Документация")} ↗</a>'
        f'<span class="topbar-balance"><span>{label("Баланс")}</span>'
        f'<strong>{_e(_rub(partner.balance_rub))}</strong></span>'
        f'<a class="button button-primary topup-button" href="/cabinet?section=credits">+ {label("Пополнить")}</a>'
        f'<span class="avatar" aria-label="{_e(partner.company_name)}">N</span></div></header>'
        f'<main id="content" class="portal-content">{info}{body}</main>'
        '<footer class="portal-footer"><span>© Нейроныч · API Platform</span>'
        f'<a href="{_e(docs_href())}">{label("Документация")}</a><a href="/prices">{label("Тарифы")}</a>'
        f'<span>{label("Все суммы в ₽")}</span></footer></div></div>'
        '<div id="menu-backdrop" class="menu-backdrop" hidden></div>'
        '</body></html>'
    )
    return HTMLResponse(
        html,
        headers={
            "Cache-Control": "private, no-store, max-age=0",
            "Pragma": "no-cache",
            "Referrer-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _heading(eyebrow: str, title: str, description: str = "", action: str = "") -> str:
    return (
        '<div class="page-heading"><div>'
        f'<p class="eyebrow">{_e(eyebrow)}</p><h1>{_e(title)}</h1>'
        f'<p class="page-description">{_e(description)}</p></div>{action}</div>'
    )


def _stats(cards: list[tuple[str, str, str]]) -> str:
    result = []
    for label, value, hint in cards:
        result.append(
            f'<div class="metric-card"><span class="metric-label">{_e(label)}</span>'
            f'<strong class="metric-value">{_e(value)}</strong><small>{_e(hint)}</small></div>'
        )
    return '<div class="metric-grid">' + "".join(result) + "</div>"


_EN_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _usage_count(value: int, language: str) -> str:
    return f"{value:,}" if language == "en" else str(value)


def _usage_day(value: date, *, include_year: bool = False) -> str:
    base = f"{value.day} {_EN_MONTHS[value.month - 1]}"
    return f"{base} {value.year}" if include_year else base


def _usage_datetime(value: object, language: str) -> str:
    if language != "en" or not isinstance(value, datetime):
        return _dt(value)
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return f"{_usage_day(aware.date(), include_year=True)}, {aware:%H:%M}"


def _bars(daily: list[tuple[str, int, Decimal]], *, metric: str, language: str = "ru") -> str:
    english = language == "en"
    dates = [datetime.now(UTC).date() - timedelta(days=offset) for offset in range(13, -1, -1)]
    records = {day: (number, amount) for day, number, amount in daily}
    amounts = [
        Decimal(records.get(day.isoformat(), (0, Decimal("0")))[0 if metric == "requests" else 1])
        for day in dates
    ]
    peak = max(amounts, default=Decimal("0")) or Decimal("1")
    elements = []
    for day, amount in zip(dates, amounts, strict=True):
        percent = max(Decimal("2"), (amount / peak) * 100)
        label = _usage_count(int(amount), language) if metric == "requests" else _rub(amount)
        stamp = _usage_day(day, include_year=True) if english else day.isoformat()
        tick = _usage_day(day) if english else day.strftime("%d.%m")
        elements.append(
            f'<div class="chart-column" title="{_e(stamp)}: {_e(label)}">'
            f'<span class="chart-bar" style="height:{percent:.1f}%"></span>'
            f'<span class="chart-tick">{_e(tick)}</span></div>'
        )
    chart_label = (
        "Requests by day, last 14 days" if metric == "requests" else "Actual charges by day, last 14 days"
    ) if english else "Активность за последние 14 дней"
    return (
        f'<div class="chart" role="img" aria-label="{chart_label}">'
        + "".join(elements) + "</div>"
    )


_REQUEST_STATUS_EN = {
    "queued": "Queued", "submitting": "Submitting", "processing": "Processing",
    "completed": "Completed", "failed": "Failed", "cancelled": "Cancelled", "timeout": "Timed out",
}


def _request_status_label(value: str, language: str) -> str | None:
    return _REQUEST_STATUS_EN.get(value) if language == "en" else None


def _generation_rows(
    gens: list[Generation], *, details: bool = True, language: str = "ru", localize_dates: bool = False,
) -> list[tuple[str, ...]]:
    result = []
    locale_suffix = "&amp;lang=en" if language == "en" else ""
    for gen in gens:
        identifier = (
            f'<a href="/cabinet?section=logs&generation={quote(gen.id)}{locale_suffix}" class="mono-link">'
            f'{_e(gen.id[:8])}…</a>'
            if details
            else f'<code>{_e(gen.id[:8])}</code>'
        )
        result.append((
            identifier,
            f'<span class="model-name">{_e(gen.model_slug)}</span>',
            _status(gen.status, display=_request_status_label(gen.status, language)),
            _e(_rub(gen.actual_charge_rub)) if gen.actual_charge_rub is not None else "—",
            _e(_usage_datetime(gen.created_at, language) if localize_dates else _dt(gen.created_at)),
        ))
    return result


_USAGE_EN = {
    'РАБОЧЕЕ ПРОСТРАНСТВО / OVERVIEW': 'WORKSPACE / OVERVIEW',
    'Обзор использования': 'API overview',
    'Контролируйте запросы, расходы и доступ к API в одном месте.': (
        'Track requests, spending, and API access in one place.'
    ),
    '+ Создать API-ключ': '+ Create an API key',
    'Доступный баланс': 'Available balance',
    'С учётом кредитного лимита': 'Includes credit limit',
    'Расход за 30 дней': '30-day spend',
    'Фактические списания': 'Actual charges',
    'Запросов за 30 дней': 'Requests in the last 30 days',
    'Успешно': 'Successful',
    'Активных API-ключей': 'Active API keys',
    'Управление доступом': 'Manage access',
    'Динамика запросов': 'Request volume',
    'Последние 14 дней': 'Last 14 days',
    'Подробная аналитика ↗': 'Analytics ↗',
    'Последние запросы': 'Recent requests',
    'Состояние задач и реальные списания': 'Request status and actual charges',
    'Все запросы ↗': 'All requests ↗',
    'ID запроса': 'Request ID',
    'Модель': 'Model',
    'Статус': 'Status',
    'Списано': 'Charged',
    'Дата UTC': 'Date (UTC)',
    'Запросы появятся после первой генерации.': 'Requests appear after your first generation.',
    'API-ключи': 'API keys',
    'Последние ключи вашего проекта': 'Recent keys for your project',
    'Управление ключами ↗': 'Manage keys ↗',
    'Название': 'Name',
    'Префикс': 'Prefix',
    'У вас пока нет API-ключей.': 'No API keys yet.',
    'УСЛУГИ / ANALYTICS': 'USAGE / ANALYTICS',
    'Аналитика': 'Analytics',
    'Траты и объём API-запросов по моделям, за выбранный период.': (
        'API requests and spending by model for the selected period.'
    ),
    'Период': 'Period',
    'Запросов': 'Requests',
    'Рублёвый биллинг': 'Billed in RUB',
    'Успешных': 'Successful',
    'Завершено без ошибки': 'Completed without error',
    'Неуспешных': 'Unsuccessful',
    'Ошибки и отмены': 'Errors and cancellations',
    'Объём запросов': 'Request volume',
    'По дням · 14 последних дней': 'By day · last 14 days',
    'Расходы': 'Spend',
    'Фактические списания, ₽': 'Actual charges, ₽',
    'Использование по моделям': 'Usage by model',
    'Модели с наибольшими расходами': 'Models with the highest spend',
    'Экспорт CSV ↧': 'Export CSV ↧',
    'Расход': 'Spend',
    'Данных за этот период пока нет.': 'No data for this period.',
}


def overview_view(
    partner: Partner, usage: dict, recent: list[Generation], keys_count: int, recent_keys: list[ApiKey],
    *, language: str = "ru",
) -> str:
    english = language == "en"
    locale_suffix = "&amp;lang=en" if english else ""

    def label(value: str) -> str:
        return _USAGE_EN.get(value, value) if english else value

    key_action = label("+ Создать API-ключ")
    success_hint = f'{label("Успешно")}: {_usage_count(usage["completed"], language)}'
    title = _heading(
        label("РАБОЧЕЕ ПРОСТРАНСТВО / OVERVIEW"),
        label("Обзор использования"),
        label("Контролируйте запросы, расходы и доступ к API в одном месте."),
        f'<a class="button button-primary" href="/cabinet?section=keys{locale_suffix}">{key_action}</a>',
    )
    cards = _stats([
        (label("Доступный баланс"), _rub(partner.available_balance_rub), label("С учётом кредитного лимита")),
        (label("Расход за 30 дней"), _rub(usage["spent"]), label("Фактические списания")),
        (label("Запросов за 30 дней"), _usage_count(usage["requests"], language), success_hint),
        (label("Активных API-ключей"), _usage_count(keys_count, language), label("Управление доступом")),
    ])
    chart = (
        '<section class="surface chart-surface"><div class="section-top">'
        f'<div><h2>{label("Динамика запросов")}</h2><p>{label("Последние 14 дней")}</p></div>'
        f'<a href="/cabinet?section=activity{locale_suffix}" class="text-link">'
        f'{label("Подробная аналитика ↗")}</a></div>'
        + _bars(usage["daily"], metric="requests", language=language) + "</section>"
    )
    log_rows = _generation_rows(recent, language=language, localize_dates=True)
    recent_html = (
        f'<section class="surface"><div class="section-top"><div><h2>{label("Последние запросы")}</h2>'
        f'<p>{label("Состояние задач и реальные списания")}</p></div>'
        f'<a class="text-link" href="/cabinet?section=logs{locale_suffix}">{label("Все запросы ↗")}</a></div>'
        + _table(
            (label("ID запроса"), label("Модель"), label("Статус"), label("Списано"), label("Дата UTC")),
            log_rows, label("Запросы появятся после первой генерации."),
            empty_heading="No requests yet" if english else "Пока пусто",
            table_label=label("Последние запросы") if english else "Таблица данных",
        )
        + "</section>"
    )
    key_rows = [
        (
            f'<strong>{_e(key.name)}</strong>',
            f'<code>{_e(key.key_prefix)}••••</code>',
            _key_status(key.is_active, language),
        )
        for key in recent_keys
    ]
    keys_html = (
        f'<section class="surface"><div class="section-top"><div><h2>{label("API-ключи")}</h2>'
        f'<p>{label("Последние ключи вашего проекта")}</p></div>'
        f'<a class="text-link" href="/cabinet?section=keys{locale_suffix}">{label("Управление ключами ↗")}</a></div>'
        + _table(
            (label("Название"), label("Префикс"), label("Статус")), key_rows, label("У вас пока нет API-ключей."),
            empty_heading="No keys yet" if english else "Пока пусто",
            table_label=label("API-ключи") if english else "Таблица данных",
        )
        + "</section>"
    )
    return title + cards + chart + recent_html + keys_html


def activity_view(usage: dict, *, language: str = "ru") -> str:
    english = language == "en"
    locale_suffix = "&amp;lang=en" if english else ""

    def label(value: str) -> str:
        return _USAGE_EN.get(value, value) if english else value

    period = usage["days"]
    days_links = "".join(
        f'<a class="period-tab {"selected" if days == period else ""}"'
        f' href="/cabinet?section=activity&days={days}{locale_suffix}"'
        f'{" aria-current=page" if english and days == period else ""}>'
        f'{days} {"days" if english else "дней"}</a>' for days in (7, 30, 90)
    )
    title = _heading(
        label("УСЛУГИ / ANALYTICS"), label("Аналитика"),
        label("Траты и объём API-запросов по моделям, за выбранный период."),
        f'<div class="period-tabs" aria-label="{label("Период")}">{days_links}</div>',
    )
    period_hint = f"Last {period} days" if english else f"Последние {period} дней"
    cards = _stats([
        (label("Запросов"), _usage_count(usage["requests"], language), period_hint),
        (label("Списано"), _rub(usage["spent"]), label("Рублёвый биллинг")),
        (label("Успешных"), _usage_count(usage["completed"], language), label("Завершено без ошибки")),
        (label("Неуспешных"), _usage_count(usage["failed"], language), label("Ошибки и отмены")),
    ])
    charts = (
        '<div class="analytics-grid"><section class="surface chart-surface">'
        f'<div class="section-top"><div><h2>{label("Объём запросов")}</h2>'
        f'<p>{label("По дням · 14 последних дней")}</p></div></div>'
        + _bars(usage["daily"], metric="requests", language=language)
        + '</section><section class="surface chart-surface"><div class="section-top">'
        f'<div><h2>{label("Расходы")}</h2><p>{label("Фактические списания, ₽")}</p></div></div>'
        + _bars(usage["daily"], metric="spent", language=language) + "</section></div>"
    )
    rows = [
        (_e(model), _e(_usage_count(count, language)), f'<strong>{_e(_rub(spent))}</strong>')
        for model, count, spent in usage["models"]
    ]
    return (
        title + cards + charts + '<section class="surface"><div class="section-top"><div>'
        f'<h2>{label("Использование по моделям")}</h2><p>{label("Модели с наибольшими расходами")}</p></div>'
        f'<a class="text-link" href="/cabinet/export/logs">{label("Экспорт CSV ↧")}</a></div>'
        + _table(
            (label("Модель"), label("Запросов"), label("Расход")), rows, label("Данных за этот период пока нет."),
            empty_heading="No activity yet" if english else "Пока пусто",
            table_label=label("Использование по моделям") if english else "Таблица данных",
        )
        + "</section>"
    )


_LOGS_EN = {
    'УСЛУГИ / LOGS': 'USAGE / LOGS',
    'Журнал запросов': 'Request history',
    'История генераций с фильтрами и фактической стоимостью.': 'Filter generation history and see actual charges.',
    '↓ Экспорт CSV': '↓ Export CSV',
    'Любой статус': 'Any status',
    'Модель': 'Model',
    'Например, kling...': 'For example, kling...',
    'Статус': 'Status',
    'Применить': 'Apply',
    'Сбросить': 'Clear',
    'Запрос': 'Request',
    'Закрыть ✕': 'Close ✕',
    'Разрешение': 'Resolution',
    'Длительность': 'Duration',
    'с': 's',
    'Списано': 'Charged',
    'Открыть результат в песочнице →': 'Open result in Playground →',
    'Создан': 'Created',
    'Завершён': 'Finished',
    'ID запроса': 'Request ID',
    'Дата UTC': 'Date UTC',
    'Запросов с такими фильтрами нет.': 'No requests match these filters.',
}


def logs_view(
    gens: list[Generation],
    total: int,
    current: int,
    selected_status: str,
    selected_model: str,
    detail: Generation | None,
    *, language: str = "ru",
) -> str:
    english = language == "en"
    locale_suffix = "&amp;lang=en" if english else ""

    def label(value: str) -> str:
        return _LOGS_EN.get(value, value) if english else value

    title = _heading(
        label("УСЛУГИ / LOGS"), label("Журнал запросов"),
        label("История генераций с фильтрами и фактической стоимостью."),
        f'<a class="button button-secondary" href="/cabinet/export/logs">{label("↓ Экспорт CSV")}</a>',
    )
    options = [("", "Любой статус"), ("queued", "В очереди"), ("processing", "В работе"),
               ("completed", "Завершено"), ("failed", "Ошибка"), ("cancelled", "Отменено")]
    select_status = "".join(
        f'<option value="{_e(v)}" {"selected" if v == selected_status else ""}>'
        f'{_e(_request_status_label(v, language) or label(ru))}</option>'
        for v, ru in options
    )
    locale_field = '<input type="hidden" name="lang" value="en">' if english else ""
    filters = (
        '<form class="filterbar" method="get" action="/cabinet">'
        f'<input type="hidden" name="section" value="logs">{locale_field}'
        f'<label>{label("Модель")}<input type="search" name="model" maxlength="80"'
        f' placeholder="{label("Например, kling...")}" value="{_e(selected_model)}"></label>'
        f'<label>{label("Статус")}<select name="status">{select_status}</select></label>'
        f'<button class="button button-secondary" type="submit">{label("Применить")}</button>'
        f'<a class="text-link" href="/cabinet?section=logs{locale_suffix}">{label("Сбросить")}</a></form>'
    )
    detail_html = ""
    if detail is not None:
        prompt = detail.prompt[:1800] if detail.prompt else ""
        detail_status = _status(detail.status, display=_request_status_label(detail.status, language))
        detail_url = f"/cabinet?section=playground&amp;generation_id={_e(detail.id)}{locale_suffix}"
        detail_html = (
            '<section class="surface detail-surface"><div class="section-top"><div>'
            f'<h2>{label("Запрос")} {_e(detail.id)}</h2><p>{_e(detail.model_slug)} · {_e(detail.mode)}</p></div>'
            f'<a class="text-link" href="/cabinet?section=logs{locale_suffix}">{label("Закрыть ✕")}</a></div>'
            '<div class="detail-grid">'
            f'<div><span>{label("Статус")}</span>{detail_status}</div>'
            f'<div><span>{label("Разрешение")}</span><strong>{_e(detail.resolution)}</strong></div>'
            f'<div><span>{label("Длительность")}</span>'
            f'<strong>{_e(detail.duration_seconds)} {label("с")}</strong></div>'
            f'<div><span>{label("Списано")}</span><strong>{_e(_rub(detail.actual_charge_rub))}</strong></div></div>'
            f'<a class="button button-secondary" href="{detail_url}">'
            f'{label("Открыть результат в песочнице →")}</a>'
            f'<h3>{label("Запрос")}</h3>'
            f'<pre class="prompt-preview">{_e(prompt)}</pre>'
            f'<p class="small-muted">{label("Создан")}: {_e(_dt(detail.created_at))} UTC'
            f' · {label("Завершён")}: {_e(_dt(detail.client_finalized_at))} UTC</p></section>'
        )
    return (
        title + detail_html + '<section class="surface">' + filters
        + _table(
            tuple(map(label, ("ID запроса", "Модель", "Статус", "Списано", "Дата UTC"))),
            _generation_rows(gens, language=language),
            label("Запросов с такими фильтрами нет."),
            empty_heading="No results" if english else "Пока пусто",
            table_label="Request history" if english else "Таблица данных",
        )
        + _pagination(
            "logs", total, current,
            extra=f"&status={quote(selected_status)}&model={quote(selected_model)}" + locale_suffix,
            language=language,
        )
        + "</section>"
    )


async def catalog_tariffs(
    db, tariff_rows: list, *, minimum_margin: Decimal = Decimal(0), partner_id: str | None = None,
) -> list[dict]:
    """Only public retail display values; shared with classic HTML rendering."""
    needs_live_fx = any(
        model.slug == HAPPYWAN_MODEL or (
            not minimum_margin and model.slug == EDIT_MODEL and rate.mode == EDIT_MODE
            and snapshot is None and edit_markup(model.slug) is not None
        )
        for model, rate, snapshot in tariff_rows
    )
    fx = Decimal("1")
    if needs_live_fx:
        from app.billing.fx import current_fx

        try:
            fx = (await current_fx(db))["rate"]
        except HTTPException:
            fx = Decimal("0")
    tariffs = {}
    labels = {
        "default": "Базовый тариф", "input_tokens": "Входные токены",
        "output_tokens": "Выходные токены", "cached_input_tokens": "Входные токены из кэша",
        "cache_write_tokens": "Запись в кэш", "video_input": "С видео на входе",
        "reference_image": "Референсное изображение",
    }
    units = {
        "generation": "за результат", "second": "за секунду",
        "million_tokens": "за млн токенов", "image_reference": "за референс",
    }
    for model, rate, snapshot in tariff_rows:
        if model.slug == HAPPYWAN_MODEL:
            happywan_configured = bool(get_settings().happywan_only_tm_partner_id)
            price = (
                _rub(happywan_rate(rate.provider_cost_usdt, fx))
                if happywan_configured and fx > 0 else "По запросу"
            )
        elif minimum_margin:
            price = _rub(snapshot.price_rub) if snapshot is not None else "По запросу"
        elif snapshot is not None:
            price = _rub(snapshot.price_rub)
        elif model.slug == EDIT_MODEL and rate.mode == EDIT_MODE and edit_markup(model.slug) is not None and fx <= 0:
            price = "По запросу"
        else:
            price = _rub(retail_rate(model.slug, rate, fx))
        label = labels.get(rate.mode, rate.mode)
        if rate.resolution != "default":
            label += f" · {rate.resolution}"
        unit = units.get(rate.billing_unit, rate.billing_unit)
        if rate.mode == "video_input" or model.slug == HAPPYWAN_MODEL:
            unit = "за секунду входа и выхода"
        if rate.mode == "cache_write_tokens" and price == _rub(Decimal("0")):
            price = "Без доплаты"
        _, items = tariffs.setdefault(model.slug, (model, []))
        items.append({"label": label, "price": price, "unit": unit})
    return [
        {"id": model.slug, "name": model.name,
         "category": {"llm": "Текст", "image": "Изображение", "video": "Видео"}.get(model.modality, model.modality),
         "tariffs": items}
        for model, items in tariffs.values()
    ]


async def models_view(
    db, tariff_rows: list, search: str, *, minimum_margin: Decimal = Decimal(0), partner_id: str | None = None,
) -> str:
    title = _heading(
        "КАТАЛОГ / MODELS", "Модели и тарифы",
        "Только модели, доступные вашему аккаунту. Все тарифы показаны в рублях.",
        '<a class="button button-secondary" href="/cabinet?section=integration">'
        'Документация API ↗</a>',
    )
    filters = (
        '<form class="filterbar" action="/cabinet" method="get">'
        '<input type="hidden" name="section" value="models">'
        '<label class="grow">Поиск по модели<input type="search" name="q"'
        f' placeholder="Найти модель..." maxlength="80" value="{_e(search)}"></label>'
        '<button class="button button-secondary" type="submit">Найти</button></form>'
    )
    models = await catalog_tariffs(db, tariff_rows, minimum_margin=minimum_margin, partner_id=partner_id)
    rows = [
        (
            f'<strong class="model-name">{_e(model["name"])}</strong><small class="model-id">{_e(model["id"])}</small>',
            _e(model["category"]),
            '<ul class="model-tariffs">' + "".join(
                f'<li>{_e(item["label"])} — <strong>{_e(item["price"])}</strong> {_e(item["unit"])}</li>'
                for item in model["tariffs"]
            ) + '</ul>',
        )
        for model in models
    ]
    return (
        title + '<section class="surface">' + filters
        + '<p class="table-intro">Цены зависят от режима и настроек запроса. '
        'Фактическое списание отображается в журнале запросов.</p>'
        + _table(("Модель", "Категория", "Тарифы"), rows, "Доступных моделей по запросу не найдено.")
        + "</section>"
    )


_KEYS_EN = {
    'Отключён': 'Disabled',
    'Секрет подписи (новый, необязательно)': 'Signing secret (new, optional)',
    'Не менее 16 символов': 'At least 16 characters',
    'Сохранить': 'Save',
    'Отозвать этот API-ключ? Это действие необратимо.': 'Revoke this API key? This cannot be undone.',
    'Отозвать': 'Revoke',
    'УПРАВЛЕНИЕ / API KEYS': 'MANAGEMENT / API KEYS',
    'API-ключи': 'API keys',
    'Создавайте отдельные ключи для разных интеграций и отзывайте скомпрометированные.': (
        'Create separate keys for integrations and revoke compromised keys.'
    ),
    'Создать новый ключ': 'Create a new key',
    'Полное значение показывается только один раз. Сохраните его в менеджере секретов.': (
        'The full key is shown once. Save it in your secrets manager.'
    ),
    'Название ключа': 'Key name',
    '+ Создать ключ': '+ Create key',
    'Не настроен': 'Not configured',
    'Ваши ключи': 'Your keys',
    'Секреты не хранятся в интерфейсе.': 'Secrets are not stored in the interface.',
    'Название': 'Name',
    'Префикс': 'Prefix',
    'Активность': 'Activity',
    'Действия': 'Actions',
    'Создайте первый API-ключ.': 'Create your first API key.',
    'API-ключ создан': 'API key created',
    'Скопируйте и сохраните ключ сейчас. Повторно его посмотреть нельзя.': (
        'Copy and save the key now. You will not be able to view it again.'
    ),
    'Копировать': 'Copy',
    "Не отправляйте ключ в чаты, не вставляйте в браузерные приложения и не добавляйте в Git.": (
        "Do not share the key in chats, embed it in browser apps, or commit it to Git."
    ),
    'Вернуться к API-ключам →': 'Back to API keys →',
    'Пока пусто': 'No keys yet',
}


def _keys_label(value: str, language: str) -> str:
    return _KEYS_EN.get(value, value) if language == "en" else value


def _key_status(active: bool, language: str) -> str:
    if language != "en":
        return _status("completed" if active else "cancelled")
    if active:
        return '<span class="tag tag-positive">Active</span>'
    return '<span class="tag tag-negative">Disabled</span>'


def _key_count(count: int, language: str) -> str:
    return f"{count} active" if language == "en" else f"{count} активных"


def _key_actions(key: ApiKey, csrf: str, *, language: str = "ru") -> str:
    def label(value: str) -> str:
        return _keys_label(value, language)

    revoke_confirm = _e(label("Отозвать этот API-ключ? Это действие необратимо."))
    if not key.is_active:
        return f'<span class="small-muted">{label("Отключён")}</span>'
    return (
        '<div class="key-actions"><details><summary class="text-link">Webhook</summary>'
        '<form method="post" action="/cabinet/action" class="inline-form">'
        '<input type="hidden" name="action" value="set_webhook">'
        f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
        f'<input type="hidden" name="key_id" value="{_e(key.id)}">'
        '<label>HTTPS webhook URL'
        f'<input type="url" name="webhook_url" value="{_e(key.webhook_url or "")}"'
        ' placeholder="https://example.com/webhook" maxlength="2048"></label>'
        f'<label>{label("Секрет подписи (новый, необязательно)")}'
        '<input type="password" name="webhook_secret" minlength="16" maxlength="4096"'
        f' autocomplete="new-password" placeholder="{label("Не менее 16 символов")}"></label>'
        f'<button class="button button-secondary" type="submit">{label("Сохранить")}</button></form></details>'
        f'<form method="post" action="/cabinet/action" data-confirm="{revoke_confirm}">'
        '<input type="hidden" name="action" value="revoke_key">'
        f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
        f'<input type="hidden" name="key_id" value="{_e(key.id)}">'
        f'<button class="button-link-danger" type="submit">{label("Отозвать")}</button></form></div>'
    )


def keys_view(keys: list[ApiKey], csrf: str, *, language: str = "ru") -> str:
    def label(value: str) -> str:
        return _keys_label(value, language)

    title = _heading(
        label("УПРАВЛЕНИЕ / API KEYS"),
        label("API-ключи"),
        label("Создавайте отдельные ключи для разных интеграций и отзывайте скомпрометированные."),
    )
    form = (
        f'<section class="surface action-surface"><div><h2>{label("Создать новый ключ")}</h2>'
        f'<p>{label("Полное значение показывается только один раз. Сохраните его в менеджере секретов.")}</p></div>'
        '<form method="post" action="/cabinet/action" class="create-key-form">'
        '<input type="hidden" name="action" value="create_key">'
        f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
        f'<label>{label("Название ключа")}<input type="text" name="name" minlength="2" maxlength="120"'
        ' required placeholder="Production backend"></label>'
        f'<button class="button button-primary" type="submit">{label("+ Создать ключ")}</button></form></section>'
    )
    rows = [
        (
            f'<strong>{_e(key.name)}</strong><small class="model-id">{_e(_dt(key.created_at))} UTC</small>',
            f'<code>{_e(key.key_prefix)}••••••</code>',
            _key_status(key.is_active, language),
            _e(key.webhook_url or label("Не настроен")),
            _key_actions(key, csrf, language=language),
        )
        for key in keys
    ]
    return (
        title + form + '<section class="surface"><div class="section-top"><div>'
        f'<h2>{label("Ваши ключи")}</h2><p>{label("Секреты не хранятся в интерфейсе.")}</p></div>'
        f'<span class="counter">{_key_count(sum(bool(key.is_active) for key in keys), language)}</span></div>'
        + _table(tuple(map(label, ("Название", "Префикс", "Активность", "Webhook", "Действия"))),
                 rows, label("Создайте первый API-ключ."), empty_heading=label("Пока пусто"))
        + "</section>"
    )


_BILLING_EN = {
    'Способ оплаты': 'Payment method',
    'БИЛЛИНГ / CREDITS': 'BILLING / CREDITS',
    'Баланс и пополнение': 'Balance and top-up',
    'Без скрытых списаний: история всех операций доступна в кабинете.': 'View all transactions in your dashboard.',
    'Баланс': 'Balance',
    'Доступные средства': 'Available funds',
    'Кредитный лимит': 'Credit limit',
    'Установлен администратором': 'Set by an administrator',
    'Доступно': 'Available',
    'Баланс + кредитный лимит': 'Balance + credit limit',
    'Пополнить баланс': 'Top up balance',
    'Создайте счёт через подключённого платёжного провайдера. ': (
        'Create an invoice with an available payment provider. '
    ),
    'Зачисление выполняется только после подтверждения оплаты.': 'Funds are credited only after payment is confirmed.',
    'Сумма, ₽ ': 'Amount, ₽ ',
    'Email для чека': 'Receipt email',
    'Создать счёт': 'Create invoice',
    'Оплатить': 'Pay',
    'К оплате: ': 'Checkout amount: ',
    'Недавние счета': 'Recent invoices',
    'Обновите страницу для актуального статуса.': 'Refresh to view the current status.',
    'Все счета': 'All invoices',
    'Создан': 'Created',
    'Сумма': 'Amount',
    'Статус': 'Status',
    'Оплата': 'Payment',
    'Счетов пока нет.': 'No invoices yet.',
    'БИЛЛИНГ / INVOICES': 'BILLING / INVOICES',
    'Счета': 'Invoices',
    'История выставления счетов и статусы поступления средств.': 'Track invoices and when funds are credited.',
    'Новый счёт': 'New invoice',
    'Перейти к оплате': 'Go to payment',
    'Отменить этот счёт?': 'Cancel this invoice?',
    'Отменить': 'Cancel',
    'Все': 'All',
    'Фильтровать': 'Filter',
    'Экспорт CSV': 'Export CSV',
    'Счёт': 'Invoice',
    'Провайдер': 'Provider',
    'Действия': 'Actions',
    'Счета ещё не создавались.': 'No invoices created yet.',
}


def credits_view(
    partner: Partner, invoices: list[PaymentInvoice], csrf: str, idempotency: str,
    *, language: str = "ru",
) -> str:
    from app.dashboard.billing_locale import payment_method_label
    from app.payments.methods import available_methods, checkout_label

    def label(value: str) -> str:
        return _BILLING_EN.get(value, value) if language == "en" else value

    choices = available_methods()
    method_select = ""
    if choices:
        default = get_settings().payment_provider
        options = "".join(
            f'<option value="{_e(method)}" {"selected" if method == default else ""}>'
            f'{_e(payment_method_label(method, language))}</option>'
            for method in choices
        )
        method_select = f'<label>{label("Способ оплаты")}<select name="payment_method">{options}</select></label>'
    title = _heading(
        label("БИЛЛИНГ / CREDITS"), label("Баланс и пополнение"),
        label("Без скрытых списаний: история всех операций доступна в кабинете."),
    )
    stats = _stats([
        (label("Баланс"), _rub(partner.balance_rub), label("Доступные средства")),
        (label("Кредитный лимит"), _rub(partner.credit_limit_rub), label("Установлен администратором")),
        (label("Доступно"), _rub(partner.available_balance_rub), label("Баланс + кредитный лимит")),
    ])
    form = (
        f'<section class="surface action-surface"><div><h2>{label("Пополнить баланс")}</h2>'
        f'<p>{label("Создайте счёт через подключённого платёжного провайдера. ")}'
        f'{label("Зачисление выполняется только после подтверждения оплаты.")}</p></div>'
        '<form class="topup-form" method="post" action="/cabinet/action">'
        '<input type="hidden" name="action" value="create_invoice">'
        f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
        f'<input type="hidden" name="idempotency_key" value="{_e(idempotency)}">'
        f'<label>{label("Сумма, ₽ ")}<input type="number" name="requested_rub" min="1000" step="1"'
        ' value="1000" required></label>'
        + method_select
        + f'<label>{label("Email для чека")}<input type="email" name="buyer_email"'
        f' value="{_e(partner.payment_email or "")}" placeholder="email@example.com" autocomplete="email"></label>'
        f'<button type="submit" class="button button-primary">{label("Создать счёт")} →</button>'
        '</form></section>'
    )
    rows = []
    for inv in invoices:
        link = ""
        if inv.invoice_url and inv.invoice_url.startswith("https://"):
            link = (
                f'<a class="text-link" href="{_e(inv.invoice_url)}"'
                f' target="_blank" rel="noopener noreferrer">{label("Оплатить")} ↗</a>'
            )
        rows.append((
            _e(_dt(inv.created_at)),
            f'<strong>{_e(_rub(inv.requested_rub))}</strong>'
            f'<small class="model-id">{label("К оплате: ")}{_e(checkout_label(inv))}</small>',
            _status(inv.status, language),
            link,
        ))
    return (
        title + stats + form + '<section class="surface"><div class="section-top"><div>'
        f'<h2>Недавние счета</h2><p>{label("Обновите страницу для актуального статуса.")}</p></div>'
        f'<a class="text-link" href="/cabinet?section=invoices">{label("Все счета")} ↗</a></div>'
        + _table(tuple(map(label, ("Создан", "Сумма", "Статус", "Оплата"))), rows, label("Счетов пока нет."))
        + "</section>"
    )


def invoices_view(
    items: list[PaymentInvoice], total: int, current: int, selected_status: str, csrf: str,
    *, language: str = "ru",
) -> str:
    from app.dashboard.billing_locale import EN_STATUS, payment_method_label
    from app.payments.methods import checkout_label, invoice_method

    def label(value: str) -> str:
        return _BILLING_EN.get(value, value) if language == "en" else value

    title = _heading(
        label("БИЛЛИНГ / INVOICES"), label("Счета"),
        label("История выставления счетов и статусы поступления средств."),
        f'<a class="button button-primary" href="/cabinet?section=credits">+ {label("Новый счёт")}</a>',
    )
    rows = []
    for inv in items:
        link = ""
        if inv.invoice_url and inv.invoice_url.startswith("https://"):
            link = (
                f'<a class="text-link" target="_blank" rel="noopener noreferrer"'
                f' href="{_e(inv.invoice_url)}">{label("Перейти к оплате")} ↗</a>'
            )
        cancel = ""
        if inv.status == "active" and inv.provider == "crypto_pay":
            cancel = (
                f'<form method="post" action="/cabinet/action" data-confirm="{label("Отменить этот счёт?")}">'
                '<input type="hidden" name="action" value="cancel_invoice">'
                f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
                f'<input type="hidden" name="payment_id" value="{_e(inv.id)}">'
                f'<button type="submit" class="button-link-danger">{label("Отменить")}</button></form>'
            )
        rows.append((
            f'<code>{_e(inv.id[:8])}…</code><small class="model-id">{_e(_dt(inv.created_at))} UTC</small>',
            _e(payment_method_label(invoice_method(inv), language, inv.provider)),
            f'<strong>{_e(_rub(inv.requested_rub))}</strong>'
            f'<small class="model-id">{label("К оплате: ")}{_e(checkout_label(inv))}</small>',
            _status(inv.status, language),
            link + cancel,
        ))
    filters = (
        '<form action="/cabinet" method="get" class="filterbar">'
        '<input type="hidden" name="section" value="invoices">'
        f'<label>{label("Статус")}<select name="status">'
        + "".join(
            f'<option value="{_e(v)}" {"selected" if v == selected_status else ""}>'
            f'{_e(EN_STATUS.get(v, t) if language == "en" else t)}</option>'
            for v, t in (
                ("", label("Все")), ("active", "Ожидает оплаты"), ("paid", "Оплачен"),
                ("credited", "Зачислен"), ("expired", "Истёк"), ("refunded", "Возвращён"),
            )
        )
        + f'</select></label><button class="button button-secondary">{label("Фильтровать")}</button>'
        f'<a class="text-link" href="/cabinet/export/invoices">↓ {label("Экспорт CSV")}</a></form>'
    )
    return (
        title + '<section class="surface">' + filters
        + _table(
            tuple(map(label, ("Счёт", "Провайдер", "Сумма", "Статус", "Действия"))),
            rows, label("Счета ещё не создавались."),
        )
        + _pagination("invoices", total, current, extra=f"&status={quote(selected_status)}")
        + "</section>"
    )


def ledger_view(items: list[LedgerEntry], total: int, current: int, selected_type: str) -> str:
    title = _heading(
        "БИЛЛИНГ / LEDGER", "Операции по балансу",
        "Неизменяемая история списаний, пополнений и корректировок.",
        '<a class="button button-secondary" href="/cabinet/export/ledger">↓ Экспорт CSV</a>',
    )
    rows = [
        (
            _e(_dt(item.created_at)),
            _e({
                "generation_charge": "Списание за генерацию",
                "payment_credit": "Пополнение",
                "manual_adjustment": "Корректировка",
                "payment_refund_adjustment": "Возврат",
            }.get(item.operation_type, item.operation_type)),
            f'<strong class="{"negative-money" if item.amount_rub < 0 else "positive-money"}">'
            f'{_e(_rub(item.amount_rub))}</strong>',
            _e(_rub(item.balance_after_rub)),
        )
        for item in items
    ]
    form = (
        '<form action="/cabinet" method="get" class="filterbar">'
        '<input type="hidden" name="section" value="ledger">'
        '<label>Тип операции<select name="type">'
        + "".join(
            f'<option value="{_e(v)}" {"selected" if v == selected_type else ""}>{_e(label)}</option>'
            for v, label in (
                ("", "Все операции"), ("generation_charge", "Списания"),
                ("payment_credit", "Пополнения"), ("manual_adjustment", "Корректировки"),
                ("payment_refund_adjustment", "Возвраты"),
            )
        )
        + '</select></label><button class="button button-secondary">Применить</button></form>'
    )
    return (
        title + '<section class="surface">' + form
        + _table(("Дата UTC", "Операция", "Сумма", "Баланс после"), rows, "Операций ещё нет.")
        + _pagination("ledger", total, current, extra=f"&type={quote(selected_type)}")
        + "</section>"
    )


def referrals_view(
    code: str, stats: dict, commissions: list, total: int, current: int, *, web_enabled: bool = False,
) -> str:
    from app.api.public_ui import telegram_bot_url
    from app.referrals.service import API_TOPUP_RATE, DEVELOPMENT_ORDER_RATE, rate_percent
    from app.referrals.web_context import share_link

    web_link = share_link(code, enabled=web_enabled)
    bot_url = telegram_bot_url()
    link = f"{bot_url}?start=ref_{quote(code, safe='')}" if bot_url else ""
    title = _heading(
        "Партнёрство", "Партнёрская программа",
        "Приглашайте клиентов и отслеживайте вознаграждение отдельно от API-баланса.",
        '<a class="button button-secondary" href="/partners">Условия программы ↗</a>',
    )
    cards = _stats([
        ("Приглашено", str(stats["invited"]), "Закреплённые рефералы"),
        ("Начислено", _rub(stats["balance_rub"]), "С учётом корректировок"),
        ("Пополнения API", rate_percent(API_TOPUP_RATE), "Пожизненно"),
        ("Заказы на разработку", rate_percent(DEVELOPMENT_ORDER_RATE), "После полной оплаты"),
    ])
    if web_link or link:
        primary_link = web_link or link
        link_field = (
            '<div class="secret-field"><code id="referral-link">'
            f'{_e(primary_link)}</code><button class="button button-secondary" type="button" '
            'data-copy-target="referral-link">Копировать ссылку</button></div>'
        )
        if web_link and link:
            link_field += (
                '<div class="secret-field"><code id="referral-telegram-link">'
                f'{_e(link)}</code><button class="button button-secondary" type="button" '
                'data-copy-target="referral-telegram-link">Копировать ссылку для Telegram</button></div>'
            )
    else:
        link_field = (
            f'<p>Ваш код: <code>{_e(code)}</code></p>'
            '<p>Ссылка временно недоступна. Обратитесь в поддержку.</p>'
        )
    note = ('По веб-ссылке можно зарегистрироваться без Telegram.' if web_link
            else 'Привязка действует при первом посещении Telegram-бота.')
    sharing = (
        '<section class="surface action-surface"><div><h2>Ваша партнёрская ссылка</h2>'
        f'<p>{_e(note)}</p></div>'
        f'<div>{link_field}</div></section>'
    )
    rows = []
    kinds = {
        "api_topup": "Пополнение API",
        "api_topup_refund": "Корректировка пополнения API",
        "development_order": "Заказ на разработку",
    }
    for commission in commissions:
        label = kinds.get(commission.kind, "Корректировка" if commission.amount_rub < 0 else "Вознаграждение")
        rows.append((
            _e(_dt(commission.created_at)), _e(label), _e(_rub(commission.base_amount_rub)),
            _e(rate_percent(commission.rate)), _e(_rub(commission.amount_rub)),
            '<span class="tag tag-negative">Корректировка</span>' if commission.amount_rub < 0
            else '<span class="tag tag-positive">Начислено</span>',
        ))
    return (
        title + cards + sharing
        + '<section class="surface"><div class="section-top"><div><h2>История начислений</h2>'
        '<p>Журнал вознаграждений и корректировок · UTC</p></div></div>'
        + _table(("Дата", "Операция", "База", "Ставка", "Сумма", "Статус"), rows,
                 "Поделитесь ссылкой: начисления появятся после подходящих оплаченных операций.")
        + _pagination("referrals", total, current) + "</section>"
        '<p class="footnote">Начисления не являются доступным балансом API или подтверждённой суммой к выводу. '
        'По вопросам получения вознаграждения обратитесь в Telegram-поддержку.</p>'
    )


def settings_view(
    partner: Partner, csrf: str, *, yandex_linked: bool = False,
    github_available: bool = False, github_linked: bool = False,
    language: str = "ru",
) -> str:
    def label(value: str) -> str:
        return _portal_label(value, language)

    title = _heading(
        "ACCOUNT / SETTINGS" if language == "en" else "АККАУНТ / SETTINGS", label("Настройки"),
        "Partner profile, contact details, and session security." if language == "en"
        else "Данные партнёра, контактная информация и безопасность сессии.",
    )
    profile = (
        '<section class="surface settings-card"><div class="section-top"><div>'
        f'<h2>{label("Профиль организации")}</h2><p>{label("Партнёрский аккаунт")}</p></div>'
        f'<span class="tag tag-positive">{label("Активен")}</span></div>'
        '<div class="detail-grid">'
        f'<div><span>{label("Компания")}</span><strong>{_e(partner.company_name)}</strong></div>'
        f'<div><span>{label("Проект")}</span><strong>{_e(partner.project_name)}</strong></div>'
        f'<div><span>Partner ID</span><code>{_e(partner.id)}</code></div>'
        f'<div><span>Telegram ID</span><code>{_e(partner.telegram_id or label("Не подключён"))}</code></div>'
        '</div></section>'
    )
    email = (
        f'<section class="surface settings-card"><h2>{label("Платёжные данные")}</h2>'
        f'<p>{label("Адрес для чеков и уведомлений о пополнении.")}</p>'
        '<form class="settings-form" method="post" action="/cabinet/action">'
        '<input type="hidden" name="action" value="update_email">'
        f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
        f'<label>{label("Email для чеков")}<input name="buyer_email" type="email" maxlength="320"'
        f' value="{_e(partner.payment_email or "")}" placeholder="billing@example.com"></label>'
        f'<button type="submit" class="button button-primary">{label("Сохранить")}</button></form></section>'
    )
    from app.dashboard.yandex import configuration_errors, configured

    yandex = ''
    if yandex_linked:
        yandex = '<p>Яндекс ID подключён. Вы можете использовать его для входа в этот же аккаунт.</p>'
    elif configured() and not configuration_errors():
        yandex = (
            '<p>Подключите Яндекс ID для входа в этот же аккаунт с общим балансом. '
            'Перед подключением войдите заново через Telegram (не более 5 минут назад).</p>'
            '<form method="post" action="/cabinet/yandex/start">'
            '<input type="hidden" name="mode" value="link">'
            f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
            '<button type="submit" class="button button-secondary">Подключить Яндекс ID</button></form>'
        )
    github = ""
    if github_linked:
        github = '<p>GitHub подключён. Вы можете войти в этот же аккаунт.</p>'
    elif github_available:
        github = (
            '<p>Чтобы подключить GitHub, заново войдите в ваш текущий аккаунт (не более 5 минут назад).</p>'
            '<form method="post" action="/cabinet/github/start">'
            '<input type="hidden" name="mode" value="link">'
            f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
            '<button type="submit" class="button button-secondary">Подключить GitHub</button></form>'
        )
    security = (
        f'<section class="surface settings-card"><h2>{label("Безопасность")}</h2>'
        '<p>Вход — через один из подтверждённых способов. '
        'Сеанс хранится на сервере и может быть закрыт в любой момент.</p>'
        f'{yandex}{github}'
        '<form method="post" action="/cabinet/logout">'
        f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
        f'<button type="submit" class="button button-secondary">{label("Выйти из аккаунта")}</button></form></section>'
    )
    return title + profile + email + security


def secret_page(partner: Partner, csrf: str, token: str, *, language: str = "ru") -> HTMLResponse:
    """A no-store one-time key response; never persisted to localStorage."""
    def label(value: str) -> str:
        return _keys_label(value, language)

    warning = label("Не отправляйте ключ в чаты, не вставляйте в браузерные приложения и не добавляйте в Git.")
    body = (
        f'<div class="secret-container"><span class="eyebrow">{label("УПРАВЛЕНИЕ / API KEYS")}</span>'
        f'<div class="secret-icon">✓</div><h1>{label("API-ключ создан")}</h1>'
        f'<p>{label("Скопируйте и сохраните ключ сейчас. Повторно его посмотреть нельзя.")}</p>'
        '<div class="secret-field"><code id="new-api-key">' + _e(token) + '</code>'
        '<button type="button" class="button button-primary" data-copy-target="new-api-key">'
        f'{label("Копировать")}</button></div>'
        f'<p class="warning-note">{warning}</p>'
        f'<a href="/cabinet?section=keys" class="button button-secondary">{label("Вернуться к API-ключам →")}</a>'
        '</div>'
    )
    return page_html(partner, "keys", body, csrf, language=language)
