"""Presentation of the reviewed CA-03-A scenarios; never a request converter."""

from html import escape


def render_migration_guide(lang: str) -> str:
    """Summarize docs/MIGRATION_COMPATIBILITY.md without executable mappings."""
    ru = lang == "ru"
    entries = (
        ("exact", "OpenRouter: обычный чат" if ru else "OpenRouter: basic chat",
         "Совпадает только форма заголовка Bearer и минимального JSON (model, messages). "
         "Получите новый ключ и проверьте ID модели. Это не гарантия совпадения версии или ответа."
         if ru else
         "Only the Bearer header shape and minimal JSON (model, messages) match. "
         "Issue a new key and verify the model ID. Version and output equivalence are not guaranteed."),
        ("partial", "OpenRouter: поток Chat или Responses" if ru else "OpenRouter: Chat or Responses stream",
         "Оставьте отдельный обработчик для каждого маршрута. Проверьте завершение SSE и ошибки после начала потока."
         if ru else "Keep separate handlers for each endpoint. Check SSE completion and errors after streaming starts."
         ),
        ("partial", "Kie.ai: Nano Banana Pro",
         "Пересоберите запрос на генерацию или редактирование. Проверьте референсы, размер и формат результата."
         if ru else "Rebuild the generation or edit request. Verify references, size and output format."),
        ("partial", "OpenRouter: Images",
         "Используйте схему генерации или редактирования выбранной модели. Не переносите обработку ответа как есть."
         if ru else "Use the selected model’s generation or edit schema. Do not copy the existing response parser."),
        ("partial", "Kie.ai / OpenRouter: видео" if ru else "Kie.ai / OpenRouter: video",
         "Сверьте режим, длительность и референсы. Принятая задача ещё не готова. "
         "Старые задания проверяйте в исходном сервисе."
         if ru else "Verify mode, duration and references. An accepted job is not ready. "
         "Check existing jobs on the source service."),
        ("unsupported", "OpenRouter: BYOK; Kie.ai: старый callback" if ru else "OpenRouter: BYOK; Kie.ai: old callback",
         "Не переносите настройки маршрутов и старый обработчик callback без изменений. "
         "Если это обязательное условие, не переключайте трафик."
         if ru else "Do not carry over routing settings or the old callback handler unchanged. "
         "If they are mandatory, do not switch traffic."),
    )
    items = "".join(
        f"<details><summary><strong>{status}</strong> · {escape(label)}</summary><p>{escape(note)}</p></details>"
        for status, label, note in entries
    )
    title = "Переход с другого API" if ru else "Migrating from another API"
    note = (
        "Выберите знакомый сценарий. Сверено 21 декабря 2026 г. по публичным контрактам. "
        "Цены и равенство моделей не проверялись."
        if ru else "Choose your scenario. Public contracts reviewed on 21 December 2026. "
        "Prices and model equivalence were not verified."
    )
    checklist = (
        "Сначала проверьте один согласованный пример. Ограничьте ожидание и частоту опроса статуса. "
        "При неопределённом результате проверьте историю, не повторяйте отправку автоматически. "
        "При расхождении оставьте старую конфигурацию и завершите уже отправленные задачи на исходном API."
        if ru else "Start with one approved sample. Bound your waiting time and status polling frequency. "
        "Check history if submission is uncertain; do not retry automatically. "
        "If the result differs, keep the old configuration and finish submitted jobs on the source API."
    )
    start = "Быстрый старт" if ru else "Quick Start"
    return (
        f'<section id="migration"><h2>{title}</h2><p>{note}</p>{items}<p>{checklist}</p>'
        f'<p><a href="#connect">{start}</a></p></section>'
    )
