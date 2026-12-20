"""Public model catalog renderer.

Presentation only: model availability and tariff rows come from the database,
not from client-side state, provider metadata, or unreviewed model examples.
"""

from collections import Counter
from decimal import Decimal
from html import escape

from app.api.catalog_locale import catalog_strings
from app.api.seo import model_path
from app.catalog.happywan_pricing import MODEL as HAPPYWAN_MODEL
from app.catalog.models import Model, PartnerPrice
from app.catalog.video_edit_pricing import EDIT_MODE, EDIT_MODEL, published_new_partner_rate, standard_partner_rate
from app.contracts.registry import MODELS
from app.infrastructure.urls import docs_href


def _category_links(suffix: str) -> str:
    if suffix:
        return (
            '<nav aria-label="Model categories"><a href="/models?lang=en">All models</a> · '
            '<a href="/models/video?lang=en">Video</a> · <a href="/models/image?lang=en">Images</a> · '
            '<a href="/models/text?lang=en">Text and LLMs</a></nav>'
        )
    return (
        '<nav aria-label="Категории моделей"><a href="/models">Все модели</a> · '
        '<a href="/models/video">Видео</a> · <a href="/models/image">Изображения</a> · '
        '<a href="/models/text">Текст и LLM</a></nav>'
    )


def _escape(value: object) -> str:
    return escape(str(value), quote=True)


def _unit(value: str, words: dict[str, str]) -> str:
    return {
        "generation": words["generation"],
        "second": words["second"],
        "million_tokens": words["million_tokens"],
    }.get(value, value)


def _modality(modality: str, words: dict[str, str]) -> tuple[str, str]:
    return {
        "video": ("video", words["video"]),
        "image": ("image", words["image"]),
        "llm": ("text", words["text"]),
    }.get(modality, ("other", words["other"]))


def _price_unavailable(words: dict[str, str]) -> str:
    return f'<span class="muted">{words["unavailable"]}</span>'


def _rate(slug: str, price: PartnerPrice, fx: Decimal | None) -> Decimal | None:
    if fx is not None:
        return standard_partner_rate(slug, price, fx)
    return None if slug == HAPPYWAN_MODEL else published_new_partner_rate(price)


def _model_directory(
    rows: list[tuple[Model, PartnerPrice]], fx: Decimal | None, words: dict[str, str], suffix: str,
) -> str:
    """One entry per model; exact tariff configurations remain in the table."""
    grouped: dict[str, list[tuple[Model, PartnerPrice]]] = {}
    for model, price in rows:
        grouped.setdefault(model.slug, []).append((model, price))
    entries = []
    for slug, variants in grouped.items():
        model = variants[0][0]
        _, label = _modality(model.modality, words)
        by_unit: dict[str, Decimal] = {}
        for _, price in variants:
            rate = _rate(slug, price, fx)
            if rate is None:
                continue
            unit = price.billing_unit
            by_unit[unit] = min(by_unit.get(unit, rate), rate)
        prices = "".join(
            f'<span><strong>{words["price_from"]} {rate:.2f} ₽</strong> {_escape(_unit(unit, words))}</span>'
            for unit, rate in sorted(by_unit.items())
        ) or _price_unavailable(words)
        name = f'<h3>{_escape(model.name)}</h3><code>{_escape(slug)}</code>'
        if slug in MODELS:
            url = _escape(model_path(slug) + suffix)
            name = f'<a class="model-directory-name" href="{url}">{name}</a>'
            action = f'<a class="button" href="{url}#playground">{words["try"]} ↗</a>'
        else:
            action = ""
        entries.append(
            f'<li data-model-slug="{_escape(slug)}"><span class="directory-category">{_escape(label)}</span>'
            f'<div class="directory-identity">{name}</div><div class="directory-prices">{prices}</div>'
            f'<div class="directory-action">{action}</div></li>'
        )
    return '<ul id="model-directory" class="model-directory" hidden>' + "".join(entries) + '</ul>'


