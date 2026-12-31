"""Curated partner inference reference; never serialize the private catalog here."""

import json
from html import escape
from importlib.resources import files

from app.api.text_reference import render_text_reference

# These exact bodies are rendered and exercised against the request validator.
EXAMPLES = {
    "image": (
        "images/generations",
        {
            "model": "gpt-image-2",
            "prompt": "A ceramic cup on a plain blue background",
            "n": 1,
            "size": "1024x1024",
            "response_format": "b64_json",
        },
    ),
    "image-edit": (
        "images/edits",
        {
            "model": "gpt-image-2",
            "prompt": "Change the background to blue",
            "images": [{"image_url": "https://media.example.com/cup.png"}],
            "n": 1,
            "response_format": "b64_json",
        },
    ),
    "image-nano-2": (
        "images/generations",
        {
            "model": "nano-banana-2",
            "prompt": "A cinematic mountain panorama",
            "resolution": "4k",
            "aspect_ratio": "16:9",
            "n": 1,
            "response_format": "b64_json",
        },
    ),
    "image-nano-3": (
        "images/generations",
        {
            "model": "nano-banana-3", "prompt": "A ceramic cup", "resolution": "4k",
            "aspect_ratio": "16:9", "n": 1, "response_format": "b64_json",
        },
    ),
    "image-nano-3-edit": (
        "images/edits",
        {
            "model": "nano-banana-3", "prompt": "Change the background to blue",
            "images": [{"image_url": "https://media.example.com/cup.png"}],
            "resolution": "2k", "n": 1, "response_format": "url",
        },
    ),
    "image-muse": (
        "images/generations",
        {"model": "muse-image-2", "prompt": "A ceramic cup", "resolution": "1k",
         "aspect_ratio": "1:1", "n": 1, "response_format": "b64_json", "output_format": "png"},
    ),
    "image-muse-edit": (
        "images/edits",
        {"model": "muse-image-2", "prompt": "Change the background to blue",
         "images": [{"image_url": "https://media.example.com/cup.png"}],
         "size": "2688x1520", "n": 1, "response_format": "url", "output_format": "jpeg"},
    ),
    "image-nano-pro": (
        "images/generations",
        {
            "model": "nano-banana-pro",
            "prompt": "A cinematic mountain panorama",
            "resolution": "4k",
            "aspect_ratio": "21:9",
            "n": 1,
            "response_format": "b64_json",
        },
    ),
    "image-seedream55": (
        "images/generations",
        {
            "model": "seedream-5.5",
            "prompt": "A cinematic landscape at sunrise",
            "resolution": "2k",
            "aspect_ratio": "16:9",
            "n": 1,
            "response_format": "b64_json",
        },
    ),
    "image-seedream55-edit": (
        "images/edits",
        {
            "model": "seedream-5.5",
            "prompt": "Change the background to blue",
            "images": [{"image_url": "https://media.example.com/reference.png"}],
            "resolution": "2k",
            "n": 1,
        },
    ),
    "image-seedream-pro": (
        "images/generations",
        {
            "model": "seedream-5.0-pro",
            "prompt": "A ceramic cup on a plain background",
            "resolution": "2k",
            "aspect_ratio": "16:9",
            "n": 1,
            "response_format": "b64_json",
        },
    ),
    "image-seedream-pro-edit": (
        "images/edits",
        {
            "model": "seedream-5.0-pro",
            "prompt": "Change the cup color to green",
            "images": [{"image_url": "https://media.example.com/cup.png"}],
            "resolution": "2k",
            "n": 1,
        },
    ),
    "image-sunburst": (
        "images/generations",
        {
            "model": "gpt-image-2.5-sunburst",
            "prompt": "A cinematic mountain panorama",
            "size": "3840x2160",
            "quality": "high",
            "n": 1,
            "response_format": "b64_json",
        },
    ),
    "image-gpt-26": (
        "images/generations",
        {
            "model": "gpt-image-2.6-flare",
            "prompt": "A ceramic cup on a plain blue background",
            "size": "2048x1152",
            "quality": "max",
            "n": 1,
            "response_format": "b64_json",
        },
    ),
    "image-gpt-26-edit": (
        "images/edits",
        {
            "model": "gpt-image-2.6-sunburst",
            "prompt": "Change the cup color to green",
            "images": [{"image_url": "https://media.example.com/cup.png"}],
            "size": "1440x1440",
            "quality": "xhigh",
            "n": 1,
            "response_format": "b64_json",
        },
    ),
    "video-flash": (
        "videos/generations",
        {
            "model": "seedance-2.5-flash",
            "prompt": "A train approaching through the mist",
            "duration": 5,
            "resolution": "720p",
            "aspect_ratio": "16:9",
        },
    ),
    "video-flash-edit": (
        "videos/generations",
        {
            "model": "seedance-2.5-flash",
            "prompt": "Turn the daylight into sunset",
            "omni_reference_task_type": "edit",
            "reference_videos": [{"url": "https://media.example.com/source.mp4"}],
            "resolution": "720p",
        },
    ),
    "video-reference": (
        "videos/generations",
        {
            "model": "seedance-2.5",
            "prompt": "Animate the image in @Image 1 with a gentle camera move.",
            "reference_images": [{"url": "https://media.example.com/reference.jpg"}],
            "duration": 4,
            "resolution": "480p",
            "aspect_ratio": "9:16",
        },
    ),
    "video-frames": (
        "videos/generations",
        {
            "model": "seedance-2.5",
            "prompt": "A smooth camera move between the frames",
            "start_image": {"url": "https://media.example.com/start.jpg"},
            "end_image": {"url": "https://media.example.com/end.jpg"},
            "duration": 4,
            "resolution": "720p",
            "aspect_ratio": "adaptive",
        },
    ),
    "video-edit": (
        "videos/generations",
        {
            "model": "seedance-2.5",
            "prompt": "Replace the sky in @Video 1 with a sunset",
            "reference_videos": [{"url": "https://media.example.com/source.mp4"}],
            "omni_reference_task_type": "edit",
            "duration": -1,
            "resolution": "720p",
            "aspect_ratio": "adaptive",
        },
    ),
    "video-extend": (
        "videos/generations",
        {
            "model": "seedance-2.5",
            "prompt": "Continue @Video 1 forward as the camera rises above the forest",
            "reference_videos": [{"url": "https://media.example.com/source.mp4"}],
            "omni_reference_task_type": "extend",
            "duration": 5,
            "resolution": "720p",
        },
    ),
    "video-draft": (
        "videos/generations",
        {
            "model": "seedance-2.5",
            "prompt": "Preview a slow aerial shot over a foggy forest",
            "duration": 5,
            "draft": True,
        },
    ),
    "video-draft-full": (
        "videos/generations",
        {
            "model": "seedance-2.5",
            "draft_task": {"id": "11111111-1111-4111-8111-111111111111"},
        },
    ),
}

# Public contract limits, deliberately independent of procurement/pricing metadata.
VIDEO_LIMITS = (
    ("gemini-omni-1.2-flash", "3–15", "720p, 1080p, 4k", "0 / 0 / 0 / 0"),
    ("kling-3.0", "3–15", "720p, 1080p, 4k", "0 / 0 / 0 / 0"),
    ("kling-4.0-flash", "3–20", "720p", "0 / 0 / 0 / 0"),
    ("magi-2", "4–30", "1080p", "0 / 0 / 0 / 0"),
    ("seedance-2.6", "4–30", "720p, 1080p, 4k", "30 / 10 / 10 / 50"),
    ("seedance-2.6-flash", "4–30", "720p, 1080p", "10 / 5 / 5 / 20"),
    ("seedance-2.5-flash", "4–30", "480p, 720p", "10 / 5 / 5 / 20"),
    ("seedance-2.5", "4–30", "480p, 720p, 1080p", "30 / 10 / 10 / 50"),
    ("seedance-2.5-self-developed-nsfw", "4–30", "720p, 1080p", "30 / 10 / 10 / 50"),
    ("seedance-2.0", "4–15", "480p, 720p, 1080p, 4k", "9 / 3 / 3 / 12"),
    ("seedance-2.0-self-developed-nsfw", "4–15", "720p, 1080p, 4k", "9 / 3 / 3 / 12"),
    ("seedance-2.0-mini", "4–15", "480p, 720p", "9 / 3 / 3 / 12"),
    ("seedance-2.0-fast", "4–15", "480p, 720p", "9 / 3 / 3 / 12"),
    ("minimax-h3", "4–15", "768p, 2k", "9 / 3 / 3 / 15"),
    ("wan-3", "2–30", "480p, 720p, 1080p", "10 / 5 / 5 / 20"),
    ("grok-imagine-video-1.5", "1–15", "480p, 720p, 1080p", "7 / 0 / 0 / 7"),
)


