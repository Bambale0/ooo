"""Partner-safe model reference shared by Telegram and web integration screens."""

import asyncio
import json
from dataclasses import dataclass
from functools import lru_cache
from html import escape
from urllib.parse import urlencode

from fastapi import HTTPException, Response
from sqlalchemy import and_, or_, select

from app.api.native_video_reference import EXAMPLES as NATIVE_VIDEO_EXAMPLES
from app.api.native_video_reference import LIMITS as NATIVE_VIDEO_LIMITS
from app.api.partner_reference import EXAMPLES as MEDIA_EXAMPLES
from app.api.partner_reference import VIDEO_LIMITS, nano3_8k_examples
from app.api.text_reference import EXAMPLES as TEXT_EXAMPLES
from app.api.text_reference import PUBLIC_TEXT_MODELS
from app.catalog.models import Model, PartnerModelGrant
from app.contracts.registry import GEMINI_PROTOCOL, MODELS, image_reference_limit, validate_request
from app.infrastructure.urls import docs_url

CATEGORY_LABELS = {"chat": "Текст", "image": "Изображения", "video": "Видео"}
TEXT_FIELDS = {
    "context_tokens": "Контекст, токенов",
    "max_input_tokens": "Максимум входных токенов",
    "max_output_tokens": "Максимум выходных токенов",
    "default_output_tokens": "Выходных токенов по умолчанию",
    "images": "Анализ изображений",
    "efforts": "Уровни рассуждений",
    "default_effort": "Уровень рассуждений по умолчанию",
    "effort_aliases": "Преобразование уровней рассуждений",
    "thinking": "Режим рассуждений",
}
IMAGE_FIELDS = {
    "frame": "Параметр размера",
    "resolutions": "Разрешения",
    "default_resolution": "Разрешение по умолчанию",
    "aspect_ratios": "Соотношения сторон",
    "default_aspect_ratio": "Соотношение сторон по умолчанию",
    "quality": "Уровни качества",
    "default_quality": "Качество по умолчанию",
    "max_outputs": "Максимум изображений в ответе",
    "max_references": "Максимум входных изображений",
    "max_reference_mb": "Максимальный общий размер входных файлов, MiB",
    "response_formats": "Форматы ответа",
    "max_size_edge": "Максимальная сторона, пикселей",
    "request_fields": "Поля запроса",
    "output_format": "Формат файла",
}


async def documented_models(db, partner_id=None):
    """Public contracts, plus explicitly granted restricted models for this partner."""
    query = select(Model)
    if partner_id is None:
        query = query.where(Model.status == "production")
    else:
        query = query.outerjoin(
            PartnerModelGrant,
            and_(
                PartnerModelGrant.model_id == Model.id,
                PartnerModelGrant.partner_id == partner_id,
                PartnerModelGrant.revoked_at.is_(None),
            ),
        ).where(or_(Model.status == "production", and_(
            Model.status == "restricted", PartnerModelGrant.id.is_not(None),
        )))
    rows = (await db.execute(query.order_by(Model.modality, Model.name, Model.id))).scalars().all()
    return [row for row in rows if row.slug in MODELS]


@dataclass(frozen=True)
class ModelDocument:
    slug: str
    name: str
    base_url: str
    category: str
    endpoint: str
    details: tuple[str, ...]
    examples: tuple

    @property
    def guide_url(self):
        anchor = {"chat": "text", "image": "images", "video": "video"}[self.category]
        return docs_url(f"#{anchor}", base_url=self.base_url)


