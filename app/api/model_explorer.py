"""Public model catalog renderer.

Presentation only: model availability and tariff rows come from the database,
not from client-side state, provider metadata, or unreviewed model examples.
"""

from collections import Counter
from decimal import Decimal
from html import escape

from app.api.seo import model_path
from app.catalog.happywan_pricing import MODEL as HAPPYWAN_MODEL
from app.catalog.models import Model, PartnerPrice
from app.catalog.video_edit_pricing import EDIT_MODE, EDIT_MODEL, published_new_partner_rate, standard_partner_rate
from app.contracts.registry import MODELS
from app.infrastructure.config import get_settings
from app.infrastructure.urls import docs_href


def _escape(value: object) -> str:
    return escape(str(value), quote=True)


def _unit(value: str) -> str:
    return {
        "generation": "за генерацию",
        "second": "за секунду",
        "million_tokens": "за 1 млн токенов",
    }.get(value, value)


def _modality(modality: str) -> tuple[str, str]:
    return {
        "video": ("video", "Видео"),
        "image": ("image", "Изображения"),
        "llm": ("text", "Текст"),
    }.get(modality, ("other", "Другое"))


_PRICE_UNAVAILABLE = '<span class="muted">Цена временно недоступна</span>'


def _rate(slug: str, price: PartnerPrice, fx: Decimal | None) -> Decimal | None:
    if fx is not None:
        return standard_partner_rate(slug, price, fx)
    if slug == HAPPYWAN_MODEL or (
        get_settings().new_partner_margin_42_enabled and price.new_partner_price_rub is not None
    ):
        return None
    return published_new_partner_rate(price)


def _model_directory(rows: list[tuple[Model, PartnerPrice]], rate_for) -> str:
    """One entry per model; exact tariff configurations remain in the table."""
    grouped: dict[str, list[tuple[Model, PartnerPrice]]] = {}
    for model, price in rows:
        grouped.setdefault(model.slug, []).append((model, price))
    entries = []
    for slug, variants in grouped.items():
        model = variants[0][0]
        _, label = _modality(model.modality)
        by_unit: dict[str, Decimal] = {}
        for _, price in variants:
            rate = rate_for(slug, price)
            if rate is None:
                continue
            unit = price.billing_unit
            by_unit[unit] = min(by_unit.get(unit, rate), rate)
        prices = "".join(
            f'<span><strong>от {rate:.2f} ₽</strong> {_escape(_unit(unit))}</span>'
            for unit, rate in sorted(by_unit.items())
        ) or _PRICE_UNAVAILABLE
        name = f'<h3>{_escape(model.name)}</h3><code>{_escape(slug)}</code>'
        if slug in MODELS:
            url = _escape(model_path(slug))
            name = f'<a class="model-directory-name" href="{url}">{name}</a>'
            action = f'<a class="button" href="{url}#playground">Попробовать ↗</a>'
        else:
            action = ""
        entries.append(
            f'<li data-model-slug="{_escape(slug)}"><span class="directory-category">{_escape(label)}</span>'
            f'<div class="directory-identity">{name}</div><div class="directory-prices">{prices}</div>'
            f'<div class="directory-action">{action}</div></li>'
        )
    return '<ul id="model-directory" class="model-directory" hidden>' + "".join(entries) + '</ul>'


