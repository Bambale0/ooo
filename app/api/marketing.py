"""Public product overview: no account data, catalog dependency, or paid requests."""

from html import escape

from app.api.motion_ui import CATEGORY_ART, artwork, chrome_scene, transform_scene
from app.api.public_ui import page
from app.infrastructure.config import get_settings
from app.infrastructure.urls import docs_href


def marketing_page(lang: str):
    def t(ru, en):
        return ru if lang == "ru" else en

    docs = escape(docs_href(f"?lang={lang}", legacy_path="/guide"), quote=True)
    promo_description = t(
        "Создавайте и редактируйте изображения. Можно добавить до 14 референсов.",
        "Create and edit images with up to 14 reference images.",
    )
    body = (
        '<section class="marketing-cta" aria-labelledby="nano3-launch-title">'
        '<div>'
        f'<p class="eyebrow">{t("Новая модель", "New model")}</p>'
        '<h2 id="nano3-launch-title">Nano Banana 3</h2>'
        f"<p>{promo_description}</p>"
        '<p id="nano3-launch-prices" hidden></p></div>'
        f'<a class="button primary" href="/models/nano-banana-3">{t("Модель и цены", "Model and pricing")} '
        '<span aria-hidden="true">↗</span></a></section>'
        '<script src="/ui/nano3-launch.js" defer></script>'
        '<section class="marketing-section editorial-capabilities" aria-labelledby="possibilities">'
        f'<p class="eyebrow">{t("Возможности", "Capabilities")}</p>'
        f'<h2 id="possibilities">{t("Выберите инструмент.", "Choose your tool.")}</h2>'
        f"<p>{t('Выберите задачу и сравните доступные модели, параметры и тарифы.',
                 'Choose a task and compare available models, parameters and prices.')}</p>"
        '<div class="capability-index">'
    )
    for number, title, description, anchor, endpoint in (
        (
            "01",
            t("Текст", "Text"),
            t(
                "Ассистенты, ответы на вопросы, работа с документами и создание контента.",
                "Assistants, question answering, document workflows and content creation.",
            ),
            "text",
            "/v1/chat/completions",
        ),
        (
            "02",
            t("Изображения", "Images"),
            t(
                "Визуалы по описанию, редактирование изображений и работа с референсами.",
                "Create visuals from prompts, edit images and work with references.",
            ),
            "images",
            "/v1/images/generations",
        ),
        (
            "03",
            t("Видео", "Video"),
            t(
                "Генерация роликов по тексту и референсам с получением статуса и результата.",
                "Generate videos from text and references, then retrieve status and results.",
            ),
            "video",
            "/v1/videos/generations",
        ),
    ):
        visual = artwork(CATEGORY_ART["image" if anchor == "images" else anchor])
        body += (
            f'<div class="capability-row motion-capability"><span class="card-number">{number}</span>'
            f'<figure class="motion-visual">{visual}</figure>'
            f'<div class="motion-capability-copy"><h3>{title}</h3><p>{description}</p><code>{endpoint}</code></div>'
            f'<a class="capability-link" href="/models/{"image" if anchor == "images" else anchor}">'
            f'{t("Выбрать модель", "Explore models")} <span aria-hidden="true">↗</span></a></div>'
        )
    body += '</div></section>' + transform_scene(lang == "ru") + chrome_scene(lang == "ru")
    body += '<section class="integration-section" aria-labelledby="first-request"><div>'
    body += (
        f'<p class="eyebrow">{t("Для разработчиков", "For developers")}</p>'
        f'<h2 id="first-request">{t("Первый шаг —<br>один запрос", "One request.<br>Your first step.")}</h2>'
        f"<p>{
            t(
                'Получите список доступных моделей. Этот запрос не требует ключа и не запускает генерацию.',
                'Discover available models. This request needs no API key and does not start a generation.',
            )
        }</p>"
        f'<a class="button" href="{docs}#models">{t("Открыть справочник", "Open the reference")} →</a></div><div>'
    )
    example = f'curl "{get_settings().public_api_base_url.rstrip("/")}/v1/models"'
    body += f'<pre><code>{escape(example)}</code></pre><figure class="motion-api-art">{artwork("code-api")}</figure>'
    body += '<div class="integration-note">'
    body += (
        f"<strong>{t('Вы управляете интеграцией', 'You control the integration')}</strong>"
        f"<p>{
            t(
                'Выбирайте модель и параметры запроса. Ключи храните на своём сервере. '
                'Примеры запросов и правила повторов — в документации.',
                'Choose the model and request parameters. Keep API keys on your server. '
                'Find request examples and retry rules in the documentation.',
            )
        }</p></div></div></section>"
        '<section class="marketing-section" aria-labelledby="getting-started">'
        f'<p class="eyebrow">{t("Подключение", "Getting started")}</p>'
        f'<h2 id="getting-started">{t("Путь к вашей первой генерации", "Your path to the first generation")}</h2>'
        '<div class="motion-editorial-pair">'
        f'{artwork("multimodal-tools")}{artwork("neural-infrastructure")}</div>'
        '<ol class="onboarding-steps">'
    )
    for title, text in (
        (
            t("Подключитесь как партнёр", "Become a partner"),
            t(
                "Войдите в личный кабинет и создайте API-ключ.",
                "Sign in and create an API key.",
            ),
        ),
        (
            t("Выберите модель", "Choose a model"),
            t(
                "Сверьте возможности, параметры и цены под свою задачу.",
                "Compare capabilities, parameters and prices for your task.",
            ),
        ),
        (
            t("Отправьте запрос", "Send a request"),
            t(
                "Пополните баланс и используйте примеры из документации.",
                "Fund your balance and use the documented examples.",
            ),
        ),
    ):
        body += f"<li><h3>{title}</h3><p>{text}</p></li>"
    body += (
        '</ol></section><section class="marketing-cta editorial-billing">'
        f'<div><p class="eyebrow">{t("Понятная экономика", "Clear billing")}</p>'
        f"<h2>{t('Один баланс. Расчёты в рублях.', 'One balance. Billing in rubles.')}</h2>"
        f"<p>{
            t(
                'Цены по моделям и конфигурациям открыты. Цену для своих клиентов определяете вы.',
                'Model and configuration prices are public. You set the price for your own customers.',
            )
        }</p></div>"
        f'<a class="button primary" href="/price">{t("Посмотреть цены", "View prices")} ↗</a></section>'
    )

    body += (
        '<section class="marketing-section motion-use-cases" aria-labelledby="use-cases">'
        f'<p class="eyebrow">{t("Практика", "Use cases")}</p>'
        f'<h2 id="use-cases">{t("Что можно создать", "What you can build")}</h2>'
        '<div class="motion-use-grid">'
    )
    for title, description, url, link in (
        (
            t("Свой AI-сервис", "Your own AI service"),
            t("Добавьте генерацию в веб-приложение или Telegram-бота. Вы определяете интерфейс и логику.",
              "Add generation to a web app or Telegram bot. You control its interface and logic."),
            "/models", t("Каталог моделей", "Model catalog"),
        ),
        (
            t("Контент для бизнеса", "Content workflows"),
            t("Создавайте изображения для карточек товаров, сценарии и видеоролики. "
              "Поддержка референсов зависит от модели.",
              "Create product imagery, scripts and videos. Reference support depends on the model."),
            "/models/image", t("Модели изображений", "Image models"),
        ),
        (
            t("Автоматизация и интеграции", "Automation and integrations"),
            t("Подключите языковые модели к своим процессам и обрабатывайте результаты на сервере.",
              "Connect language models to your workflows and process results on your server."),
            docs + "#connect", t("Быстрый старт", "Quickstart"),
        ),
    ):
        body += (
            f'<article><h3>{title}</h3><p>{description}</p>'
            f'<a href="{url}">{link} ↗</a></article>'
        )
    body += (
        '</div></section><section class="marketing-section motion-faq" aria-labelledby="home-faq">'
        f'<p class="eyebrow">FAQ</p><h2 id="home-faq">{t("Перед подключением", "Before you connect")}</h2>'
    )
    for question, answer in (
        (
            t("Нужен ли ключ для первого запроса?", "Do I need a key for the first request?"),
            t("Список моделей можно запросить без ключа. Для платной генерации нужен API-ключ и доступный баланс.",
              "The model list is public. Paid generation requires an API key and available balance."),
        ),
        (
            t("Как узнать стоимость?", "How do I find the cost?"),
            t("Откройте каталог: цена указана для конкретной конфигурации и единицы расчёта. "
              "Проверьте параметры и стоимость в песочнице перед генерацией.",
              "Check the catalog for the configuration and billing unit. "
              "Review parameters and cost in the playground before generating."),
        ),
        (
            t("Все ли модели поддерживают одинаковые параметры?", "Do all models support the same parameters?"),
            t("Нет. Разрешение, длительность и поддержка входных файлов зависят от модели. "
              "Откройте страницу выбранной модели и её API-примеры.",
              "No. Resolution, duration and input file support vary by model. "
              "Open its model page and API examples."),
        ),
        (
            t("Можно ли подключить API через ИИ-агента?", "Can an AI agent help with integration?"),
            t("Да. В документации и разделе интеграции доступны инструкции для ИИ-агента и примеры запросов. "
              "API-ключ храните на своём сервере.",
              "The reference and integration sections provide agent instructions and request examples. "
              "Keep your API key on your own server."),
        ),
    ):
        body += f"<details><summary>{question}</summary><p>{answer}</p></details>"
    body += '</section>'
    return page(
        t("API нейросетей — генерация видео, изображений и текста | Нейроныч",
          "AI API for video, images and text | Neironych"),
        body,
        lang,
        landing=True,
    )