def _display(value):
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _details(slug, entry):
    category = entry["category"]
    if category == "chat":
        profile = PUBLIC_TEXT_MODELS.get(slug, {})
        lines = tuple(f"{label}: {_display(profile[key])}" for key, label in TEXT_FIELDS.items() if key in profile)
        if slug == "gpt-6.3-astra":
            lines += (
                "Контекст: 1 050 000 токенов; вход до 922 000; выход до 128 000.",
                "Вход: текст и изображения. Выход: текст. Уровни: low, medium, high, xhigh, max.",
                "Responses: stream: false (JSON) или true (SSE); поддерживаются клиентские функции.",
                "Chat Completions: без стриминга и инструментов; лимит задаётся max_completion_tokens.",
                "Рассуждения учитываются в выходных токенах. При priority (fast) тариф каждого токена удваивается.",
                "Свыше 272 000 входных токенов: вход и кэш ×2, выход ×1,5; коэффициенты перемножаются.",
            )
        return lines
    if category == "image":
        profile = entry.get("image", {})
        lines = [f"{label}: {_display(profile[key])}" for key, label in IMAGE_FIELDS.items() if key in profile]
        if entry.get("token_image"):
            lines.append("Оплата по фактическим входным и выходным токенам, не за изображение.")
            lines.append("Начальный режим: 1024x1024, quality=low, n=1, b64_json, без референсов.")
        if not profile:
            # Only public tier labels, never procurement amounts or metadata.
            tiers = ", ".join(tier["label"] for tier in entry["procurement"]["tiers"])
            lines.append(f"Классы разрешений: {tiers}")
            lines.append(f"Лимит входных изображений в JSON на уровне API: {image_reference_limit(slug)}")
            if slug.startswith("gpt-image"):
                lines.append("Параметр size: auto или WIDTHxHEIGHT; response_format: b64_json или url.")
            elif slug.startswith("nano-"):
                lines.append("Параметры resolution, aspect_ratio; response_format: b64_json.")
            else:
                lines.append("Параметр resolution; response_format: b64_json или url.")
            lines.append("Для редактирования используйте /v1/images/edits и сверяйте ограничения режима.")
        if slug == "nano-banana-3" and nano3_8k_examples():
            lines.append(
                "8K: укажите resolution: 8k в генерации или редактировании, если режим есть в тарифах. "
                "Оценка провайдера: около 3–4 минут, не гарантия. "
                "Оплата за каждое возвращённое изображение; проверьте размеры файла после получения."
            )
        for size in profile.get("output_sizes", profile.get("sizes", [])):
            lines.append(f"{size['aspect_ratio']}: {_display(size['pixels'])}")
        return tuple(lines)
    if profile := entry.get("video_text_profile"):
        return (
            f"Длительность: {profile['min_duration']}–{profile['max_duration']} с",
            "Разрешения: " + ", ".join(t["label"] for t in entry["procurement"]["tiers"]),
            "Соотношения сторон: " + ", ".join(profile["aspect_ratios"]),
            "Доступен text-to-video; референсы и редактирование пока не поддерживаются.",
            "Итоговое списание по подтверждённой длительности.",
        )
    if slug in NATIVE_VIDEO_LIMITS:
        return (NATIVE_VIDEO_LIMITS[slug][0],)
    for name, duration, resolution, refs in VIDEO_LIMITS:
        if name == slug:
            return (
                f"Длительность результата: {duration} с",
                f"Разрешения: {resolution}",
                f"Лимиты референсов (изображения / видео / аудио / всего): {refs}",
            )
    return ()


