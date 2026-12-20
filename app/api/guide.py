"""Self-contained public inference documentation, without internal API exposure."""

import json
from decimal import Decimal
from html import escape
from importlib.resources import files
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import select

from app.api.dependencies import DbSession
from app.api.marketing import marketing_page
from app.api.model_explorer import render_catalog
from app.api.model_integration import model_document, model_download, render_model_selection
from app.api.motion_ui import CATEGORY_ART, MOTION_MEDIA
from app.api.native_video_reference import REVIEWED_VIDEO_MODELS, render_native_video_reference
from app.api.partner_reference import nano3_resolutions, render_reference, table
from app.api.public_ui import page
from app.api.referral_marketing import referral_marketing_page
from app.api.seo import canonical_url, model_path, sitemap_xml
from app.billing import fx as billing_fx
from app.catalog.access import catalog_access_clause
from app.catalog.happywan_pricing import MODEL as HAPPYWAN_MODEL
from app.catalog.models import Model, PartnerPrice
from app.catalog.video_edit_pricing import EDIT_MODE, EDIT_MODEL, edit_markup
from app.contracts.registry import MODELS
from app.infrastructure.config import get_settings
from app.infrastructure.urls import docs_href

router = APIRouter()


_ASSETS = {
    "brand.css": "text/css",
    "motion.css": "text/css",
    "motion.js": "text/javascript",
    "nano3-launch.js": "text/javascript",
    **MOTION_MEDIA,
    "cult.css": "text/css",
    "inter-latin-wght-normal.woff2": "font/woff2",
    "inter-cyrillic-wght-normal.woff2": "font/woff2",
    "playfair-display-latin-wght-normal.woff2": "font/woff2",
    "playfair-display-cyrillic-wght-normal.woff2": "font/woff2",
    "jetbrains-mono-latin-wght-normal.woff2": "font/woff2",
    "jetbrains-mono-cyrillic-wght-normal.woff2": "font/woff2",
    "brand.js": "text/javascript",
    "metrika.js": "text/javascript",
    "portal.css": "text/css",
    "portal.js": "text/javascript",
    "playground.css": "text/css",
    "playground.js": "text/javascript",
    "cabinet.css": "text/css",
    "cabinet.js": "text/javascript",
    "logo-mark.svg": "image/svg+xml",
    "neuronych.webp": "image/webp",
}


@router.get("/ui/{asset}", include_in_schema=False)
async def public_asset(asset: str):
    if asset not in _ASSETS:
        raise HTTPException(status_code=404)
    resource = files("app.api").joinpath("static", asset)
    if not resource.is_file():
        raise HTTPException(status_code=404)
    headers = {"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"}
    if _ASSETS[asset] == "font/woff2":
        # Public font binaries are identical for every account and may be used
        # by the separate documentation origin. Never enable credentialed CORS.
        headers["Access-Control-Allow-Origin"] = "*"
    if asset in MOTION_MEDIA:
        return FileResponse(str(resource), media_type=_ASSETS[asset], headers=headers)
    return Response(resource.read_bytes(), media_type=_ASSETS[asset], headers=headers)