def code(value):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, indent=2)
    return "<pre><code>" + escape(value) + "</code></pre>"


def table(headers, rows):
    return (
        '<div class="table-scroll"><table><thead><tr>'
        + "".join("<th>" + escape(str(h)) + "</th>" for h in headers)
        + "</tr></thead><tbody>"
        + "".join("<tr>" + "".join("<td>" + escape(str(c)) + "</td>" for c in row) + "</tr>" for row in rows)
        + "</tbody></table></div>"
    )


def nano3_resolutions() -> tuple[str, ...]:
    from app.contracts.registry import MODELS

    return tuple(MODELS["nano-banana-3"]["image"]["resolutions"])


def nano3_8k_examples():
    if "8k" not in nano3_resolutions():
        return ()
    return tuple(
        (protocol, {**body, "resolution": "8k", "response_format": "url"})
        for protocol, body in (EXAMPLES["image-nano-3"], EXAMPLES["image-nano-3-edit"])
    )


def render_reference(base_url: str, lang: str, *, video_models: set[str] | None = None) -> str:
    def t(ru, en):
        return ru if lang == "ru" else en

    def p(ru, en):
        return "<p>" + escape(t(ru, en)) + "</p>"

    def heading(anchor, ru, en):
        return f'<h2 id="{anchor}">{escape(t(ru, en))}</h2>'

    def params(rows):
        return table(
            (t("Параметр", "Parameter"), t("Тип и обязательность", "Type / required"), t("Описание", "Rules")), rows
        )

    def example(name):
        protocol, body = EXAMPLES[name]
        return code(f"POST /v1/{protocol}") + code(body)

    body = p(
        "Документация API Нейроныча. В справочнике описаны методы API, параметры запросов, форматы ответов и "
        "правила обработки ошибок. "
        "Для выполнения генерации необходимы действующий API-ключ, доступная модель и достаточный баланс.",
        "Neironych API · Contract reviewed 2026-09-28. This reference covers generation requests, parameters and "
        "responses. Obtain a key through partner onboarding. Generations require an active key, an enabled model "
        "and sufficient balance.",
    )
    anchors = [
        ("connect", "Подключение и авторизация", "Connection"),
        ("balance", "Баланс", "Balance"),
        ("models", "Модели", "Models"),
        ("text", "Текст", "Text"),
        ("images", "Изображения", "Images"),
        ("video", "Видео", "Video"),
        ("uploads", "Загрузка референса", "Reference upload"),
        ("python", "Пример интеграции на Python", "Complete Python example"),
        ("errors", "Ошибки и повторные запросы", "Errors and repeated requests"),
    ]
    body += (
        '<nav class="contents">'
        + " · ".join(f'<a href="#{anchor}">{escape(t(ru, en))}</a>' for anchor, ru, en in anchors)
        + "</nav>"
    )
    body += heading("connect", "Подключение и авторизация", "Connection") + code(base_url)
    body += code(
        "Authorization: Bearer <PARTNER_API_KEY>\nContent-Type: application/json\n"
        "Idempotency-Key: <unique-request-key>\nX-Client-Request-Id: <your-task-id>"
    )
    body += p(
        "Базовый URL указан без префикса /v1. Добавляйте полный путь к нужному методу. Все операции, кроме GET "
        "/v1/models, "
        "требуют авторизации. Вместо Authorization можно использовать x-api-key. Передавайте только один из "
        "этих заголовков. "
        "Храните API-ключ на сервере приложения. Не включайте его в клиентский код браузера или мобильного приложения.",
        "The base URL above does not include /v1. Append the complete method path. Every operation except "
        "GET /v1/models requires authentication. x-api-key is an alternative to Authorization; do not send both. "
        "Keep the key on your server, never in a browser or mobile client.",
    )
    body += p(
        "Для POST-запросов генерации текста, изображений и видео обязателен заголовок Idempotency-Key: строка "
        "длиной от 8 до 160 символов, "
        "например UUID. Ключ идентифицирует одну операцию в пределах аккаунта партнёра независимо от "
        "используемого API-ключа. "
        "Сохраните ключ идемпотентности и исходное тело запроса до отправки. Для проверки статуса, скачивания и "
        "создания "
        "загрузки этот заголовок не требуется.",
        "Idempotency-Key is required for every text, image and video generation POST: a string of 8–160 characters, "
        "such as a UUID. A key identifies one request across the partner account, including its other API keys. "
        "Persist the key and original body before submitting. Status, download and upload-ticket "
        "operations do not need it.",
    )
    body += p(
        "Необязательный заголовок X-Client-Request-Id позволяет связать запрос с UUID задачи в вашей системе. "
        "Идентификатор возвращается в ответе о статусе и в callback. "
        "Если ключ имеет вид generation:<UUID>:provider:<N>, UUID извлекается автоматически. При потере "
        "HTTP-ответа сведения о запросе "
        "можно получить через GET /api/v1/generations/by-client-request-id/<UUID>.",
        "Optional X-Client-Request-Id persists your system task UUID and returns it in status and callback payloads. "
        "For generation:<UUID>:provider:<N> keys, the UUID is extracted automatically. Recover a lost response with "
        "GET /api/v1/generations/by-client-request-id/<UUID>.",
    )
    body += p(
        "Ограниченный пилот приватного multipart-редактирования Nano Banana 2 (выключен по умолчанию): "
        "заголовок X-Private-Edit-Receipt: v1 требует один и тот же UUID в Idempotency-Key и X-Client-Request-Id, "
        "1–3 поля image[], n=1, resolution=1k, aspect_ratio=1:1, response_format=b64_json. "
        "После потери ответа используйте только GET "
        "/api/v1/generations/by-client-request-id/<UUID>/private-edit-receipt. "
        "Проверяйте fingerprint и SHA256 защищенного результата. Не повторяйте POST.",
        "Restricted opt-in Nano Banana 2 private multipart edit pilot (disabled by default): "
        "X-Private-Edit-Receipt: v1 requires the same UUID in Idempotency-Key and X-Client-Request-Id, "
        "1–3 image[] fields, n=1, resolution=1k, aspect_ratio=1:1, response_format=b64_json. "
        "After a lost response use only GET /api/v1/generations/by-client-request-id/<UUID>/private-edit-receipt. "
        "Verify request fingerprint and protected result SHA256; never repeat POST.",
    )
    body += code(
        f'export API_BASE="{base_url}"\nexport API_KEY="<PARTNER_API_KEY>"\ncurl --fail-with-body "$API_BASE/v1/models"'
    )
    body += table(
        (t("Метод", "Method"), t("Успешный ответ", "Success response")),
        [
            ("GET /v1/models", "200 application/json"),
            ("GET /v1/balance", "200 application/json"),
            ("POST /v1/responses", "200 application/json | text/event-stream"),
            ("POST /v1/chat/completions", "200 application/json | text/event-stream"),
            ("POST /v1/messages", "200 application/json | text/event-stream"),
            ("POST /v1/images/generations", "200 application/json"),
            ("POST /v1/images/edits", "200 application/json"),
            ("POST /v1/videos/generations", "202 application/json"),
            ("GET /v1/videos/{request_id}", "200 application/json"),
            ("GET /v1/videos/{request_id}/content", "200 video/mp4 | 206 partial content"),
            ("GET /api/v1/generations/{request_id}/trace", "200 application/json"),
            ("POST /v1/media/uploads", "201 application/json"),
        ],
    )
    body += heading("balance", "Баланс партнёра", "Partner balance")
    body += p(
        "Метод GET /v1/balance возвращает текущий баланс в рублях для аккаунта, которому принадлежит переданный "
        "партнёрский "
        "API-ключа. Требуется Authorization: Bearer <PARTNER_API_KEY> либо x-api-key. "
        "Доступ к балансу другого партнёра и авторизация административным ключом не поддерживаются. "
        "Запрос не создаёт генерацию, не списывает средства и не требует заголовка Idempotency-Key. "
        "Ответ не кешируется (Cache-Control: no-store).",
        "GET /v1/balance returns only the current RUB balance belonging to the provided partner API key. "
        "Use Authorization: Bearer <PARTNER_API_KEY> or x-api-key. Another partner's balance and admin API "
        "tokens cannot be used here. This GET creates no generation, charges nothing and needs no "
        "Idempotency-Key. Responses have Cache-Control: no-store.",
    )
    body += code('curl --fail-with-body "$API_BASE/v1/balance" -H "Authorization: Bearer $API_KEY"')
    body += code({
        "partner_id": "<your-partner-id>",
        "balance_rub": "999.99",
        "credit_limit_rub": "250.00",
        "available_balance_rub": "1249.99",
    })
    body += p(
        "balance_rub — текущий остаток средств в рублях; credit_limit_rub — отдельно одобренный "
        "кредитный лимит; available_balance_rub — их сумма. Для предупреждения о необходимости "
        "пополнения средств используйте balance_rub, а не кредитный лимит. "
        "Денежные значения передаются строками с точностью до копейки.",
        "balance_rub is the actual RUB cash balance, credit_limit_rub the separately approved limit, "
        "and available_balance_rub their sum. For low cash alerts compare balance_rub, not credit "
        "availability. Amounts are returned as decimal strings with kopeck precision.",
    )
    # The enabled-model table is inserted by guide.py, matching GET /v1/models.
    body += heading("models", "Доступность моделей", "Model availability")
    body += p(
        "Метод GET /v1/models возвращает актуальный список доступных идентификаторов моделей. Параметры запроса "
        "и пагинация не предусмотрены. "
        "Массив data может быть пустым. Наличие модели в примере или таблице ограничений не подтверждает её "
        "доступность "
        "для генерации. Поддержка отдельных режимов и размеров также зависит от условий подключения. "
        "Передавайте идентификатор модели без изменений, включая регистр символов и версию.",
        "GET /v1/models returns currently enabled model IDs, with no pagination or parameters. data may be empty. "
        "A model appearing in an example or limits table below does not mean it is enabled for generations. "
        "Individual modes and sizes must also be available for your connection. Send the exact model ID, "
        "including its case and version.",
    )
    body += code({"object": "list", "data": [{"id": "seedance-2.5", "object": "model", "owned_by": "neironych"}]})
    body += "<!-- enabled-models -->"
    body += render_text_reference(lang)
    body += heading("images", "Изображения", "Images")
    body += p(
        "POST /v1/images/generations создаёт изображения. POST /v1/images/edits принимает JSON с images "
        "или multipart/form-data с файлами. Запрос выполняется синхронно. При задержке ответа не отправляйте "
        "новую генерацию.",
        "POST /v1/images/generations creates images. POST /v1/images/edits accepts JSON with images or "
        "multipart/form-data with files. Requests are synchronous: wait for the response; a delay is not a reason "
        "to submit another generation.",
    )
    body += params(
        [
            (
                "model",
                "string · required",
                t("Идентификатор модели генерации изображений из /v1/models.", "Image model ID from /v1/models."),
            ),
            (
                "prompt",
                "string · required",
                t(
                    "Непустое текстовое описание требуемого результата или изменений.",
                    "Non-empty output/edit description.",
                ),
            ),
            ("n", "integer · optional, 1", "GPT Image: 1–7; Nano Banana: 1–4; Grok Image: 1–10; Seedream 5.0 Pro: 1."),
            (
                "images",
                "array<object> · edits",
                t(
                    'JSON: [{"image_url":"https://…"}] или image_url с data:image/…;base64,…; '
                    "GPT до 16, Nano Banana Pro до 14, Seedream 5.0 Pro до 8, остальные до 3.",
                    'JSON: [{"image_url":"https://…"}] or a data:image/…;base64,… image_url; '
                    "GPT up to 16, Nano Banana Pro up to 14, Seedream 5.0 Pro up to 8, others up to 3.",
                ),
            ),
            (
                "mask",
                "object | file · optional",
                t(
                    'GPT edits: {"image_url":"https://…/mask.png"} или файл PNG с альфа-каналом; '
                    "Редактируется область изображения, соответствующая прозрачной области маски. "
                    "Размер маски должен совпадать с размером первого изображения. Допускается не более одной маски.",
                    'GPT edits: {"image_url":"https://…/mask.png"} or a PNG file with alpha; transparent '
                    "areas are edited. "
                    "Match the first image dimensions; at most one mask.",
                ),
            ),
            (
                "size",
                "string · optional, auto",
                t(
                    "GPT: auto или WIDTHxHEIGHT, например 1024x1024. Ширина и высота должны быть положительными. "
                    "Фактические размеры изображения могут отличаться от запрошенных. Проверяйте размер "
                    "полученного файла.",
                    "GPT: auto or WIDTHxHEIGHT, e.g. 1024x1024. Both dimensions are positive. "
                    "Actual output pixels may differ; inspect the result.",
                ),
            ),
            ("quality", "string · optional, auto", "GPT Image: auto | low | medium | high."),
            (
                "resolution",
                "string · optional",
                t(
                    "Nano Banana 2/Pro: 1k (по умолчанию), 2k или 4k. Grok: 1k или 2k; "
                    "доступность зависит от модели/режима. Nano Banana 2 Lite поддерживает только 1k. "
                    "GPT, включая Sunburst: размер задаётся через size, например 3840x2160 для 4K.",
                    "Nano Banana 2/Pro: 1k (default), 2k or 4k. Grok: 1k or 2k; availability depends "
                    "on model/mode. Nano Banana 2 Lite supports only 1k. GPT, including Sunburst: set dimensions "
                    "using size, e.g. 3840x2160 for 4K.",
                ),
            ),
            (
                "aspect_ratio",
                "string · optional",
                t(
                    "Nano: 1:1 (по умолчанию), 16:9, 9:16, 4:3, 3:4. Nano Banana Pro также принимает "
                    "3:2, 2:3, 5:4, 4:5, 21:9; при edits без aspect_ratio результат тоже 1:1, "
                    "соотношение референса не наследуется. У GPT желаемую композицию также задавайте в prompt.",
                    "Nano: 1:1 (default), 16:9, 9:16, 4:3, 3:4. Nano Banana Pro also accepts 3:2, 2:3, "
                    "5:4, 4:5, 21:9; edits without aspect_ratio also default to 1:1 rather than following "
                    "the reference frame. For GPT, also describe the desired composition in prompt.",
                ),
            ),
            (
                "response_format",
                "string · optional",
                t(
                    "b64_json или url для GPT/Grok; Nano Banana 3 поддерживает оба формата; "
                    "старые Nano — только b64_json. "
                    "Nano Banana Pro возвращает JPEG в data[].b64_json. "
                    "Для воспроизводимости задавайте формат явно.",
                    "b64_json or url for GPT/Grok; Nano Banana 3 supports both formats; "
                    "older Nano models support only b64_json. Nano Banana Pro returns "
                    "JPEG in data[].b64_json. Set the format explicitly for predictable output.",
                ),
            ),
        ]
    )
    body += example("image") + example("image-edit")
    body += "<h3>Nano Banana 2 · 4K</h3>" + example("image-nano-2")
    body += "<h3>Nano Banana Pro · 4K</h3>" + example("image-nano-pro")
    body += '<h3 id="nano-banana-3">Nano Banana 3</h3>' + example("image-nano-3") + example("image-nano-3-edit")
    nano3_sizes = "/".join(nano3_resolutions())
    body += p(
        f"Nano Banana 3: {nano3_sizes}, 14 пропорций, до 14 референсов, n=1–4, JPEG. "
        "Оплата за каждое возвращённое изображение. Без фото используйте images/generations, "
        "с фото — images/edits. JSON images или multipart image[]. До 48 MiB суммарно по контракту. "
        "Доступность проверяйте через GET /v1/models, тарифы — /price.",
        f"Nano Banana 3: {nano3_sizes}, 14 aspect ratios, up to 14 references, n=1–4, JPEG. "
        "Each returned image is billed. Without references use images/generations; with references use images/edits. "
        "JSON images or multipart image[]. Up to 48 MiB total under the model contract. "
        "Check GET /v1/models for availability and /price for rates.",
    )
    if examples := nano3_8k_examples():
        body += "<h4>" + t("Генерация и редактирование в 8K", "Generate and edit in 8K") + "</h4>"
        body += p(
            "Если 8K доступно по вашему тарифу, укажите resolution: 8k. Провайдер обычно оценивает "
            "обработку в 3–4 минуты; время не гарантируется. Проверяйте размеры полученного файла. "
            "При таймауте не отправляйте новый запрос автоматически.",
            "If 8K is available on your plan, set resolution: 8k. The provider estimates roughly "
            "3–4 minutes; timing is not guaranteed. Inspect the returned file for its pixel dimensions. "
            "Do not automatically submit a new request after a timeout.",
        )
        for protocol, payload in examples:
            body += code(f"POST /v1/{protocol}") + code(payload)
    body += "<h3>Muse Image 2</h3>" + example("image-muse") + example("image-muse-edit")
    body += p(
        "Muse Image 2: 1k/2k, до четырёх результатов, PNG или JPEG. "
        "До 10 референсов без отдельной платы. Укажите resolution и aspect_ratio либо "
        "size=WIDTHxHEIGHT, но не оба варианта. Доступность проверяйте через GET /v1/models, тарифы — /price.",
        "Muse Image 2: 1k/2k, up to four outputs, PNG or JPEG. Up to 10 references at no separate charge. "
        "Use resolution and aspect_ratio or size=WIDTHxHEIGHT, not both. "
        "Check GET /v1/models for availability and /price for rates.",
    )
    body += "<h3>Seedream 5.5</h3>" + example("image-seedream55") + example("image-seedream55-edit")
    body += p(
        "Seedream 5.5: 1k/2k, n=1, PNG, 11 пропорций. До 8 изображений-референсов в одном запросе; "
        "каждый референс тарифицируется отдельно. Поддерживаются JSON images и multipart image[]. "
        "Актуальные тарифы опубликованы в /price. Доступность модели проверяйте через GET /v1/models.",
        "Seedream 5.5: 1k/2k, n=1, PNG, 11 aspect ratios. Up to 8 reference images per request; "
        "each input image has a separate retail fee. JSON images and multipart image[] are supported. "
        "Check /price for retail rates and /v1/models for availability.",
    )
    body += "<h3>Seedream 5.0 Pro</h3>" + example("image-seedream-pro") + example("image-seedream-pro-edit")
    body += p(
        "Seedream 5.0 Pro: 1k или 2k (по умолчанию), только n=1; JPEG. "
        "Соотношения: 1:1, 16:9, 9:16, 4:3, 3:4, 3:2, 2:3, 21:9, 2:1, 1:2, 9:21. "
        "Редактирование: до 8 референсов через JSON images или multipart image[]; суммарно до 48 MiB. "
        "Размер HTTPS-референсов проверяется при обработке запроса. Формат ответа: b64_json или url. "
        "Параметры size, quality и stream не поддерживаются. Доступность модели проверяйте в /v1/models.",
        "Seedream 5.0 Pro: 1k or 2k (default), n=1 only; JPEG. "
        "Aspect ratios: 1:1, 16:9, 9:16, 4:3, 3:4, 3:2, 2:3, 21:9, 2:1, 1:2, 9:21. "
        "Edits accept up to 8 JSON images or multipart image[] references, 48 MiB combined. "
        "HTTPS reference sizes are validated during request processing. Response format: b64_json or url. "
        "size, quality and stream are unsupported. Check /v1/models for availability.",
    )
    body += "<h3>GPT Image 2.5 Sunburst · 4K</h3>" + example("image-sunburst")
    body += "<h3>GPT Image 2.6 Flare / Sunburst</h3>" + example("image-gpt-26") + example("image-gpt-26-edit")
    body += p(
        "Обе версии поддерживают 1K и 2K: size=auto либо ширинаxвысота с максимальной стороной 2048. "
        "quality: auto, low, medium, high, xhigh, max; n от 1 до 7. "
        "Редактирование: до 16 референсов через JSON images или multipart image[]. "
        "Формат ответа: b64_json или url. Параметры resolution, aspect_ratio и 4K не поддерживаются. "
        "Оплата за каждое фактически возвращённое изображение; доступность проверяйте в /v1/models.",
        "Both variants support 1K and 2K: size=auto or widthxheight, with a longest edge of 2048. "
        "quality: auto, low, medium, high, xhigh, max; n from 1 to 7. "
        "Edits accept up to 16 references via JSON images or multipart image[]. "
        "Response format: b64_json or url. resolution, aspect_ratio and 4K are unsupported. "
        "Each returned image is billed; check /v1/models for availability.",
    )
    body += p(
        "В multipart передавайте model, prompt, n как поля формы; файлы — повторяющимся image[] "
        "(также принимаются image, images, images[]). Лимиты файлов: GPT 16, Nano Banana Pro 14, "
        "другие Nano 3, Grok 1, Seedream 5.0 Pro 8; "
        "плюс одна mask у GPT. Не задавайте Content-Type вручную: клиент добавит boundary.",
        "For multipart, send model, prompt and n as form fields; repeat image[] for files "
        "(image, images and images[] are also accepted). File limits: GPT 16, Nano Banana Pro 14, "
        "other Nano 3, Grok 1, Seedream 5.0 Pro 8; "
        "plus one GPT mask. Do not set Content-Type manually: the client supplies the boundary.",
    )
    body += code(
        'curl --fail-with-body "$API_BASE/v1/images/edits" \\\n'
        '  -H "Authorization: Bearer $API_KEY" \\\n'
        '  -H "Idempotency-Key: $REQUEST_KEY" \\\n'
        '  -F "model=gpt-image-2" -F "prompt=Change the background to blue" \\\n'
        '  -F "n=1" -F "response_format=b64_json" -F "image[]=@reference.png"'
    )
    body += code({"created": 1790596800, "data": [{"b64_json": "<base64-encoded-image>"}]})
    body += p(
        "Ответ содержит data[] с b64_json или url в выбранном формате, возможен revised_prompt. "
        "Декодируйте данные base64 или скачайте файл по полученной ссылке. Ссылки действуют ограниченное время; "
        "постоянное хранение результата не гарантируется. "
        "Не передавайте API-ключ при скачивании изображений с внешних адресов. Заголовок X-Request-Id содержит "
        "идентификатор запроса API. Потерянный "
        "HTTP-ответ можно восстановить, проверив статус по идентификатору запроса API или X-Client-Request-Id. "
        "У GPT размерный класс определяется фактическими пикселями: до 1024 по длинной стороне — 1K, "
        "до 2048 — 2K, выше — 4K. Учитывается каждое возвращённое изображение.",
        "The response contains data[] with b64_json or url in the chosen format, and may include revised_prompt. "
        "Decode base64 or download the URL promptly. Links are temporary; permanent retention is not guaranteed. "
        "Never send your API key to external image URLs. X-Request-Id contains our request ID. Recover a lost "
        "HTTP response through status lookup by our ID or X-Client-Request-Id. "
        "GPT size tiers use actual pixels: longest edge up to 1024 is 1K, up to 2048 is 2K, above is 4K. "
        "Each returned image counts.",
    )
    body += heading("video", "Генерация видео и получение результата", "Video: creation and retrieval")
    body += p(
        "POST /v1/videos/generations принимает только JSON. Все модели возвращают 202 с request_id; "
        "ответ подтверждает приём запроса, но не завершение генерации. Сохраните request_id. Длительность "
        "duration указывается целым числом секунд.",
        "POST /v1/videos/generations accepts JSON only. Every model returns 202 with request_id; "
        "this acknowledges the request, not a completed video. Save the ID. duration values are integer seconds.",
    )
    body += params(
        [
            (
                "model", "string · required",
                t("Идентификатор доступной модели генерации видео.", "Exact enabled video model ID."),
            ),
            (
                "prompt",
                "string",
                t(
                    "Обязателен без входных медиа; всегда обязателен для edit, Kling, Wan и MiniMax. "
                    "Seedance: до 40 000 байт UTF-8; Wan: до 4500 символов. Ссылки на референсы: @Image "
                    "1, @Video 1, @Audio 1.",
                    "Required without input media; always required for edit, Kling, Wan and MiniMax. "
                    "Seedance: up to 40,000 UTF-8 bytes; Wan: up to 4,500 characters. Refer to inputs as "
                    "@Image 1, @Video 1, @Audio 1.",
                ),
            ),
            (
                "duration",
                "integer",
                t(
                    "Указывайте длительность в пределах диапазона выбранной модели (см. таблицу). "
                    "Для Seedance, Kling, MiniMax и Wan значение по умолчанию — 5 секунд; "
                    "для Grok указывайте длительность явно. В режиме edit модели Seedance 2.5 передайте -1 или "
                    "не указывайте параметр.",
                    "Set explicitly within the model range below. "
                    "Seedance/Kling/MiniMax/Wan default to 5 when omitted; "
                    "always set it for Grok to make length predictable. Seedance 2.5 edit: -1 or omit.",
                ),
            ),
            (
                "resolution",
                "string · optional",
                t(
                    "По умолчанию 720p, у MiniMax 768p. Допустимые значения в таблице ниже, регистр значим.",
                    "Default 720p, or 768p for MiniMax. Allowed case-sensitive values are listed below.",
                ),
            ),
            (
                "aspect_ratio",
                "string · optional",
                t(
                    "Задавайте явно для текстового и референсного режима. Базовые: 1:1, 16:9, 9:16, 4:3, 3:4. "
                    "Seedance/MiniMax также 21:9; Grok также 3:2, 2:3. Правила adaptive ниже.",
                    "Set explicitly for text and reference modes. Base values: 1:1, 16:9, 9:16, 4:3, 3:4. "
                    "Seedance/MiniMax also support 21:9; Grok also supports 3:2, 2:3. See adaptive rules below.",
                ),
            ),
            ("n", "integer · optional, 1", t("Только 1.", "Only 1.")),
            (
                "reference_images / reference_videos / reference_audios",
                "array<object> · optional",
                t(
                    '[{"url":"https://…"}]. Порядок элементов определяет нумерацию референсов. Ограничения для '
                    'каждого типа и общее количество указаны ниже. '
                    "Не передавайте duration референса: длина определяется по файлу.",
                    '[{"url":"https://…"}]. Order determines reference numbering. Per-type and combined limits below. '
                    "Do not supply a reference duration: it is determined from the file.",
                ),
            ),
            (
                "start_image / end_image",
                "object · optional",
                t(
                    'Seedance/MiniMax/Wan: {"url":"https://…"}. end_image требует start_image. '
                    "Кадры нельзя смешивать с reference_*.",
                    'Seedance/MiniMax/Wan: {"url":"https://…"}. end_image requires start_image. '
                    "Frames cannot be combined with reference_*.",
                ),
            ),
            (
                "image",
                "object · optional",
                t(
                    'Grok: первый кадр {"url":"https://…"}; не совмещайте с reference_images.',
                    'Grok: first frame {"url":"https://…"}; do not combine with reference_images.',
                ),
            ),
            (
                "omni_reference_task_type",
                "string · optional, auto",
                t(
                    "Seedance 2.5: auto, reference, edit или extend; для edit/extend см. отдельные примеры.",
                    "Seedance 2.5: auto, reference, edit or extend; see the dedicated edit/extend examples.",
                ),
            ),
            (
                "draft / draft_task",
                "boolean / object · Seedance 2.5",
                t(
                    "draft=true создаёт 480p-превью. Для полного 1080p результата отправьте только model и "
                    'draft_task:{"id":"11111111-1111-4111-8111-111111111111"} в течение 7 дней.',
                    "draft=true creates a 480p preview. For the full 1080p result send only model and "
                    'draft_task:{"id":"11111111-1111-4111-8111-111111111111"} within 7 days.',
                ),
            ),
            (
                "generate_audio",
                "boolean · optional",
                t(
                    "Seedance 2.5 и Kling 4.0: true создаёт звук, false — видео без звука; только boolean, не строка. "
                    "Wan также поддерживает переключатель. Контракты остальных моделей не меняются.",
                    "Seedance 2.5 and Kling 4.0: true generates audio, false returns a silent video; "
                    "use a boolean, not a string. "
                    "Wan also supports an audio toggle. Other model contracts are unchanged.",
                ),
            ),
            (
                "seed / watermark",
                "model-dependent",
                t(
                    "Seedance/Kling/MiniMax: seed запрещён; watermark=true запрещён. "
                    "Отсутствие ошибки формата для других "
                    "моделей не подтверждает поддержку такой настройки.",
                    "Seedance/Kling/MiniMax: seed is unsupported; watermark=true is rejected. "
                    "Passing format validation for "
                    "another model does not establish support for an option.",
                ),
            ),
        ]
    )
    body += table(
        (
            "Model ID",
            t("Секунды", "Seconds"),
            "resolution",
            t("Изображения / видео / аудио / всего", "Images / videos / audio / total"),
        ),
        (row for row in VIDEO_LIMITS if video_models is None or row[0] in video_models),
    )
    if video_models is not None and "seedance-2.6" in video_models:
        body += p(
            "Seedance 2.6: prompt обязателен для всех режимов, до 15 000 символов и 40 000 байт. "
            "Для первого и последнего кадров используйте aspect_ratio=adaptive; не смешивайте кадры с референсами. "
            "Аудиореференсы требуют фото или видео. Видео и аудио: 2–30 секунд на файл, до 30 секунд на тип. "
            "480p, черновики, edit и extend не поддерживаются. Для видео на входе применяется тариф video_input "
            "и подтверждённое usage.billed_seconds_exact.",
            "Seedance 2.6: a prompt is required in every mode, up to 15,000 characters and 40,000 bytes. "
            "Use aspect_ratio=adaptive for first and last frames; do not combine frames with references. "
            "Audio references require an image or video. Videos and audio: 2–30 seconds each, up to 30 per type. "
            "480p, drafts, edit and extend are unsupported. Video input uses the video_input rate and "
            "confirmed usage.billed_seconds_exact.",
        )
    body += p(
        "Self-Developed NSFW: используйте точный Model ID из таблицы. Правила кадров, референсов и аудио "
        "соответствуют семейству Seedance 2.0 или 2.5; версия 2.5 также поддерживает edit. "
        "Варианты Self-Developed NSFW не принимают 480p: 2.0 принимает 720p, 1080p и 4k, "
        "2.5 — 720p и 1080p. Пример 480p ниже относится к обычной seedance-2.5. "
        "Текущую доступность проверяйте через GET /v1/models.",
        "Self-Developed NSFW: use the exact Model ID in the table. Frame, reference and audio rules follow "
        "the Seedance 2.0 or 2.5 family; version 2.5 also supports edit. "
        "Self-Developed NSFW variants reject 480p: 2.0 supports 720p, 1080p and 4k; "
        "2.5 supports 720p and 1080p. The 480p example below applies to ordinary seedance-2.5. "
        "Check GET /v1/models for current availability.",
    )
    body += p(
        "Seedance 2.5: текст и обычные референсы используют фиксированный aspect_ratio; adaptive здесь запрещён. "
        "Для start_image/end_image — только adaptive либо отсутствие aspect_ratio. Seedance 2.0 с кадрами "
        "также принимает фиксированные пропорции. MiniMax с кадрами: aspect_ratio не передавайте — он берётся "
        "из изображения; с референсами можно adaptive. Grok с reference_images допускает только 480p/720p. "
        "Seedance 2.0 и MiniMax требуют изображение/видео вместе с аудио; Seedance 2.5 допускает только аудио.",
        "Seedance 2.5 text and ordinary references use a fixed aspect_ratio; adaptive is rejected in these modes. "
        "With start_image/end_image, use adaptive or omit aspect_ratio. Seedance 2.0 frames also accept fixed ratios. "
        "MiniMax frames: omit aspect_ratio, which is derived from the image; reference mode also accepts adaptive. "
        "Grok reference_images support only 480p/720p. Seedance 2.0 and MiniMax require image/video alongside audio; "
        "Seedance 2.5 allows audio alone.",
    )
    body += p(
        "Wan: при входных кадрах не задавайте aspect_ratio. Суммарная длительность reference_videos не более "
        "15 секунд, а результат плюс входные видео — не более 30 секунд. Например, для 15 секунд референса "
        "выход ограничен 15 секундами. Проверка формата запроса не заменяет проверку содержимого медиа.",
        "Wan: omit aspect_ratio with input frames. Total reference_videos duration is at most 15 seconds, "
        "and output plus input videos must not exceed 30 seconds. For example, 15 seconds of reference video "
        "leaves at most 15 seconds for output. Request format validation does not replace media validation.",
    )
    body += "<h3>Seedance 2.5 Flash</h3>" + example("video-flash") + example("video-flash-edit")
    body += p(
        "Seedance Flash: 4–30 секунд, 480p/720p, до 10 фото, 5 видео и 5 аудио (всего 20). "
        "Входные видео тарифицируются отдельно по видеотарифу, draft/1080p недоступны. "
        "Для edit не задавайте duration и aspect_ratio; проверяйте доступность в /v1/models.",
        "Seedance Flash: 4–30 seconds, 480p/720p, up to 10 images, 5 videos and 5 audios "
        "(20 total). Video references use a separate video-input rate; draft/1080p are unavailable. "
        "For edit omit duration and aspect_ratio. Check /v1/models for availability.",
    )
    body += "<h3>Seedance 2.5 · " + t("референс", "reference") + "</h3>" + example("video-reference")
    body += p(
        "Сохраните JSON как request.json. Создайте REQUEST_KEY один раз и сохраните его вместе с этим файлом; "
        "при повторе той же операции не генерируйте новый ключ.",
        "Save the JSON as request.json. Create REQUEST_KEY once and preserve it with the file; "
        "do not generate a new key when repeating the same operation.",
    )
    body += code(
        "REQUEST_KEY=\"$(python3 -c 'import uuid; print(uuid.uuid4())')\"\n"
        'curl --fail-with-body "$API_BASE/v1/videos/generations" \\\n'
        '  -H "Authorization: Bearer $API_KEY" -H "Content-Type: application/json" \\\n'
        '  -H "Idempotency-Key: $REQUEST_KEY" --data-binary @request.json'
    )
    body += "<h3>Seedance 2.5 · " + t("первый и последний кадры", "first and last frames") + "</h3>"
    body += example("video-frames")
    body += "<h3>Seedance 2.5 · edit</h3>" + example("video-edit")
    body += "<h3>Seedance 2.5 · extend</h3>" + example("video-extend")
    body += "<h3>Seedance 2.5 · draft</h3>" + example("video-draft") + example("video-draft-full")
    body += p(
        "Тарификация Seedance 2.5: для обычного reference с reference_videos применяется тариф edit "
        "для выбранного разрешения, даже когда также переданы фото/аудио. "
        "Для extend и draft действуют отдельные условия тарификации. "
        "Без reference_videos применяется обычный тариф. "
        "При наличии видео оплачиваемые секунды включают длительность результата и суммарную "
        "длительность видеореференсов; после завершения списывается только фактический usage. "
        "Наличие видео не меняет режим запроса автоматически.",
        "Seedance 2.5 billing: an ordinary reference request with reference_videos uses the edit retail rate at the "
        "selected resolution, even when combined with image/audio. Extend and draft have separate billing terms. "
        "Without reference_videos, the normal rate "
        "applies. With video input, billable seconds include output plus reference video duration; final billing "
        "uses actual usage. Pricing does not change the requested mode.",
    )

    body += p(
        "Для seedance-2.5 edit обязателен prompt и ровно один reference_videos, длиной 4–30 секунд. "
        "До 30 reference_images могут направлять edit; аудио и второе видео не принимаются. "
        "Для остальных смешанных референсов используйте reference: сервер не переключает режим автоматически. "
        "В edit длина и пропорции следуют исходному ролику: duration=-1 или пропустить, "
        "aspect_ratio=adaptive или пропустить; start_image, end_image и фиксированный size не используются.",
        "seedance-2.5 edit requires prompt and exactly one reference_videos entry, 4–30 seconds long. "
        "Up to 30 reference_images may steer the edit; audio and a second video are rejected. "
        "Use reference for other mixed assets: the server never silently changes modes. "
        "Edit output duration and aspect follow that video: duration=-1 or omit, "
        "aspect_ratio=adaptive or omit; do not use start_image, end_image or fixed size.",
    )
    body += "<h3>" + t("Альтернативные имена полей", "Field aliases") + "</h3>"
    body += p(
        "Следующие формы записи описаны для Seedance, MiniMax и Wan; для Grok используйте его основные поля.",
        "The following aliases apply to Seedance, MiniMax and Wan; use the primary Grok fields for Grok.",
    )
    body += table(
        (t("Поле", "Field"), t("Эквивалент", "Equivalent")),
        [
            ("seconds", "duration"),
            ("ratio", "aspect_ratio"),
            ('image_urls: ["https://…"]', 'reference_images: [{"url":"https://…"}]'),
            ('video_urls: ["https://…"]', 'reference_videos: [{"url":"https://…"}]'),
            ('audio_urls: ["https://…"]', 'reference_audios: [{"url":"https://…"}]'),
            ('image_url: "https://…"', 'start_image: {"url":"https://…"}'),
            ('end_image_url: "https://…"', 'end_image: {"url":"https://…"}'),
            (
                'frame_images: [{"frame_type":"first_frame","url":"https://…"}, '
                '{"frame_type":"last_frame","url":"https://…"}]',
                "start_image + end_image",
            ),
            (
                'input_references: [{"type":"image_url","image_url":{"url":"https://…"}}]',
                "reference_images; type=video_url/audio_url → reference_videos/reference_audios",
            ),
        ],
    )
    body += p(
        "Выбирайте один способ записи: не дублируйте исходное поле и его псевдоним. Вместо resolution/aspect_ratio "
        "есть size=WIDTHxHEIGHT: соотношение должно соответствовать 1:1, 16:9, 9:16, 4:3, 3:4 или 21:9 "
        "с отклонением не более 3%. Короткая сторона <720 → 480p, <1080 → 720p, <2160 → 1080p, иначе 4k. "
        "Явные resolution/ratio не должны противоречить size. Для MiniMax 1366x768 соответствует 768p; "
        "при другом size обязателен resolution. Для новых интеграций используйте основные поля выше.",
        "Choose one notation: do not duplicate a field and its alias. size=WIDTHxHEIGHT is an alternative to "
        "resolution/aspect_ratio: ratio must match 1:1, 16:9, 9:16, 4:3, 3:4 or 21:9 within 3%. "
        "Shortest edge <720 maps to 480p, <1080 to 720p, <2160 to 1080p, otherwise 4k. Explicit resolution/ratio "
        "must agree with size. MiniMax maps 1366x768 to 768p; other sizes require an explicit resolution. "
        "Prefer the primary fields above for new integrations.",
    )
    body += "<h3>" + t("Ответ API и проверка статуса", "Response and status polling") + "</h3>"
    body += code({"request_id": "<our-request-id>", "client_request_id": "<your-task-id>"})
    body += code('curl --fail-with-body "$API_BASE/v1/videos/$REQUEST_ID" \\\n  -H "Authorization: Bearer $API_KEY"')
    body += table(
        ("status", t("Значение", "Meaning")),
        [
            (
                "pending",
                t(
                    "Запрос ожидает выполнения или обрабатывается. Проверяйте статус каждые 10–15 секунд.",
                    "Queued or running; continue polling every 10–15 seconds.",
                ),
            ),
            (
                "done",
                t(
                    "Генерация завершена. Ссылка video.url временно доступна без авторизации, а "
                    "authenticated_url требует API-ключ.",
                    "Complete: video.url is temporarily available without auth; authenticated_url requires the key.",
                ),
            ),
            (
                "failed",
                t(
                    "Генерация завершилась ошибкой. Проверьте поле error, если оно присутствует.",
                    "Terminal failure; inspect error if present.",
                ),
            ),
            (
                "expired",
                t(
                    "Время выполнения задачи истекло. Статус окончательный.",
                    "Task execution timed out; terminal status.",
                ),
            ),
        ],
    )
    body += code(
        {
            "request_id": "<our-request-id>",
            "client_request_id": "<your-task-id>",
            "status": "done",
            "video": {
                "url": base_url + "/api/v1/media/results/<request-id>/<expires>/<signature>",
                "expires_at": 1791201600,
                "authenticated_url": base_url + "/v1/videos/<our-request-id>/content",
            },
            "usage": {"billed_seconds": 4},
        }
    )
    body += p(
        "request_id в пути — ID из ответа 202, он доступен только своему партнёру. video появляется при done; "
        "usage.billed_seconds может отсутствовать и означает учтённые секунды, включая входное видео, "
        "а не только длительность результата. progress, ETA и video.duration не входят в ответ этого API. "
        "Истечение времени ожидания в приложении не является основанием для запуска новой генерации.",
        "The request_id path value comes from the 202 response and is accessible only to its partner. "
        "video appears when done; usage.billed_seconds is optional and includes chargeable input-video time, "
        "not just output duration. This API does not return progress, ETA or video.duration. "
        "Do not create a new generation because your application's waiting period elapsed.",
    )
    body += code(
        'curl --fail-with-body "$API_BASE/v1/videos/$REQUEST_ID/content" \\\n'
        '  -H "Authorization: Bearer $API_KEY" --output result.mp4'
    )
    body += p(
        "Постоянный authenticated_url требует тот же аккаунт партнёра; временный video.url можно передать "
        "Telegram или клиенту без раскрытия API-ключа. Поддерживается Range: bytes=0-1023 с ответом 206 и "
        "Content-Range при частичной отдаче. До готовности файл недоступен. Сохраните готовый MP4 у себя: "
        "постоянное хранение результата не гарантируется.",
        "The stable authenticated_url requires the same partner account; temporary video.url can be sent to "
        "Telegram or a customer without exposing the API key. Range: bytes=0-1023 is supported, with 206 and "
        "Content-Range for partial responses. The file is unavailable before completion. Save the MP4 yourself: "
        "permanent retention is not guaranteed.",
    )
    body += render_uploads(lang)
    body += heading(
        "python", "Пример на Python: генерация видео из локального изображения",
        "Complete example: local photo → Seedance → MP4"
    )
    body += p(
        "Установите Python 3.12+ и httpx (pip install httpx), сохраните код ниже как seedance_reference.py. "
        "Задайте API_BASE, API_KEY и REFERENCE_FILE — путь к JPEG/PNG. Seedance 2.5 и выбранный размер должны "
        "быть включены. При остановке запустите снова с тем же STATE_FILE: он сохраняет ключ, тело и ID запроса. "
        "Для новой платной генерации укажите другое имя STATE_FILE. Не запускайте два процесса с одним "
        "файлом состояния.",
        "Install Python 3.12+ and httpx (pip install httpx), save the code below as seedance_reference.py. "
        "Set API_BASE, API_KEY and REFERENCE_FILE to a JPEG/PNG path. Seedance 2.5 and the selected resolution "
        "must be enabled. After interruption, run again with the same STATE_FILE: it preserves the request key, "
        "body and ID. Use a different STATE_FILE for a new paid generation. Do not run two processes with "
        "one state file.",
    )
    body += code(
        'export REFERENCE_FILE="/path/to/reference.jpg"\n'
        'export STATE_FILE="seedance-request.json"\npython seedance_reference.py'
    )
    script = files("app.api.examples").joinpath("seedance_reference.py").read_text()
    body += "<details><summary>seedance_reference.py</summary>" + code(script) + "</details>"
    body += render_errors(lang)
    return body


