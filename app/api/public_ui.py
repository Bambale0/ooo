"""Shared, progressively enhanced public UI using the existing Neironych brand."""

import re
from html import escape
from urllib.parse import urlsplit

from fastapi.responses import HTMLResponse

from app.api.motion_ui import artwork, hero_art
from app.api.seo import seo_head
from app.infrastructure.config import get_settings
from app.infrastructure.urls import docs_href


def telegram_bot_url() -> str:
    username = (get_settings().telegram_bot_username or "").lstrip("@")
    return f"https://t.me/{username}" if re.fullmatch(r"[A-Za-z0-9_]{5,32}", username) else ""


def _telegram_icon() -> str:
    return (
        '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
        '<path d="M21.8 3.1 18.7 20c-.2 1.2-.9 1.5-1.9.9l-4.7-3.5-2.3 2.2c-.3.3-.5.5-1 .5l.3-4.8 '
        '8.8-8c.4-.4-.1-.6-.6-.2L6.4 14 1.7 12.5c-1-.3-1-1 .2-1.5L20.2 4c.8-.3 1.6.2 1.6-.9Z"/>'
        "</svg>"
    )


def site_analytics_counter(api_origin: str, policy_url: str | None) -> int | None:
    if urlsplit(api_origin).hostname == "api.xn--e1aikcel5c5a.online" and policy_url:
        return 114887214
    return None


def _analytics_controls(api_origin: str, policy_url: str | None, ru: bool) -> str:
    counter = site_analytics_counter(api_origin, policy_url)
    if not counter or not policy_url:
        return ""
    policy = escape(policy_url, quote=True)
    if ru:
        settings, explanation, privacy, allow, decline = (
            "Настройки аналитики", "Яндекс Метрика помогает понять, откуда приходят посетители.",
            "Политика конфиденциальности", "Разрешить аналитику", "Отключить аналитику",
        )
    else:
        settings, explanation, privacy, allow, decline = (
            "Analytics settings", "Yandex Metrica helps us understand where visitors come from.",
            "Privacy policy", "Allow analytics", "Disable analytics",
        )
    return (
        f'<details id="site-analytics" data-counter="{counter}" hidden><summary>{settings}</summary>'
        f'<p>{explanation} <a href="{policy}">{privacy}</a></p>'
        f'<button type="button" class="button" data-analytics-choice="allow">{allow}</button> '
        f'<button type="button" class="button" data-analytics-choice="decline">{decline}</button></details>'
        '<script src="/ui/metrika.js" defer></script>'
    )