def render_catalog(
    rows: list[tuple[Model, PartnerPrice]], fx: Decimal | None, *, directory: bool = True,
    personal_rates: dict[tuple[str, str, str], Decimal] | None = None,
) -> str:
    """Return a progressive catalog: all published prices work with JS off."""
    def rate_for(slug, price):
        if personal_rates is not None:
            return personal_rates.get((slug, price.mode, price.resolution))
        return _rate(slug, price, fx)

    intro = (
        '<p>Здесь показаны действующие тарифы вашего проекта.</p>' if personal_rates is not None else
        '<p>Выбирайте модель по задаче, сравнивайте режимы и стоимость. '
        'Тарифы для новых клиентов указаны в рублях; действующие тарифы '
        'вашего проекта могут отличаться — проверяйте их в личном кабинете.</p>'
    )
    title = (
        '<div class="catalog-intro">'
        '<span class="eyebrow">MODEL EXPLORER / НЕЙРОНЫЧ API</span>'
        '<h2 class="price-heading">Модели и тарифы</h2>'
        '<nav aria-label="Категории моделей"><a href="/models">Все модели</a> · '
        '<a href="/models/video">Видео</a> · <a href="/models/image">Изображения</a> · '
        '<a href="/models/text">Текст и LLM</a></nav>'
        f'{intro}'
        '<div class="catalog-workflow"><span>01 · Выберите модель</span>'
        '<span>02 · Сверьте режим</span><span>03 · Отправьте запрос</span></div>'
        '</div>'
    )
    if not rows:
        return (
            title
            + '<div class="empty-state"><h3>Приём заказов ещё не открыт.</h3>'
            '<p>Публичных цен пока нет. Изучите документацию, чтобы подготовить интеграцию.</p>'
            f'<a class="button" href="{_escape(docs_href())}">Открыть документацию</a></div>'
        )

    special_rule = ""
    if any(model.slug == EDIT_MODEL and rate.mode == EDIT_MODE for model, rate in rows):
        special_rule = (
            '<aside class="catalog-rule" aria-label="Особенности тарификации Seedance 2.5">'
            '<strong>Seedance 2.5 · видеореференсы</strong>'
            '<p>При наличии входного видео (reference_videos) применяется тариф '
            'режима edit — даже если задача отправлена как reference. '
            'Без входного видео действует обычный тариф default. '
            'Оплачиваемые секунды включают длительность результата и всех входных '
            'видеореференсов по итоговому usage. '
            'Для новых клиентов цена edit фиксируется при публикации тарифа; '
            'условия ранее подключённых клиентов сохраняются.</p>'
            '</aside>'
        )
    counts = Counter(_modality(model.modality)[0] for model, _ in rows)
    model_count = len({model.slug for model, _ in rows})
    controls = (
        '<div class="catalog-summary" aria-label="Сводка каталога">'
        f'<span><strong>{model_count}</strong><small>моделей</small></span>'
        f'<span><strong>{len(rows)}</strong><small>конфигураций</small></span>'
        '<span><strong>₽</strong><small>расчёты в рублях</small></span>'
        '</div>'
        '<div class="catalog-filters" hidden role="group" aria-label="Тип модели">'
        f'<button type="button" class="catalog-filter active" data-kind="all" aria-pressed="true">'
        f'Все <span>{len(rows)}</span></button>'
        f'<button type="button" class="catalog-filter" data-kind="text" aria-pressed="false">'
        f'Текст <span>{counts["text"]}</span></button>'
        f'<button type="button" class="catalog-filter" data-kind="image" aria-pressed="false">'
        f'Изображения <span>{counts["image"]}</span></button>'
        f'<button type="button" class="catalog-filter" data-kind="video" aria-pressed="false">'
        f'Видео <span>{counts["video"]}</span></button>'
        '</div>'
        '<div class="price-tools" hidden>'
        '<label for="price-search">Поиск модели, ID, режима или разрешения'
        '<input id="price-search" type="search" placeholder="Например, seedance или 1080p" '
        'autocomplete="off" aria-controls="price-table" aria-describedby="price-count"></label>'
        '<label class="catalog-sort-label" for="price-sort">Сортировка'
        '<select id="price-sort" aria-controls="price-table">'
        '<option value="name">По названию</option>'
        '<option value="price-asc">Сначала дешевле</option>'
        '<option value="price-desc">Сначала дороже</option>'
        '</select></label>'
        '<button id="clear-search" type="button" class="button">Сбросить</button>'
        '</div>'
        f'<p class="price-count" id="price-count" role="status">Конфигураций: {len(rows)}</p>'
    )
    entries = []
    for model, price in rows:
        kind, label = _modality(model.modality)
        contract = MODELS.get(model.slug)
        endpoint = contract.get("endpoint") if contract else None
        section = {"video": "video", "image": "images", "text": "text"}.get(kind, "models")
        rate = rate_for(model.slug, price)
        mode = (
            "edit · с видеореференсом"
            if model.slug == EDIT_MODEL and price.mode == EDIT_MODE
            else price.mode
        )
        endpoint_html = (
            f'<code class="catalog-endpoint">{_escape(endpoint)}</code>'
            if endpoint else '<span class="muted">Уточняйте в документации</span>'
        )
        model_html = (
            f'<strong class="catalog-model-name">{_escape(model.name)}</strong>'
            f'<code class="catalog-model-id">{_escape(model.slug)}</code>'
        )
        if contract:
            model_html = f'<a href="{_escape(model_path(model.slug))}">{model_html}</a>'
        variant_html = f'<strong>{_escape(mode)}</strong><span>{_escape(price.resolution)}</span>'
        if rate is None:
            price_attribute = ""
            money_html = _PRICE_UNAVAILABLE
        else:
            exact_price = f"{rate:.2f}"
            price_attribute = f'data-price="{exact_price}" '
            money_html = (
                f'<strong class="price-number">{exact_price} ₽</strong>'
                f'<span>{_escape(_unit(price.billing_unit))}</span>'
            )
        docs = _escape(docs_href(f"?lang=ru#{section}", legacy_path="/guide"))
        link_html = f'<a class="catalog-docs-link" href="{docs}">Документация ↗</a>'
        if contract:
            link_html += (
                f'<a class="catalog-docs-link" href="{_escape(docs_href())}?model={_escape(model.slug)}#integrations">'
                'Интеграция ↗</a>'
                f'<a class="catalog-docs-link" href="{_escape(model_path(model.slug))}#playground">Попробовать ↗</a>'
            )
        entries.append(
            f'<tr data-kind="{kind}" data-name="{_escape(model.name.casefold() + " " + model.slug.casefold())}" '
            f'{price_attribute}data-model-slug="{_escape(model.slug)}">'
            f'<td>{model_html}</td>'
            f'<td><span class="catalog-type catalog-type-{kind}">{_escape(label)}</span></td>'
            f'<td class="catalog-variant">{variant_html}</td>'
            f'<td class="catalog-money">{money_html}</td>'
            f'<td class="catalog-api">{endpoint_html}{link_html}</td></tr>'
        )
    table = (
        '<div id="price-table" class="table-scroll catalog-table" tabindex="0" role="region" '
        'aria-label="Доступные модели и розничные цены">'
        '<table><thead><tr>'
        '<th scope="col">Модель / ID</th><th scope="col">Тип</th>'
        '<th scope="col">Режим / разрешение</th><th scope="col">Цена, ₽</th>'
        '<th scope="col">API / справка</th>'
        '</tr></thead><tbody>' + "".join(entries) + '</tbody></table></div>'
        '<div id="no-results" class="empty-state" hidden>'
        '<h3>Совпадений нет</h3>'
        '<p>Смените категорию или поисковый запрос. Сброс вернёт все модели.</p>'
        '</div>'
        '<p class="catalog-footnote">Показаны только публично включённые модели. '
        'Конкретный список доступных вашему аккаунту режимов и персональных тарифов '
        'смотрите в кабинете. '
        'Внешний прайс не является историей фактических списаний.</p>'
    )
    view_switch = (
        '<div class="catalog-view-switch" hidden role="group" aria-label="Вид каталога">'
        '<button type="button" data-catalog-view="directory" aria-pressed="true" '
        'aria-controls="model-directory">Модели</button>'
        '<button type="button" data-catalog-view="table" aria-pressed="false" '
        'aria-controls="price-table">Все тарифы</button></div>'
    ) if directory else ""
    directory_html = _model_directory(rows, rate_for) if directory else ""
    return title + special_rule + controls + view_switch + directory_html + table