def render_uploads(lang):
    ru = lang == "ru"
    body = '<h2 id="uploads">' + ("Загрузка референсов" if ru else "Uploading reference media") + "</h2>"
    body += (
        "<p>"
        + (
            "Чтобы передать локальный файл, создайте запрос на загрузку, затем отправьте содержимое файла по "
            "адресу upload_url. "
            "Используйте полученный media_url в запросе генерации. Загрузка файла и генерация выполняются отдельно. "
            "POST /v1/media/uploads принимает только JSON с описанием файла, а не сам файл. "
            "Не отправляйте сюда multipart/form-data, байты JPEG/PNG или base64 вместо JSON. "
            "Такой Content-Type возвращает 415 media_upload_requires_json; повреждённый JSON — "
            "422 invalid_request_contract."
            if ru
            else "For a local file, create an upload ticket, then send bytes to upload_url. "
            "Use media_url in the generation request. Upload and generation are separate operations. "
            "POST /v1/media/uploads accepts JSON file metadata, not the file itself. "
            "Do not send multipart/form-data, raw JPEG/PNG bytes or base64 instead of JSON. "
            "An unsupported Content-Type returns 415 media_upload_requires_json; malformed JSON returns "
            "422 invalid_request_contract."
        )
        + "</p>"
    )
    body += code(
        "POST /v1/media/uploads\nContent-Type: application/json\nAuthorization: Bearer <PARTNER_API_KEY>"
    ) + code({"model": "seedance-2.5", "type": "image", "content_type": "image/jpeg", "size_bytes": 123456})
    body += table(
        ("Field", "Type", "Required"),
        [
            ("model", "string · Model ID", "yes"),
            ("type", "image | video | audio", "yes"),
            ("content_type", "string · MIME", "yes"),
            ("size_bytes", "integer · actual file bytes > 0", "yes"),
        ],
    )
    body += code(
        {
            "upload_url": "https://storage.example.com/signed-put-url",
            "media_url": "https://storage.example.com/signed-read-url",
            "upload_expires_at": "2026-09-28T12:15:00Z",
            "expires_at": "2026-10-05T12:00:00Z",
        }
    )
    body += (
        "<p>"
        + (
            "Ответ HTTP 201 содержит подписанные ссылки и сроки их действия в UTC. Запрос PUT должен "
            "завершиться до upload_expires_at "
            "(обычно 15 минут), media_url действует до expires_at (обычно 7 дней). Используйте сроки, указанные "
            "в ответе API. "
            "Отправляйте исходные байты, точные Content-Type и Content-Length; не JSON и не multipart. "
            "Ссылка upload_url уже содержит данные авторизации. Не передавайте API-ключ хранилищу и не изменяйте "
            "query-параметры "
            "подписанных ссылок. Пример size_bytes=123456 нужно заменить реальным размером файла."
            if ru
            else "201 returns signed URLs and UTC expiration timestamps. Complete PUT before upload_expires_at "
            "(normally 15 minutes); media_url works until expires_at (normally 7 days). Use the returned timestamps. "
            "Send raw bytes and exact Content-Type and Content-Length; not JSON or multipart. "
            "upload_url already contains authorization: never send your API key to storage. Preserve signed URL "
            "query parameters. Replace the example size_bytes=123456 with the actual byte length."
        )
        + "</p>"
    )
    body += code(
        'curl --fail-with-body -X PUT "$UPLOAD_URL" \\\n  -H "Content-Type: image/jpeg" --upload-file reference.jpg'
    )
    body += table(
        ("type", "content_type", "Upload limit"),
        [
            ("image", "image/jpeg, image/png, image/webp", "20 MiB"),
            ("video", "video/mp4, video/quicktime, video/webm", "500 MiB"),
            ("audio", "audio/mpeg, audio/wav, audio/mp4, audio/aac", "20 MiB"),
        ],
    )
    body += "<h3>" + ("Требования Seedance к входным файлам" if ru else "Seedance input file requirements") + "</h3>"
    body += (
        "<p>"
        + (
            "Успешная загрузка ещё не означает, что формат подходит модели. Seedance/MiniMax принимают HTTPS URL "
            "без логина и пароля, доступные на всё время выполнения; не передавайте base64 в их JSON. "
            "Тело JSON этих моделей должно быть меньше 1 MiB. Для собственного хранилища используйте доступный извне "
            "HTTPS URL. Таблица ниже — более строгие требования именно Seedance."
            if ru
            else "A successful upload does not establish model compatibility. Seedance/MiniMax require "
            "HTTPS URLs without "
            "embedded credentials, accessible throughout execution; do not embed base64 in their JSON. "
            "Their JSON body must be smaller than 1 MiB. For your own storage, use a publicly reachable HTTPS URL. "
            "The following stricter requirements apply specifically to Seedance."
        )
        + "</p>"
    )
    body += table(
        ("Input", "Seedance 2.5", "Seedance 2.0 / Mini / Fast"),
        [
            (
                "Image",
                "JPEG/PNG; ≤20 MiB; 300–6000 px/side; ratio 0.4–2.5",
                "JPEG/PNG; ≤20 MiB",
            ),
            (
                "Video",
                "MP4/MOV; 2–30 s/file, ≤30 s total; ≤100 MiB/file; 24–60 fps; "
                "300–6000 px/side; 409600–8295044 pixels; ratio 0.4–2.5",
                "MP4/MOV; 2–15 s/file, ≤15 s total; ≤50 MB/file; 200–2160 px/side",
            ),
            (
                "Audio",
                "WAV/MP3; 2–30 s/file, ≤30 s total; ≤15 MB/file",
                "WAV/MP3; 2–15 s/file, ≤15 s total; ≤15 MB/file",
            ),
        ],
    )
    return body