def _examples(slug, entry):
    endpoint = entry.get("public_endpoint", entry["endpoint"]).removeprefix("/v1/")
    if entry["category"] == "chat":
        prompt = "Explain a database transaction in two sentences."
        minimal = {"model": slug, "input": prompt} if endpoint == "responses" else {
            "model": slug, "messages": [{"role": "user", "content": prompt}],
        }
        if endpoint == GEMINI_PROTOCOL:
            minimal = {"model": slug, "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                       "generationConfig": {"maxOutputTokens": 512}}
        if endpoint == "messages":
            minimal["max_tokens"] = 512
        candidates = [(endpoint, minimal)]
        if slug == "gpt-6.3-astra":
            minimal.update(stream=True, max_output_tokens=64, reasoning={"effort": "low"})
            candidates.append(("chat/completions", {
                "model": slug, "messages": [{"role": "user", "content": prompt}],
                "max_completion_tokens": 128,
            }))
        candidates += [(ex["protocol"], ex["body"]) for ex in TEXT_EXAMPLES
                       if ex["body"].get("model") == slug and ex["protocol"] == endpoint]
    else:
        minimal = {"model": slug, "prompt": "A ceramic cup on a plain blue background"}
        if entry.get("token_image"):
            minimal.update(size="1024x1024", quality="low", n=1, response_format="b64_json")
        if entry["category"] == "video":
            minimal["prompt"] = "A slow camera move around a ceramic cup"
            minimal["duration"] = 5
            if profile := entry.get("video_text_profile"):
                minimal["resolution"] = profile["default_resolution"]
                minimal["aspect_ratio"] = profile["default_aspect_ratio"]
        candidates = [(endpoint, minimal)]
        candidates += [(protocol, body) for protocol, body in MEDIA_EXAMPLES.values() if body.get("model") == slug]
        if slug == "nano-banana-3":
            candidates += nano3_8k_examples()
        candidates += [(endpoint, body) for body in NATIVE_VIDEO_EXAMPLES.get(slug, [])]
    valid = []
    for protocol, body in candidates:
        try:
            checked = validate_request(protocol, body)
        except ValueError:
            continue
        if (protocol, checked) not in valid:
            valid.append((protocol, checked))
    if not valid:
        raise ValueError("model_document_example_missing")
    return tuple(valid)


def model_document(slug: str, name: str, base_url: str) -> ModelDocument:
    entry = MODELS[slug]
    return ModelDocument(
        slug, name, base_url.rstrip("/"), entry["category"], entry.get("public_endpoint", entry["endpoint"]),
        _details(slug, entry), _examples(slug, entry),
    )


def _result_instructions(doc):
    if doc.category == "video":
        return (
            "HTTP 202: сохраните request_id. Проверяйте GET /v1/videos/{request_id} каждые 10–15 секунд. "
            "При done скачайте GET /v1/videos/{request_id}/content с авторизацией. "
            "При failed или expired завершите задачу с ошибкой. Не создавайте новую генерацию при timeout."
        )
    if doc.category == "image":
        return (
            "HTTP 200: обработайте data[]; декодируйте b64_json или скачайте файл по url. "
            "Ссылки временные. Не передавайте API-ключ на внешние адреса. "
            "Сохраните X-Request-Id для восстановления ответа."
        )
    if doc.endpoint.endswith("/gemini/generateContent"):
        return ("HTTP 200: обработайте candidates[].content.parts[] и usageMetadata. "
                "Кешированные токены включены в promptTokenCount, thoughtsTokenCount оплачивается как выход. "
                "Текущий маршрут — синхронный JSON без SSE.")
    if doc.slug == "gpt-6.3-astra":
        return (
            "Responses: HTTP 200 application/json по умолчанию, статус и usage в теле. "
            "Для SSE сохраняйте границы событий и аргументы "
            "клиентских функций; статус и usage берите из response.completed или response.incomplete. "
            "Если пришла ошибка или поток прервался, не отправляйте новую генерацию автоматически. "
            "Chat Completions: HTTP 200 application/json; обработайте choices[].message и usage."
        )
    if doc.endpoint.endswith("/responses"):
        return "HTTP 200: извлеките output_text из блоков output[].content[]. Проверьте status и usage."
    if doc.endpoint.endswith("/messages"):
        return "HTTP 200: обработайте текстовые блоки content[], stop_reason и usage."
    return "HTTP 200: обработайте choices[].message.content, finish_reason и usage."


def manual_markdown(doc):
    lines = [
        f"# {doc.name}", f"Model ID: {doc.slug}", f"Категория: {CATEGORY_LABELS[doc.category]}",
        f"Базовый URL: {doc.base_url}", f"Основной метод: POST {doc.endpoint}", "",
        "## Авторизация",
        "Authorization: Bearer <PARTNER_API_KEY>",
        "Content-Type: application/json",
        "Idempotency-Key: <unique-request-key>",
        "Храните ключ на сервере. Сохраните тело запроса и уникальный ключ идемпотентности "
        "до отправки; при повторе той же операции используйте тот же ключ.", "",
        "## Параметры и ограничения",
        *(doc.details or ("Дополнительные характеристики не подтверждены. Используйте основной пример.",)),
        "", "## Примеры запросов",
    ]
    for protocol, body in doc.examples:
        lines.extend([f"POST /v1/{protocol}", "```json", json.dumps(body, ensure_ascii=False, indent=2), "```"])
    lines.extend([
        "", "## Получение результата", _result_instructions(doc), "",
        "## Ошибки и повторные запросы",
        "401/403: проверьте доступ и ключ. 402: проверьте доступный баланс. "
        "422: исправьте параметры. 429: учитывайте Retry-After. При сетевой ошибке или 5xx "
        "не меняйте Idempotency-Key автоматически. Для нового запроса создайте новый ключ.",
        "", "## Актуальные сведения",
        f"Документация: {doc.guide_url}",
        f"Каталог и тарифы: {doc.base_url}/prices",
        f"Доступность: GET {doc.base_url}/v1/models",
        "Примеры проверяются локальным контрактом API. Доступность конкретного тарифа и режима зависит "
        "от действующих цен, возможностей маршрута и доступа аккаунта.",
    ])
    return "\n".join(lines)


def agent_instructions(doc):
    protocol, _ = doc.examples[0]
    examples = "\n\n".join(
        f"POST /v1/{method}\n```json\n{json.dumps(body, ensure_ascii=False, indent=2)}\n```"
        for method, body in doc.examples
    )
    details = "\n".join(f"- {line}" for line in doc.details) or "- Дополнительные параметры не подтверждены."
    return (
        f"# Задача: интегрировать {doc.slug} через API Нейроныча\n\n"
        "Изучи существующий проект и его инструкции. Реализуй интеграцию в действующей архитектуре, "
        "не переписывай несвязанный код.\n\n"
        f"Base URL: {doc.base_url}\nModel ID: {doc.slug}\nPOST /v1/{protocol}\n"
        f"Справочник: {doc.guide_url}\nТарифы: {doc.base_url}/prices\n\n"
        "## Контракт\n"
        "- Проверь доступность через GET /v1/models или доступ аккаунта к закрытой модели. "
        "Сверь доступные тарифы и режимы с каталогом; контракт сам по себе не открывает платный маршрут.\n"
        "- Храни NEIRONYCH_API_KEY в переменной окружения или secrets manager; не включай ключ в код, "
        "логи, браузер или промпт.\n"
        "- Заголовки: Authorization: Bearer <PARTNER_API_KEY>, Content-Type: application/json, "
        "Idempotency-Key (8–160 символов). Сохрани ключ и тело до отправки; не меняй их при повторе операции.\n"
        f"{details}\n\n"
        f"## Примеры JSON\n{examples}\n\n"
        f"## Обработка ответа\n{_result_instructions(doc)}\n\n"
        "## Требования к реализации\n"
        "- Настраиваемые base URL и model ID, конечные таймауты, ограниченные retries с backoff, "
        "обработка 401/402/403/422/429/5xx. При 429 учитывай Retry-After.\n"
        "- После неоднозначной ошибки восстанови статус или исходный ответ с тем же ключом. "
        "Не создавай дублирующие платные задачи. Сохраняй request_id и безопасные диагностические данные.\n"
        "- Не выдумывай параметры, лимиты, цену и возможности модели; сверяй их с актуальным справочником. "
        "Не отправляй ключ на внешние URL.\n"
        "- Добавь тесты успешного ответа, ошибок, повторов и таймаута; используй mocks, "
        "платный live-тест запускай только с разрешения владельца. Покажи изменённые файлы и результаты тестов.\n"
    )


@lru_cache(maxsize=64)
def _pdf_cached(name, markdown):
    from app.api.model_pdf import build_pdf

    return build_pdf(name, markdown)


def render_model_pdf(doc):
    return _pdf_cached(doc.name, manual_markdown(doc))


def _astra_openapi(doc):
    paths = {}
    for method, example in doc.examples:
        streaming = method == "responses"
        cap = "max_output_tokens" if streaming else "max_completion_tokens"
        required = ["model", "input"] if streaming else ["model", "messages"]
        schema = {
            "type": "object", "required": required,
            "properties": {
                "model": {"const": doc.slug},
                "stream": {"type": "boolean", "default": False} if streaming else {"const": False},
                cap: {"type": "integer", "minimum": 1, "maximum": 128000},
            },
        }
        if streaming:
            schema["properties"]["input"] = {"oneOf": [{"type": "string"}, {"type": "array"}]}
            schema["properties"]["tools"] = {
                "type": "array", "items": {"type": "object", "required": ["type", "name"],
                                          "properties": {"type": {"const": "function"}, "name": {"type": "string"}}},
            }
        else:
            schema["properties"]["messages"] = {"type": "array"}
            schema["not"] = {"anyOf": [{"required": [name]} for name in
                                       ("tools", "tool_choice", "functions", "function_call")]}
        response_content = {"application/json": {"schema": {"type": "object"}}}
        if streaming:
            response_content["text/event-stream"] = {"schema": {"type": "string"}}
        paths[f"/v1/{method}"] = {"post": {
            "summary": f"{doc.name}: {'native JSON or SSE' if streaming else 'non-streaming JSON, no tools'}",
            "parameters": [{"name": "Idempotency-Key", "in": "header", "required": True,
                            "schema": {"type": "string", "minLength": 8, "maxLength": 160}}],
            "requestBody": {"required": True, "content": {"application/json": {
                "schema": schema, "example": example,
            }}},
            "responses": {
                "200": {"description": "Native response", "content": response_content},
                "422": {"description": "Request failed validation"},
            },
        }}
    return {
        "openapi": "3.1.0", "info": {"title": doc.name, "version": "1.0.0"},
        "servers": [{"url": doc.base_url}], "paths": paths,
        "components": {"securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}},
        "security": [{"bearerAuth": []}],
    }


async def model_download(rows, slug, base_url, output):
    selected = next((row for row in rows if row.slug == slug), None)
    if selected is None:
        raise HTTPException(404, "model_not_available")
    doc = model_document(selected.slug, selected.name, base_url)
    if output == "pdf":
        data = await asyncio.to_thread(render_model_pdf, doc)
        extension, media_type = "api.pdf", "application/pdf"
    elif output == "agent":
        data = agent_instructions(doc).encode("utf-8")
        extension, media_type = "agent.md", "text/markdown"
    elif output == "openapi" and doc.slug == "gpt-6.3-astra":
        data = json.dumps(_astra_openapi(doc), ensure_ascii=False, indent=2).encode("utf-8")
        extension, media_type = "openapi.json", "application/json"
    else:
        raise HTTPException(400, "invalid_document_format")
    return Response(
        data, media_type=media_type, headers={
            "Content-Disposition": f'attachment; filename="{doc.slug}-{extension}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def model_link(root, slug, **extra):
    return root + "&" + urlencode({"model": slug, **extra})


def render_model_selection(rows, base_url, root, slug="", *, lang="ru"):
    selected = next((row for row in rows if row.slug == slug), None)
    if selected is None:
        parts = ['<section id="integrations"><h2>Интеграция моделей / Model integration</h2>',
                 '<p>Выберите модель, затем способ интеграции: PDF или инструкция для ИИ.</p>']
        for category, label in CATEGORY_LABELS.items():
            items = [row for row in rows if MODELS[row.slug]["category"] == category]
            if items:
                parts.append(f"<h3>{label}</h3><ul>")
                parts.extend(
                    f'<li><a href="{escape(model_link(root, row.slug), quote=True)}#integrations">'
                    f'{escape(row.name)}</a> '
                    f'<code>{escape(row.slug)}</code></li>' for row in items
                )
                parts.append("</ul>")
        if not rows:
            parts.append("<p>Нет доступных моделей.</p>")
        parts.append("</section>")
        return "".join(parts)
    doc = model_document(selected.slug, selected.name, base_url)
    pdf_url = escape(model_link(root, slug, format="pdf"), quote=True)
    agent_url = escape(model_link(root, slug, format="agent"), quote=True)
    openapi = ""
    if slug == "gpt-6.3-astra":
        url = escape(model_link(root, slug, format="openapi"), quote=True)
        openapi = f' <a class="button button-secondary" href="{url}">OpenAPI JSON</a>'
    return (
        f'<section id="integrations"><a href="{escape(root, quote=True)}#integrations">← Все модели</a>'
        f'<h2>{escape(doc.name)}</h2><p>Model ID: <code>{escape(doc.slug)}</code></p>'
        '<h3>Ручная интеграция</h3><p>API-контракт, примеры запросов и правила обработки ответов.</p>'
        f'<p><a class="button button-secondary" href="{pdf_url}">Скачать PDF</a>{openapi}</p>'
        '<h3>Интеграция через ИИ</h3><p>Скопируйте инструкцию в своего агента или скачайте Markdown.</p>'
        '<p><button class="copy-button" type="button" data-copy-target="model-agent-instructions">'
        'Скопировать инструкцию для ИИ</button> '
        f'<a class="button button-secondary" href="{agent_url}">Скачать .md</a></p>'
        f'<pre><code id="model-agent-instructions">{escape(agent_instructions(doc))}</code></pre></section>'
    )
