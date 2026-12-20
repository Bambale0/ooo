"""Same neutral labels and fixed destination allowlist for both surfaces."""

from app.onboarding.service import OnboardingIntent

PATH = "/cabinet/onboarding"
INTENTS = {
    OnboardingIntent.EXISTING_PROJECT: ("Подключить существующий проект", "Connect an existing project"),
    OnboardingIntent.MIGRATION: ("Миграция", "Migration"),
    OnboardingIntent.NEW_SERVICE: ("Запустить новый сервис", "Launch a new service"),
    OnboardingIntent.PARTNERSHIP: ("Партнёрство", "Partnership"),
    OnboardingIntent.DEVELOPMENT: ("Заказать разработку", "Request development"),
}
TEXT = {
    "title": ("Начать подключение", "Get started"),
    "choose": ("Выберите цель. Настройку можно пропустить и продолжить позже.",
               "Choose a goal. Skip setup or come back any time."),
    "skip": ("Пропустить", "Skip"),
    "skipped": ("Подключение пропущено.", "Skipped setup."),
    "resume": ("Продолжить", "Resume"),
    "changed": ("Настройки уже изменились. Проверьте текущий выбор.",
                "Setup has changed. Check your current choices."),
    "expired": ("Ссылка истекла или недоступна для этого аккаунта.",
                "This link has expired or is not available for this account."),
    "try_again": ("Ссылка недоступна. Попробуйте ещё раз.", "Link unavailable. Try again."),
    "telegram": ("Продолжить в Telegram", "Continue in Telegram"),
    "web": ("Продолжить в веб-кабинете", "Continue in the dashboard"),
    "back": ("Назад в кабинет", "Back to dashboard"),
    "done": ("подтверждено", "confirmed"),
    "not_done": ("не подтверждено", "not confirmed"),
    "model": ("Модели", "Models"),
    "quickstart": ("Документация", "Documentation"),
    "key": ("Первый API-ключ", "First API key"),
    "topup": ("Первое пополнение", "First top-up"),
    "success": ("Первый успешный запрос", "First successful request"),
    "paid": ("Первый оплаченный запрос", "First paid request"),
}


def label(key: str, language: str) -> str:
    return TEXT[key][language == "en"]


def intent_label(intent: OnboardingIntent, language: str) -> str:
    return INTENTS[intent][language == "en"]


def cabinet_path(language: str) -> str:
    return PATH + ("?lang=en" if language == "en" else "?lang=ru")


def steps(language: str):
    lang = "en" if language == "en" else "ru"
    return (
        ("model", "/cabinet?section=models&lang=" + lang, None),
        ("key", "/cabinet?section=keys&lang=" + lang, "first_api_key_created"),
        ("quickstart", "/docs?lang=" + lang, None),
        ("topup", "/cabinet?section=credits&lang=" + lang, "first_topup_credited"),
        ("success", "/cabinet?section=activity&lang=" + lang, "first_api_success"),
        ("paid", "/cabinet?section=activity&lang=" + lang, "first_paid_api_success"),
    )
