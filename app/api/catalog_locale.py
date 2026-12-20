"""Presentation text for the public model catalog. Technical identifiers are not translated."""

_TEXT = {
    "footnote": (
        'Показаны только публично включённые модели. '
        'Конкретный список доступных вашему аккаунту режимов и персональных тарифов '
        'смотрите в кабинете. '
        'Внешний прайс не является историей фактических списаний.',
        'Only publicly enabled models are listed. '
        'Check your cabinet for the modes and rates '
        'available to your account. '
        'Public prices are not a record of actual charges.',
    ),
    "seedance_rule": (
        'При наличии входного видео (reference_videos) применяется тариф '
        'режима edit — даже если задача отправлена как reference. '
        'Без входного видео действует обычный тариф default. '
        'Оплачиваемые секунды включают длительность результата и всех входных '
        'видеореференсов по итоговому usage. '
        'Для новых клиентов цена edit фиксируется при публикации тарифа; '
        'условия ранее подключённых клиентов сохраняются.',
        'When the request includes reference_videos, the edit rate applies, '
        'even if the task was submitted in reference mode. '
        'Without input video, the default rate applies. '
        'Billable seconds include the output and all input video references, '
        'based on the final usage report. '
        'The edit rate for new customers is set when the tariff is published. '
        'Existing customers keep their terms.',
    ),
    "intro": (
        'Выбирайте модель по задаче, сравнивайте режимы и стоимость. '
        'Тарифы для новых клиентов указаны в рублях; действующие тарифы '
        'вашего проекта могут отличаться — проверяйте их в личном кабинете.',
        'Find a model for your task and compare modes and prices. '
        'Prices for new customers are in Russian rubles. '
        "Check your cabinet for your project's current rates.",
    ),
    'model_title': ('Модели и тарифы', 'Models and pricing'),
    'video': ('Видео', 'Video'),
    'image': ('Изображения', 'Images'),
    'text': ('Текст', 'Text'),
    'other': ('Другое', 'Other'),
    'step1': ('Выберите модель', 'Choose a model'),
    'step2': ('Сверьте режим', 'Check the mode'),
    'step3': ('Отправьте запрос', 'Send a request'),
    'empty_title': ('Приём заказов ещё не открыт.', 'Ordering is not open yet.'),
    "empty_body": (
        'Публичных цен пока нет. Изучите документацию, чтобы подготовить интеграцию.',
        'Public prices are not available yet. Read the documentation to prepare your integration.',
    ),
    'open_docs': ('Открыть документацию', 'Read the documentation'),
    'seedance_label': ('Особенности тарификации Seedance 2.5', 'Seedance 2.5 pricing rules'),
    'seedance_title': ('видеореференсы', 'video references'),
    'summary': ('Сводка каталога', 'Catalog summary'),
    'model_count': ('моделей', 'models'),
    'variants_count': ('конфигураций', 'configurations'),
    'rubles': ('расчёты в рублях', 'billed in RUB'),
    'type_selector': ('Тип модели', 'Model type'),
    'all': ('Все', 'All'),
    'search': ('Поиск модели, ID, режима или разрешения', 'Search by model, ID, mode or resolution'),
    'search_example': ('Например, seedance или 1080p', 'For example, seedance or 1080p'),
    'ordering': ('Сортировка', 'Sort by'),
    'by_name': ('По названию', 'Name'),
    'price_asc': ('Сначала дешевле', 'Lowest price first'),
    'price_desc': ('Сначала дороже', 'Highest price first'),
    'reset': ('Сбросить', 'Reset'),
    'variant_count': ('Конфигураций', 'Configurations'),
    'with_video': ('с видеореференсом', 'with a video reference'),
    'check_docs': ('Уточняйте в документации', 'Check the documentation'),
    'docs': ('Документация', 'Documentation'),
    'integration': ('Интеграция', 'Integration'),
    'try': ('Попробовать', 'Try model'),
    'available': ('Доступные модели и розничные цены', 'Available models and retail prices'),
    'model_id': ('Модель / ID', 'Model / ID'),
    'type': ('Тип', 'Type'),
    'mode_resolution': ('Режим / разрешение', 'Mode / resolution'),
    'price': ('Цена, ₽', 'Price, ₽'),
    'api_reference': ('API / справка', 'API / reference'),
    'no_results': ('Совпадений нет', 'No matches'),
    "no_results_help": (
        'Смените категорию или поисковый запрос. Сброс вернёт все модели.',
        'Try a different category or search query. Reset to show all models.',
    ),
    'view': ('Вид каталога', 'Catalog view'),
    'models': ('Модели', 'Models'),
    'all_rates': ('Все тарифы', 'All rates'),
    'unavailable': ('Цена временно недоступна', 'Price temporarily unavailable'),
    'generation': ('за генерацию', 'per generation'),
    'second': ('за секунду', 'per second'),
    'million_tokens': ('за 1 млн токенов', 'per 1 million tokens'),
    'price_from': ('от', 'from'),
    'brand': ('НЕЙРОНЫЧ API', 'NEIRONYCH API'),
}


def catalog_strings(lang: str) -> dict[str, str]:
    index = 1 if lang == "en" else 0
    return {key: pair[index] for key, pair in _TEXT.items()}