def render_catalog(
    rows: list[tuple[Model, PartnerPrice]], fx: Decimal | None, *, directory: bool = True, lang: str = "ru",
) -> str:
    """Return a progressive catalog: all published prices work with JS off."""
    words = catalog_strings(lang)
    suffix = "?lang=en" if lang == "en" else ""
    categories = _category_links(suffix)
    title = (
        '<div class="catalog-intro">'
        f'<span class="eyebrow">MODEL EXPLORER / {words["brand"]}</span>'
        f'<h2 class="price-heading">{words["model_title"]}</h2>'
        f"{categories}"
        f'<p>{words["intro"]}</p>'
        f'<div class="catalog-workflow"><span>01 · {words["step1"]}</span>'
        f'<span>02 · {words["step2"]}</span><span>03 · {words["step3"]}</span></div>'
        '</div>'
    )
    if not rows:
        return (
            title
            + f'<div class="empty-state"><h3>{words["empty_title"]}</h3>'
            f'<p>{words["empty_body"]}</p>'
            f'<a class="button" href="{_escape(docs_href(suffix))}">{words["open_docs"]}</a></div>'
        )

    special_rule = ""
    if any(model.slug == EDIT_MODEL and rate.mode == EDIT_MODE for model, rate in rows):
        special_rule = (
            f'<aside class="catalog-rule" aria-label="{words["seedance_label"]}">'
            f'<strong>Seedance 2.5 · {words["seedance_title"]}</strong>'
            f'<p>{words["seedance_rule"]}'
            '</p>'
            '</aside>'
        )
    counts = Counter(_modality(model.modality, words)[0] for model, _ in rows)
    model_count = len({model.slug for model, _ in rows})
    controls = (
        f'<div class="catalog-summary" aria-label="{words["summary"]}">'
        f'<span><strong>{model_count}</strong><small>{words["model_count"]}</small></span>'
        f'<span><strong>{len(rows)}</strong><small>{words["variants_count"]}</small></span>'
        f'<span><strong>₽</strong><small>{words["rubles"]}</small></span>'
        '</div>'
        f'<div class="catalog-filters" hidden role="group" aria-label="{words["type_selector"]}">'
        f'<button type="button" class="catalog-filter active" data-kind="all" aria-pressed="true">'
        f'{words["all"]} <span>{len(rows)}</span></button>'
        f'<button type="button" class="catalog-filter" data-kind="text" aria-pressed="false">'
        f'{words["text"]} <span>{counts["text"]}</span></button>'
        f'<button type="button" class="catalog-filter" data-kind="image" aria-pressed="false">'
        f'{words["image"]} <span>{counts["image"]}</span></button>'
        f'<button type="button" class="catalog-filter" data-kind="video" aria-pressed="false">'
        f'{words["video"]} <span>{counts["video"]}</span></button>'
        '</div>'
        '<div class="price-tools" hidden>'
        f'<label for="price-search">{words["search"]}'
        f'<input id="price-search" type="search" placeholder="{words["search_example"]}" '
        'autocomplete="off" aria-controls="price-table" aria-describedby="price-count"></label>'
        f'<label class="catalog-sort-label" for="price-sort">{words["ordering"]}'
        '<select id="price-sort" aria-controls="price-table">'
        f'<option value="name">{words["by_name"]}</option>'
        f'<option value="price-asc">{words["price_asc"]}</option>'
        f'<option value="price-desc">{words["price_desc"]}</option>'
        '</select></label>'
        f'<button id="clear-search" type="button" class="button">{words["reset"]}</button>'
        '</div>'
        f'<p class="price-count" id="price-count" role="status">{words["variant_count"]}: {len(rows)}</p>'
    )
    entries = []
    integration_root = _escape(docs_href("?lang=en&" if lang == "en" else "?"))
    for model, price in rows:
        kind, label = _modality(model.modality, words)
        contract = MODELS.get(model.slug)
        endpoint = contract.get("endpoint") if contract else None
        section = {"video": "video", "image": "images", "text": "text"}.get(kind, "models")
        rate = _rate(model.slug, price, fx)
        mode = (
            f"edit · {words["with_video"]}"
            if model.slug == EDIT_MODEL and price.mode == EDIT_MODE
            else price.mode
        )
        endpoint_html = (
            f'<code class="catalog-endpoint">{_escape(endpoint)}</code>'
            if endpoint else f'<span class="muted">{words["check_docs"]}</span>'
        )
        model_html = (
            f'<strong class="catalog-model-name">{_escape(model.name)}</strong>'
            f'<code class="catalog-model-id">{_escape(model.slug)}</code>'
        )
        if contract:
            model_html = f'<a href="{_escape(model_path(model.slug) + suffix)}">{model_html}</a>'
        variant_html = f'<strong>{_escape(mode)}</strong><span>{_escape(price.resolution)}</span>'
        if rate is None:
            price_attribute = ""
            money_html = _price_unavailable(words)
        else:
            exact_price = f"{rate:.2f}"
            price_attribute = f'data-price="{exact_price}" '
            money_html = (
                f'<strong class="price-number">{exact_price} ₽</strong>'
                f'<span>{_escape(_unit(price.billing_unit, words))}</span>'
            )
        docs = _escape(docs_href(f"?lang={lang}#{section}", legacy_path="/guide"))
        link_html = f'<a class="catalog-docs-link" href="{docs}">{words["docs"]} ↗</a>'
        if contract:
            link_html += (
                f'<a class="catalog-docs-link" href="{integration_root}model={_escape(model.slug)}#integrations">'
                f'{words["integration"]} ↗</a>'
                f'<a class="catalog-docs-link" href="{_escape(model_path(model.slug) + suffix)}#playground">'
                f'{words["try"]} ↗</a>'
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
        f'aria-label="{words["available"]}">'
        '<table><thead><tr>'
        f'<th scope="col">{words["model_id"]}</th><th scope="col">{words["type"]}</th>'
        f'<th scope="col">{words["mode_resolution"]}</th><th scope="col">{words["price"]}</th>'
        f'<th scope="col">{words["api_reference"]}</th>'
        '</tr></thead><tbody>' + "".join(entries) + '</tbody></table></div>'
        '<div id="no-results" class="empty-state" hidden>'
        f'<h3>{words["no_results"]}</h3>'
        f'<p>{words["no_results_help"]}</p>'
        '</div>'
        f'<p class="catalog-footnote">{words["footnote"]}'
        '</p>'
    )
    view_switch = (
        f'<div class="catalog-view-switch" hidden role="group" aria-label="{words["view"]}">'
        '<button type="button" data-catalog-view="directory" aria-pressed="true" '
        f'aria-controls="model-directory">{words["models"]}</button>'
        '<button type="button" data-catalog-view="table" aria-pressed="false" '
        f'aria-controls="price-table">{words["all_rates"]}</button></div>'
    ) if directory else ""
    directory_html = _model_directory(rows, fx, words, suffix) if directory else ""
    return title + special_rule + controls + view_switch + directory_html + table