async def _public_connection_guide(db: DbSession, lang: str, model: str = "", output: str = "") -> Response:
    ru = lang == "ru"
    settings = get_settings()
    base_url = settings.public_api_base_url.rstrip("/")
    title = ("Документация API нейросетей — интеграция и примеры | Нейроныч"
             if ru else "AI API documentation and examples | Neironych")

    model_rows = (
        (await db.execute(
            select(Model).where(Model.status == "production", catalog_access_clause())
            .order_by(Model.slug)
        )).scalars().all()
    )

    model_rows = [model for model in model_rows if model.slug in MODELS]
    if output:
        return await model_download(model_rows, model, base_url, output)
    if model and not any(row.slug == model for row in model_rows):
        raise HTTPException(404, "model_not_available")
    root = docs_href(f"?lang={lang}&integration=1")
    integration = render_model_selection(model_rows, base_url, root, model, lang=lang)
    enabled = (
        f'<p class="doc-model-count">{len(model_rows)} '
        + ("моделей в публичном каталоге" if ru else "publicly available models")
        + "</p>"
        + table(
            (
                "Модель" if ru else "Model",
                "Model ID",
                "Тип" if ru else "Type",
                "Endpoint",
            ),
            [
                (
                    model.name,
                    model.slug,
                    {"llm": "Текст", "image": "Изображения", "video": "Видео"}.get(
                        model.modality, model.modality
                    ) if ru else model.modality,
                    MODELS[model.slug]["endpoint"],
                )
                for model in model_rows
            ],
        )
    )
    if not model_rows:
        enabled += (
            "<p>В публичном каталоге пока нет доступных моделей.</p>"
            if ru
            else "<p>No models are currently enabled for public partner use.</p>"
        )
    video_models = {model.slug for model in model_rows}
    body = render_reference(base_url, lang, video_models=video_models - REVIEWED_VIDEO_MODELS).replace(
        "<!-- enabled-models -->", enabled
    )
    anchor = '<h2 id="uploads">'
    reference = render_native_video_reference(
        lang, video_models, kling_draft_conversion=settings.kling_45_draft_conversion_enabled,
    )
    body = body.replace(anchor, reference + anchor, 1)
    model_anchor = '<h2 id="models">'
    body = body.replace(model_anchor, integration + model_anchor, 1)
    response = page(title, body, lang)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def home(lang: str = Query(default="ru", pattern="^(ru|en)$")):
    return marketing_page(lang)


@router.get("/partners", response_class=HTMLResponse, include_in_schema=False)
async def partners(db: DbSession):
    from app.referrals.web_switch import web_referrals_enabled

    response = referral_marketing_page(web_enabled=await web_referrals_enabled(db))
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/docs", response_class=HTMLResponse, include_in_schema=False)
async def docs(
    db: DbSession,
    lang: str = Query(default="ru", pattern="^(ru|en)$"),
    model: str = Query(default="", max_length=80),
    format: str = Query(default="", pattern="^(|pdf|agent)$"),
):
    return await _public_connection_guide(db, lang, model, format)


@router.get("/guide", response_class=HTMLResponse, include_in_schema=False)
async def guide(
    db: DbSession,
    lang: str = Query(default="ru", pattern="^(ru|en)$"),
    model: str = Query(default="", max_length=80),
    format: str = Query(default="", pattern="^(|pdf|agent)$"),
):
    return await _public_connection_guide(db, lang, model, format)


@router.get("/price", response_class=HTMLResponse, include_in_schema=False)
@router.get("/prices", response_class=HTMLResponse, include_in_schema=False)
@router.get("/models", response_class=HTMLResponse, include_in_schema=False)
async def prices(request: Request, db: DbSession):
    rows = await _priced_rows(db)
    authorization = request.headers.get("Authorization")
    api_key = request.headers.get("X-API-Key")
    if authorization is not None or api_key is not None:
        from app.api.dependencies import get_partner_auth
        from app.catalog.router import list_my_pricing

        auth = await get_partner_auth(db, authorization, api_key)
        rates = await list_my_pricing(db, auth)
        personal = {(r.model_slug, r.mode, r.resolution): r.price_rub for r in rates}
        html = render_catalog(rows, None, personal_rates=personal)
    else:
        html = render_catalog(rows, await _catalog_fx(db, rows))
    response = page("Каталог нейросетей API — модели и цены в рублях | Нейроныч", html, pricing=True)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Authorization, X-API-Key"
    return response


async def _priced_rows(db: DbSession):
    """Public model explorer; must never expose private model grants or supplier cost."""
    rows = (
        await db.execute(
            select(Model, PartnerPrice)
            .join(PartnerPrice, PartnerPrice.model_id == Model.id)
            .where(Model.status == "production", catalog_access_clause())
            .order_by(Model.slug, PartnerPrice.mode, PartnerPrice.resolution)
        )
    ).all()
    rows = [
        (model, price)
        for model, price in rows
        if not (model.slug == EDIT_MODEL and price.mode == EDIT_MODE and edit_markup(model.slug) is None)
    ]
    return rows


async def _catalog_fx(db: DbSession, rows: list[tuple[Model, PartnerPrice]]) -> Decimal | None:
    # Other published RUB prices must remain independent of FX.
    if not get_settings().new_partner_margin_42_enabled and not any(
        model.slug == HAPPYWAN_MODEL for model, _ in rows
    ):
        return None
    try:
        rate = (await billing_fx.current_fx(db))["rate"]
    except HTTPException as exc:
        if exc.status_code not in (422, 503):
            raise
        return None
    return rate if rate.is_finite() and rate > 0 else None