def page(title: str, body: str, lang: str = "ru", *, pricing: bool = False, landing: bool = False,
         seo_path: str | None = None, seo_description: str | None = None,
         seo_headline: str | None = None, partners: bool = False, model_page: bool = False,
         motion_art: str | None = None, public_analytics: bool = True) -> HTMLResponse:
    ru = lang == "ru"
    bot_url = telegram_bot_url()
    bot_action = (
        f'<a class="button primary telegram-button" href="{bot_url}" target="_blank" '
        f'rel="noopener noreferrer">{_telegram_icon()}{"Telegram-бот" if ru else "Telegram bot"}</a>'
        if bot_url else ""
    )
    bot_header = (
        f'<a class="telegram-link" href="{bot_url}" target="_blank" rel="noopener noreferrer" '
        f'aria-label="{"Открыть Telegram-бота" if ru else "Open Telegram bot"}">{_telegram_icon()}'
        f'<span>{"Telegram-бот" if ru else "Telegram bot"}</span></a>'
        if bot_url else ""
    )

    def t(russian, english):
        return russian if ru else english

    api_origin = get_settings().public_api_base_url.rstrip("/")
    catalog_language = "" if ru else "?lang=en"
    price_url = escape(api_origin + "/price" + catalog_language, quote=True)
    models_url = escape(api_origin + "/models" + catalog_language, quote=True)
    cabinet_url = escape(get_settings().public_api_base_url.rstrip("/") + "/cabinet", quote=True)
    docs_url = escape(docs_href(f"?lang={lang}", legacy_path="/guide"), quote=True)
    home_url = (escape(get_settings().public_api_base_url.rstrip("/") + "/", quote=True)
                if get_settings().public_docs_url and not (landing or pricing or partners) else "/")
    home_url += catalog_language
    contents = ""
    introduction = ""
    if '<nav class="contents">' in body:
        introduction, _, rest = body.partition('<nav class="contents">')
        contents, _, body = rest.partition("</nav>")
        contents = contents.replace(" · ", "")
    if partners:
        headline = "Рекомендуйте Нейроныч.<br><span>Получайте вознаграждение.</span>"
        description = "Приглашайте клиентов в Нейроныч API и на разработку. Отслеживайте начисления в личном кабинете."
        action = (
            f'<a class="button primary" href="{cabinet_url}?section=referrals">Открыть партнёрский кабинет →</a>'
            f'{bot_action}'
        )
        side = ""
        if not ru:
            headline = "Recommend Neuronych.<br><span>Earn rewards.</span>"
            description = "Refer teams building bots and AI services. Track referral rewards in your account."
            action = f'<a class="button primary" href="{cabinet_url}?section=referrals&amp;lang=en">My referrals →</a>'
    elif landing:
        headline = t("Интеллект<br><span>без границ.</span>", "Intelligence<br><span>without limits.</span>")
        description = t(
            "Создавайте сервисы с генерацией текста, изображений и видео. "
            "Единый API, понятные контракты и расчёты в рублях.",
            "Build products with text, image and video generation. One API, clear contracts and billing in rubles.",
        )
        action = (
            f'{bot_action}'
            f'<a class="button" href="{docs_url}#connect">{t("Документация", "Documentation")} ↗</a>'
            f'<a class="button" href="/models{catalog_language}">{t("Каталог моделей", "Model catalog")} →</a>'
            f'<a class="button" href="{cabinet_url}">{t("Личный кабинет", "Partner cabinet")} →</a>'
        )
        side = ""
    elif model_page:
        headline = ""
        description = ""
        action = (
            f'<a class="button primary" href="#playground">{t("Попробовать модель", "Try the model")} ↗</a>'
            f'<a class="button" href="#examples">{t("Примеры API", "API examples")}</a>'
            f'<a class="button" href="#integrations">{t("Интеграция", "Integration")}</a>'
        )
        side = ""
    elif pricing:
        headline = t("Каталог нейросетей API.<br><span>Цены в рублях.</span>",
                     "AI model catalog.<br><span>Prices in RUB.</span>")
        description = t(
            "Каталог API нейросетей для видео, изображений и текста. "
            "Актуальные тарифы в рублях, разрешения, режимы и параметры интеграции.",
            "Explore video, image and text models. Compare current rates in RUB, resolutions, modes and API options.",
        )
        action = (
            f'<a class="button primary" href="{docs_url}">{t("Перейти к интеграции", "Start integrating")} '
            '<span aria-hidden="true">↗</span></a>'
        )
        side = (
            '<aside class="sidebar price-aside">'
            f'<p class="eyebrow">{t("О расчётах", "Billing")}</p>'
            f'<h2>{t("Один баланс.<br>Все модели.", "One balance.<br>All models.")}</h2>'
            f'<p>{t("Стоимость списывается с партнёрского баланса в рублях. Цену перепродажи вы определяете сами.",
                    "Charges are deducted from your RUB balance. You set your own resale prices.")}</p>'
            f'<p>{t("Цена зависит от режима и размера. Единица расчёта указана в каждой строке.",
                    "Prices depend on the mode and size. Each row shows its billing unit.")}</p>'
            f'<a href="{docs_url}#models">{t("Как выбрать модель", "How to choose a model")} '
            '<span aria-hidden="true">→</span></a></aside>'
        )
    else:
        headline = t(
            "Документация.<br><span>От идеи до API.</span>",
            "Documentation.<br><span>From idea to API.</span>",
        )
        description = t(
            "Проверенные примеры запросов, параметры, ошибки и получение результатов. "
            "Работайте с моделями через единый API.",
            "Verified request examples, parameters, errors and result retrieval. "
            "Use models through a unified API.",
        )
        action = (
            f'<a class="button primary" href="#connect">{t("Быстрый старт", "Quickstart")} '
            '<span aria-hidden="true">↗</span></a>'
            f'<a class="button" href="#agents">{t("AI-агенты", "AI agents")}</a>'
            f'<a class="button" href="#models">{t("Список моделей", "Model list")}</a>'
        )
        side = (
            '<aside class="sidebar docs-aside"><details class="section-menu" open><summary>'
            f"{t('Разделы документации', 'Documentation sections')}</summary>"
            '<label class="docs-nav-label" for="docs-nav-search">'
            f'{t("Найти раздел", "Find a section")}</label>'
            f'<input id="docs-nav-search" type="search" placeholder="{t("Поиск по разделам…", "Search sections…")}" '
            'autocomplete="off" hidden>'
            f'<nav class="contents" aria-label="{t("Разделы документации", "Reference sections")}">{contents}</nav>'
            '</details><div class="sidebar-note"><span class="eyebrow">API REFERENCE</span>'
            f"<p>{t('Примеры соответствуют контрактам API.', 'Examples match API contracts.')}</p>"
            f'<a href="{price_url}">{t("Каталог и цены в рублях", "Catalog and prices in RUB")} '
            '<span aria-hidden="true">↗</span></a></div></aside>'
        )
    language = ""
    language_path = "/" if landing else escape(docs_href(legacy_path="/guide"), quote=True)
    catalog_page = pricing and seo_path is None
    localized_model_page = pricing and seo_path is not None and seo_path.startswith("/models/")
    if catalog_page or localized_model_page:
        language_path = escape(seo_path or "/models", quote=True)
    if partners:
        language_path = "/partners"
    if catalog_page or localized_model_page or not pricing:
        language = (
            f'<nav class="language" aria-label="{t("Язык", "Language")}">'
            f'<a data-language href="{language_path}?lang=ru" lang="ru" {"aria-current=page" if ru else ""}>RU</a>'
            f'<a data-language href="{language_path}?lang=en" lang="en" {"aria-current=page" if not ru else ""}>EN</a>'
            '</nav>'
        )
    docs_tools = ""
    if not landing and not pricing and not partners:
        api_base = escape(get_settings().public_api_base_url.rstrip("/"))
        docs_tools = (
            '<section class="docs-start" aria-label="' + t("Быстрый доступ", "Quick links") + '">'
            '<div class="docs-base"><span>API BASE URL</span>'
            f'<code id="public-api-base">{api_base}</code>'
            f'<button class="copy-button" type="button" data-copy-target="public-api-base">'
            f'{t("Копировать", "Copy")}</button></div>'
            '<div class="docs-quicklinks">'
            f'<a href="#connect"><span>01</span><strong>{t("Подключение", "Connect")}</strong>'
            f'<small>{t("Ключ и первый запрос", "API key and first request")}</small></a>'
            f'<a href="#models"><span>02</span><strong>{t("Модели", "Models")}</strong>'
            f'<small>{t("Доступность и Model ID", "Availability and model IDs")}</small></a>'
            f'<a href="#video"><span>03</span><strong>{t("Генерация", "Generation")}</strong>'
            f'<small>{t("Видео и обработка", "Video and results")}</small></a>'
            f'<a href="#errors"><span>04</span><strong>{t("Ошибки и повторы", "Errors and retries")}</strong>'
            f'<small>{t("Надёжная интеграция", "Reliable integration")}</small></a>'
            '</div></section>'
        )
    # Keep the documentation host self-contained; only the configured public price link crosses origins.
    site_navigation = landing or pricing or partners
    cabinet_nav_link = (
        f'<a href="{cabinet_url}">{t("Личный кабинет", "Cabinet")}</a>' if site_navigation else ""
    )
    partner_nav_link = (
        f'<a href="/partners" {"aria-current=page" if partners else ""}>{t("Партнёрам", "Partners")}</a>'
        if site_navigation else ""
    )
    catalog_href = models_url if site_navigation else price_url
    footer_docs_link = f'<a href="{docs_url}">{t("Документация", "Documentation")}</a>' if site_navigation else ""
    path = seo_path or ("/partners" if partners else "/" if landing else "/models" if pricing else "/docs")
    analytics = (
        _analytics_controls(api_origin, get_settings().privacy_policy_url, ru) if public_analytics else ""
    )
    description = seo_description or description
    headline = escape(seo_headline) if seo_headline else headline
    body_class = (
        "pricing-page model-page" if model_page else "pricing-page" if pricing
        else "reference-page editorial-home" if landing else "reference-page" if partners else "docs-page"
    )
    eyebrow = (
        t("Партнёрская программа", "Referral program") if partners else
        t("КАТАЛОГ / MODEL API", "CATALOG / MODEL API") if pricing else
        t("Нейроныч для разработчиков", "Neironych for developers")
    )
    tags = ("API", t("Разработка", "Development"), t("Вознаграждения", "Rewards")) if partners else (
        t("Текст", "Text"), t("Изображения", "Images"), t("Видео", "Video"),
    )
    hero_tags = "" if model_page else "".join(f"<span>{tag}</span>" for tag in tags)
    # The apex docs host intentionally forwards only its legacy public assets.
    # Load the shared theme from the API origin when the reference is hosted separately.
    theme_url = "/ui/cult.css?v=1"
    if get_settings().public_docs_url and not (landing or pricing or partners):
        theme_url = get_settings().public_api_base_url.rstrip("/") + theme_url
    motion_css = escape(theme_url.replace("cult.css", "motion.css"), quote=True)
    theme_url = escape(theme_url, quote=True)
    motion_script = '<script src="/ui/motion.js?v=1" defer></script>' if landing or pricing or partners else ""
    if landing:
        visual = hero_art(ru)
    else:
        art = motion_art or ("mascot-portrait" if partners else "neural-infrastructure" if pricing else "")
        image = artwork(art, lazy=False) if art else (
            '<img src="/ui/neuronych.webp" width="473" height="1000" alt="">'
        )
        visual = f'<div class="hero-art motion-static-art" aria-hidden="true">{image}</div>'
    return HTMLResponse(
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="theme-color" content="#0A0A0A">'
        f'<meta name="description" content="{escape(description, quote=True)}"><title>{escape(title)}</title>'
        f'{seo_head(title, description, path, lang)}'
        '<link rel="icon" href="/ui/logo-mark.svg" type="image/svg+xml">'
        '<link rel="stylesheet" href="/ui/brand.css?v=10">'
        f'<link rel="stylesheet" href="{theme_url}"><link rel="stylesheet" href="{motion_css}">'
        f'<script src="/ui/brand.js?v=4" defer></script>{motion_script}'
        f'</head><body class="{body_class}">'
        f'<a class="skip-link" href="#main">{t("К содержимому", "Skip to content")}</a>'
        '<header class="site-header"><div class="header-inner">'
        f'<a class="brand" href="{home_url}" aria-label="{t("Нейроныч API — главная", "Neironych API — home")}">'
        '<img src="/ui/logo-mark.svg" width="44" height="44" alt="">'
        f"<span>{t('Нейроныч', 'Neironych')}<small>API PLATFORM</small></span></a>"
        f'<nav class="primary-nav" aria-label="{t("Основная навигация", "Main navigation")}">'
        f'<a href="{home_url}" {"aria-current=page" if landing else ""}>{t("Обзор", "Overview")}</a>'
        f'<a href="{docs_url}" {"aria-current=page" if not pricing and not landing and not partners else ""}>'
        f"{t('Документация', 'Documentation')}</a>"
        f'<a href="{catalog_href}" {"aria-current=page" if pricing else ""}>'
        f'{t("Модели и цены", "Models & pricing")}</a>'
        f'{partner_nav_link}{cabinet_nav_link}</nav>'
        f'{bot_header}'
        f'{language}</div></header><main id="main" tabindex="-1" class="container">'
        '<section class="hero" aria-labelledby="page-title"><div class="hero-copy">'
        f'<p class="eyebrow">{eyebrow}</p>'
        f'<h1 id="page-title">{headline}</h1><p class="hero-description">{description}</p>'
        f'<div class="hero-actions">{action}</div><div class="hero-tags">'
        f'{hero_tags}</div></div>{visual}</section>'
        f'<div class="{"landing-layout" if landing or partners or model_page else "document-layout"}">{side}'
        f'<article class="document" aria-label="{escape(title, quote=True)}">'
        f"{'<div class=reference-intro>' + introduction + '</div>' if introduction else ''}"
        f"{docs_tools}{body}</article></div>"
        f'</main><footer class="site-footer container"><span>{t("Нейроныч", "Neironych")} · API</span>'
        f'<nav aria-label="{t("Разделы сайта", "Site links")}">'
        f'<a href="{catalog_href}">{t("Каталог", "Catalog")}</a>'
        f'{footer_docs_link}'
        f'{partner_nav_link}{cabinet_nav_link}</nav>'
        f'{analytics}'
        f'<a href="#main">{t("Наверх", "Back to top")} ↑</a></footer>'
        '<p class="toast" role="status" aria-live="polite" aria-atomic="true"></p></body></html>'
    )
