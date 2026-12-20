"""Playground markup. All interactive output uses DOM text, never HTML injection."""
from html import escape
from urllib.parse import urlencode

from app.contracts.registry import MODELS


def playground_return(model: str) -> str:
    """Return only a local, contracted model destination; never an arbitrary URL."""
    if model in MODELS:
        return "/cabinet?" + urlencode({"section": "playground", "model": model})
    return "/cabinet?section=settings"


_COMPOSER_EN = {
    'РАЗРАБОТЧИКАМ': 'FOR DEVELOPERS',
    'Песочница API': 'API Playground',
    'Реальные запросы с текущего баланса. Стоимость списывается по фактическому usage API.': (
        'Requests use your current balance. Final charges reflect actual API usage.'
    ),
    'Загружаем доступные модели…': 'Loading available models…',
    'Запрос': 'Request',
    'Модель': 'Model',
    'API-ключ (только название)': 'API key (name only)',
    'Метод API': 'API method',
    'Задание': 'Prompt',
    'Опишите задачу': 'Describe what to generate',
    'Сначала рассчитайте стоимость.': 'Calculate an estimate first.',
    'Рассчитать стоимость': 'Calculate estimate',
    'Отправить платный запрос': 'Send paid request',
    'Новый запрос': 'New request',
    ("Повтор отправки использует тот же idempotency key. Для новой генерации нажмите «Новый запрос».\n"
     "После закрытия страницы статус и расходы доступны в «Запросах»."): (
        "Retrying uses the same idempotency key. Select New request for a separate generation.\n"
        "You can view status and charges in Request history after closing this page."
    ),
}


def playground_view(csrf: str, *, model: str = "", embedded: bool = False, language: str = "ru") -> str:
    english = language == "en"

    def label(value: str) -> str:
        return _COMPOSER_EN.get(value, value) if english else value

    heading = "h2" if embedded else "h1"
    history_tail = "&amp;lang=en" if english else ""
    history_label = "Request history →" if english else "История и расходы →"
    curl_hint = (
        "Set NEIRONYCH_API_KEY on your machine." if english
        else "Укажите свой ключ в переменной NEIRONYCH_API_KEY на своей машине."
    )
    description = label("Реальные запросы с текущего баланса. Стоимость списывается по фактическому usage API.")
    retry_hint = label(
        "Повтор отправки использует тот же idempotency key. Для новой генерации нажмите «Новый запрос».\n"
        "После закрытия страницы статус и расходы доступны в «Запросах»."
    )
    return f'''
<meta name="playground-csrf" content="{escape(csrf, quote=True)}">
<link rel="stylesheet" href="/ui/playground.css?v=3">
<script src="/ui/playground.js?v=6" defer></script>
<div class="page-heading"><div><p class="eyebrow">{label("РАЗРАБОТЧИКАМ")}</p>
<{heading}>{label("Песочница API")}</{heading}>
<p class="page-description">{description}</p>
</div><a class="button button-secondary" href="/cabinet?section=logs{history_tail}">{history_label}</a></div>
<p id="pg-status" role="status" aria-live="polite">{label("Загружаем доступные модели…")}</p>
<div class="pg-grid" id="pg-app" data-model="{escape(model, quote=True)}" hidden>
<section class="panel pg-panel"><h2>{label("Запрос")}</h2>
<form id="pg-form">
<label>{label("Модель")}<select id="pg-model" required></select></label>
<label>{label("API-ключ (только название)")}<select id="pg-key" required></select></label>
<label>{label("Метод API")}<select id="pg-protocol" required></select></label>
<p id="pg-effective-method" class="hint" aria-live="polite"></p>
<label>{label("Задание")}<textarea id="pg-prompt" rows="4" required
 placeholder="{label("Опишите задачу")}"></textarea></label>
<div id="pg-fields"></div>
<div id="pg-references"></div>
<p id="pg-estimate" aria-live="polite">{label("Сначала рассчитайте стоимость.")}</p>
<div class="pg-actions">
<button type="button" id="pg-quote" class="button button-secondary">{label("Рассчитать стоимость")}</button>
<button type="submit" id="pg-run" class="button button-primary" disabled>{label("Отправить платный запрос")}</button>
<button type="button" id="pg-new" class="button button-secondary">{label("Новый запрос")}</button></div>
<p class="hint">{retry_hint}</p>
</form></section>
<section class="panel pg-panel"><h2>{"Result" if english else "Результат"}</h2><p id="pg-result-status" role="status">
{"No request submitted yet." if english else "Запрос ещё не отправлен."}</p>
<div id="pg-preview"></div>
<h3>{"JSON request" if english else "JSON-запрос"}</h3><pre id="pg-request" tabindex="0"></pre>
<h3>{"JSON response" if english else "JSON-ответ"}</h3><pre id="pg-response" tabindex="0"></pre>
<h3>curl</h3><p class="hint">
{curl_hint}</p>
<pre id="pg-curl" tabindex="0"></pre></section></div>
'''