def render_errors(lang):
    def t(ru, en):
        return ru if lang == "ru" else en

    body = '<h2 id="errors">' + t("Ошибки и повторные запросы", "Errors and repeated requests") + "</h2>"
    body += (
        "<p>"
        + t(
            "Перед обработкой ответа проверяйте код состояния HTTP. Ошибки возвращаются в одном из двух "
            "форматов, приведённых ниже; поле detail "
            "также может быть массивом ошибок проверки запроса. Сохраняйте request_id или X-Request-Id для поддержки.",
            "Check HTTP status before processing results. Errors use either format below; detail may also be an array "
            "of request validation errors. Keep request_id or X-Request-Id when contacting support.",
        )
        + "</p>"
    )
    body += code({"detail": "invalid_request_contract"})
    body += (
        "<p>"
        + t(
            "При 422 invalid_request_contract заголовок X-Validation-Error может содержать безопасный код причины: "
            "edit_requires_single_video, invalid_duration, invalid_generate_audio или unsupported_aspect_ratio. "
            "Тело ответа сохраняет стандартный формат. "
            "При request_validation средства не резервируются, запрос не выполняется.",
            "For 422 invalid_request_contract, X-Validation-Error may contain a safe reason code: "
            "edit_requires_single_video, invalid_duration, invalid_generate_audio or unsupported_aspect_ratio. "
            "The response body retains its standard format. "
            "A request_validation rejection does not reserve funds or execute the request.",
        )
        + "</p>"
    )

    body += code(
        {
            "error": {"type": "request_already_submitted", "message": "request_already_submitted"},
            "request_id": "<our-request-id>",
        }
    )
    rows = [
        (
            "401",
            "api_key_required / invalid_api_key",
            t("Проверьте корректность API-ключа и статус аккаунта.", "Check key and account status."),
        ),
        (
            "402",
            "insufficient_balance",
            t("Для выполнения запроса недостаточно доступных средств.", "Insufficient available balance."),
        ),
        (
            "403",
            "partner_not_active",
            t("Обратитесь в службу поддержки для активации аккаунта.", "Contact support for account activation."),
        ),
        (
            "404",
            "model_not_available / generation_not_found / content_not_available",
            t(
                "Проверьте Model ID, request_id и готовность файла. Чужие запросы недоступны.",
                "Check model ID, request_id and file readiness. Other accounts' requests are not accessible.",
            ),
        ),
        (
            "409",
            "idempotency_conflict",
            t(
                "Ключ идемпотентности уже использован для другого тела запроса или метода.",
                "The key was used with a different body or method.",
            ),
        ),
        (
            "409",
            "request_already_submitted",
            t(
                "Синхронный запрос ещё выполняется либо был создан до поддержки восстановления ответа.",
                "The synchronous request is still running or predates durable response recovery.",
            ),
        ),
        (
            "409",
            "capability_mismatch / media_asset_not_ready",
            t("Режим/размер недоступен либо файл ещё не готов.", "Mode/size unavailable, or file not ready."),
        ),
        (
            "410",
            "idempotent_result_expired",
            t(
                "Срок хранения ответа истёк. Старый ключ не запускает новую платную генерацию.",
                "Response retention expired. The old key never starts a new paid generation.",
            ),
        ),
        (
            "415",
            "multipart_not_supported_for_protocol",
            t("Multipart доступен только для images/edits.", "Multipart is supported only for images/edits."),
        ),
        (
            "415",
            "media_upload_requires_json",
            t(
                "Создайте запрос на загрузку с описанием файла в формате application/json. "
                "Затем отправьте содержимое файла отдельным запросом PUT по адресу upload_url.",
                "Create an upload ticket using application/json file metadata. "
                "Then send the bytes with a separate PUT to upload_url.",
            ),
        ),
        (
            "422",
            "invalid_request_contract / invalid_idempotency_key / invalid_previous_response",
            t(
                "Проверьте корректность JSON, параметры, сочетания полей или длину ключа.",
                "Check JSON syntax, parameters, field combinations or key length.",
            ),
        ),
        (
            "422 / 503",
            "upload_rejected / provider_rejected_request",
            t(
                "Модель, файл или запрос не принят. Проверьте требования выбранной модели.",
                "Model, file or request rejected. Check the selected model's requirements.",
            ),
        ),
        ("422", "unknown_model_contract", t("Неизвестный Model ID.", "Unknown model ID.")),
        (
            "429",
            "provider_rate_limited",
            t(
                "Превышен лимит частоты запросов. Учитывайте значение заголовка Retry-After, если он присутствует.",
                "Request limit reached; respect Retry-After when present.",
            ),
        ),
        (
            "503",
            "provider_temporarily_unavailable / upload_unavailable",
            t(
                "Сервис временно недоступен. Сохраните ID и проверьте состояние запроса.",
                "Service temporarily unavailable. Preserve the ID and check request state.",
            ),
        ),
        (
            "503",
            "provider_response_invalid / unexpected_provider_stream / request_deadline_exceeded",
            t(
                "Запрос завершён без результата и без оплаты. Для восстановления исходного ответа повторите тот же "
                "ключ; "
                "обратитесь в поддержку.",
                "Request closed without a result or charge. Reuse the original key to recover its response; contact "
                "support if needed.",
            ),
        ),
    ]
    body += table(("HTTP", "code", t("Что делать", "Action")), rows)
    body += (
        "<p>"
        + t(
            "Для видео повторите то же тело с тем же Idempotency-Key: вернётся исходный request_id. "
            "Если идентификатор запроса известен, используйте GET для проверки его статуса. Для завершённых "
            "новых запросов текста/изображений тот же ключ "
            "возвращает исходный ответ; "
            "сохранённый статус изображения доступен по нашему ID или X-Client-Request-Id. Новый ключ "
            "идемпотентности создаёт новую "
            "операцию и может привести к повторной оплате. "
            "При истечении времени ожидания, сетевой ошибке или ответе HTTP 5xx сохраняйте исходный ключ при "
            "повторной отправке. "
            "У клиентов с автоматическими повторами POST отключите их; при однозначно отклонённом запросе "
            "исправленный новый запрос отправляют с новым ключом. Единый фиксированный лимит запросов в секунду не "
            "гарантируется.",
            "For video, resubmit the same body with the same Idempotency-Key to get the original request_id. "
            "If you have the ID, simply GET its status. Completed new text/image requests replay the original "
            "response for the same key; retrieve saved "
            "image status by our ID or X-Client-Request-Id. "
            "A new key means a new operation and may incur another charge. After a timeout, network "
            "interruption or 5xx, "
            "do not change the key for automatic resubmission. Disable automatic paid POST retries in clients. "
            "After a definitive rejection, submit a corrected new request with a new key. A fixed universal RPS quota "
            "is not guaranteed here.",
        )
        + "</p>"
    )
    return body
