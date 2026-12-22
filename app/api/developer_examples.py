"""Public source examples pinned to the tested integrations checkout."""

from html import escape

from app.infrastructure.config import get_settings

OFFICIAL_REPOSITORY = "https://github.com/neuronych/api-integrations"
SOURCE_TREE_URL = "https://github.com/neuronych/api-integrations/tree/83877ae4c007371ecaff0ad394a73f4cf7385d5f"
_QUICKSTART = frozenset({"chat/completions", "images/generations", "images/edits", "videos/generations"})
_SDK = _QUICKSTART | {"responses"}
_N8N = _QUICKSTART - {"images/edits"}


def render_developer_examples(lang: str, *, protocols: frozenset[str] | None = None) -> str:
    """No model-specific examples beyond the protocols verified at this pin."""
    # Do not publish arbitrary hosts, query strings, or a personal repository
    # if an operator misconfigures this public source link.
    repo = get_settings().public_integrations_repository_url.rstrip("/")
    if repo != OFFICIAL_REPOSITORY:
        return ""
    ru = lang == "ru"
    entries = (
        ("examples/api-quickstart", "cURL / Quickstart", _QUICKSTART,
         "Публичный каталог и офлайн-примеры." if ru else "Public catalog and offline examples."),
        ("sdk/python", "Python SDK", _SDK,
         "Предварительная версия из исходников, не опубликована в PyPI."
         if ru else "Source preview, not published on PyPI."),
        ("sdk/typescript", "TypeScript SDK", _SDK,
         "Предварительная версия из исходников, не опубликована в npm."
         if ru else "Source preview, not published on npm."),
        ("sdk/n8n", "n8n", _N8N,
         "Ручные неактивные шаблоны. Импорт и запуск не проверены."
         if ru else "Inactive manual templates. Import and execution not verified."),
    )
    items = "".join(
        f'<li><a href="{escape(f"{SOURCE_TREE_URL}/{path}", quote=True)}" rel="external">{label}</a> — {status}</li>'
        for path, label, supported, status in entries
        if protocols is None or protocols & supported
    )
    title = "Примеры интеграции и SDK на GitHub" if ru else "Integration examples and SDKs on GitHub"
    note = (
        "Примеры показывают протокол. Параметры и доступность модели сверяйте по её справочнику. "
        "Секретные ключи в примерах не используются."
        if ru else
        "Examples demonstrate protocols. Check the model reference for current parameters and availability. "
        "Examples do not contain secret API keys."
    )
    return (
        f'<p><a href="{escape(repo, quote=True)}" rel="external">{title}</a></p>'
        + (f"<p>{note}</p><ul>{items}</ul>" if items else "")
    )