_CATEGORIES = {
    "video": ("video", "Нейросети для генерации видео"),
    "image": ("image", "Нейросети для генерации изображений"),
    "text": ("llm", "Языковые модели и LLM"),
}


@router.get("/models/{slug}", response_class=HTMLResponse, include_in_schema=False)
async def model_detail(slug: str, db: DbSession, request: Request):
    public_analytics = True
    rows = [(model, price) for model, price in await _priced_rows(db) if model.slug in MODELS]
    if slug in _CATEGORIES:
        modality, heading = _CATEGORIES[slug]
        rows = [(model, price) for model, price in rows if model.modality == modality]
        if not rows:
            raise HTTPException(status_code=404)
        description = f"{heading} через единый API Нейроныч. Сравните доступные модели, режимы и тарифы в рублях."
    else:
        rows = [(model, price) for model, price in rows if model.slug == slug]
        if not rows:
            raise HTTPException(status_code=404)
        model = rows[0][0]
        name = "Seedance 2.0" if model.slug == "seedance-2.0" else model.name
        capability = {"video": "генерация видео", "image": "генерация изображений",
                      "llm": "работа с текстом"}.get(model.modality, "генерация контента")
        heading = f"{name} API — {capability}"
        description = (f"{name} через API Нейроныч: {capability}, актуальные тарифы в рублях, "
                       "поддерживаемые конфигурации и документация для разработчиков.")
        if slug == "nano-banana-3":
            has_8k = "8k" in nano3_resolutions() and any(
                price.mode == "default" and price.resolution.upper() == "8K"
                and price.billing_unit == "generation" for _, price in rows
            )
            suffix = " в 8K" if has_8k else ""
            heading = f"{name} API — генерация и редактирование изображений{suffix}"
            description = (
                f"{name} через API Нейроныч: генерация и редактирование изображений{suffix}, "
                "до 14 референсов, цены в рублях за изображение и примеры запросов."
            )
    docs = escape(docs_href(), quote=True)
    content = (
        '<nav class="model-breadcrumb" aria-label="Хлебные крошки">'
        '<a href="/">Главная</a> <span aria-hidden="true">/</span> '
        '<a href="/models">Все модели API</a> <span aria-hidden="true">/</span> '
        f'<span aria-current="page">{escape(heading)}</span></nav>'
    )
    if slug in _CATEGORIES:
        category_notes = {
            "video": ("Сценарии: ролики по описанию, анимация изображений и видеореференсы.",
                      "Длительность, разрешение и способ оплаты зависят от модели и режима."),
            "image": ("Сценарии: иллюстрации, товарные изображения и редактирование.",
                      "Размер, качество и поддержка исходных изображений зависят от модели."),
            "text": ("Сценарии: ассистенты, работа с текстом и автоматизация.",
                     "Возможности ввода, параметры и тарификация отличаются у разных моделей."),
        }
        first, second = category_notes[slug]
        content += (
            '<section class="motion-category-guide"><h2>Как выбрать модель</h2>'
            f"<p>{first} {second}</p>"
            "<p>Сравните тарифы ниже и откройте страницу модели для проверки параметров и API-примеров.</p>"
            f'<a href="{docs}#models">Справочник API ↗</a></section>'
        )
    if slug not in _CATEGORIES:
        from app.dashboard.playground_ui import playground_view
        from app.dashboard.react_ui import available
        from app.dashboard.web import _csrf_for_session, _partner_from_cookie

        base_url = get_settings().public_api_base_url.rstrip("/")
        doc = model_document(slug, name, base_url)
        endpoint = escape(doc.endpoint)
        example_html = "".join(
            f'<h3>POST /v1/{escape(protocol)}</h3>'
            f'<pre><code>{escape(json.dumps(example, ensure_ascii=False, indent=2))}</code></pre>'
            for protocol, example in doc.examples
        )
        details = "".join(f"<li>{escape(item)}</li>" for item in doc.details)
        details_html = f"<ul>{details}</ul>" if details else (
            '<p>Используйте параметры из проверенных примеров API.</p>'
        )
        cabinet = escape(base_url + "/cabinet?" + urlencode({"section": "playground", "model": slug}), quote=True)
        partner, session_id = await _partner_from_cookie(request, db)
        public_analytics = partner is None
        if partner is not None and session_id is not None and available():
            sandbox = (
                '<h2>Песочница</h2><p>Настройте параметры модели, добавьте референсы и рассчитайте '
                'стоимость запроса в рабочем пространстве API.</p>'
                f'<a class="button primary" href="{cabinet}">Открыть песочницу →</a>'
            )
        elif partner is not None and session_id is not None:
            csrf = _csrf_for_session(session_id, get_settings().telegram_bot_token or "")
            sandbox = playground_view(csrf, model=slug, embedded=True)
        else:
            sandbox = (
                '<h2>Песочница</h2><p>Проверьте модель на собственном запросе. '
                'Войдите в личный кабинет, чтобы рассчитать стоимость и выполнить платную генерацию.</p>'
                f'<a class="button primary" href="{cabinet}">Войти и попробовать модель →</a>'
            )
        category = {"video": "video", "image": "image", "llm": "text"}.get(model.modality)
        category_link = f'<a href="/models/{category}">Другие модели этой категории ↗</a>' if category else ""
        content += (
            '<nav class="model-section-nav" aria-label="Разделы модели">'
            '<a href="#model-overview">Возможности</a><a href="#playground">Песочница</a>'
            '<a href="#examples">Примеры</a><a href="#integrations">Интеграция</a>'
            '<a href="#model-tariffs">Тарифы</a></nav>'
            f'<section id="model-overview" class="model-profile"><p class="eyebrow">01 / MODEL PROFILE</p>'
            f'<h2>О модели {escape(name)}</h2><p>{escape(description)}</p>'
            f'<p>Model ID: <code>{escape(slug)}</code></p><p>Endpoint: <code>{endpoint}</code></p>'
            '<h3>Особенности и параметры API</h3>' + details_html + category_link + '</section>'
            '<section id="playground" class="model-playground"><p class="eyebrow">02 / LIVE PLAYGROUND</p>'
            + sandbox + '</section>'
            '<section id="examples" class="model-profile"><p class="eyebrow">03 / API EXAMPLES</p>'
            '<h2>Примеры запросов</h2>' + example_html + '</section>'
        )
        root = docs_href("?lang=ru&integration=1")
        content += render_model_selection([model], base_url, root, slug)
    content += '<section id="model-tariffs" aria-label="Модели и тарифы">'
    content += render_catalog(rows, await _catalog_fx(db, rows), directory=slug in _CATEGORIES) + "</section>"
    response = page(f"{heading} — цены в рублях | Нейроныч", content, pricing=True,
                    seo_path=model_path(slug), seo_headline=heading, seo_description=description,
                    model_page=slug not in _CATEGORIES,
                    public_analytics=public_analytics,
                    motion_art=CATEGORY_ART.get(rows[0][0].modality))
    if slug not in _CATEGORIES:
        # The authenticated variant may contain a session-bound CSRF token; never cache it.
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = "Cookie"
    return response


@router.get("/robots.txt", include_in_schema=False)
async def robots():
    # Private paths remain crawlable to let search engines observe X-Robots-Tag: noindex.
    return Response(f"User-agent: *\nAllow: /\nSitemap: {canonical_url('/sitemap.xml')}\n", media_type="text/plain")


@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap(db: DbSession):
    models = {model.slug: model.modality for model, _ in await _priced_rows(db) if model.slug in MODELS}
    paths = ["/", "/?lang=en", "/models", "/partners"]
    # Sitemap entries must belong to the same host as the sitemap.
    if not get_settings().public_docs_url or canonical_url("/docs") == canonical_url("/") + "docs":
        paths.extend(["/docs", "/docs?lang=en"])
    paths.extend(model_path(slug) for slug, (modality, _) in _CATEGORIES.items() if modality in models.values())
    paths.extend(model_path(slug) for slug in sorted(models))
    return Response(sitemap_xml(paths), media_type="application/xml", headers={"Cache-Control": "no-store"})


@router.get("/docs/sitemap.xml", include_in_schema=False)
async def docs_sitemap():
    return Response(sitemap_xml(["/docs", "/docs?lang=en"]), media_type="application/xml")
