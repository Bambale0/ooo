"""Per-update localization for the customer cabinet; never translate callback data."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from app.telegram.locales import en, ru

_locale: ContextVar[str] = ContextVar("telegram_locale", default="ru")


@contextmanager
def locale_scope(language_code: str | None, *, admin: bool = False) -> Iterator[None]:
    primary = (language_code or "").lower().replace("_", "-").split("-")[0]
    token = _locale.set("en" if primary == "en" and not admin else "ru")
    try:
        yield
    finally:
        _locale.reset(token)


def current_locale() -> str:
    return _locale.get()


def t(key: str, *args, **kwargs) -> str:
    template = ru.STRINGS[key]
    if current_locale() == "en":
        template = en.STRINGS.get(key, template)
    return template.format(*args, **kwargs) if args or kwargs else template
