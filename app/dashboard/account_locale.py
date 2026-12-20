"""Language for public account enrollment, independently of identity and billing."""

from html import escape

from fastapi import Request

COOKIE = "cabinet_ui_language"
LANGUAGES = {"en", "ru"}


def account_locale(request: Request | None, saved: str = "") -> str:
    if request is not None:
        explicit = request.query_params.get("lang")
        if explicit in LANGUAGES:
            return explicit
    if saved in LANGUAGES:
        return saved
    if request is not None and (preference := request.cookies.get(COOKIE)) in LANGUAGES:
        return preference
    return "ru"


def english_signup(provider: str, data: dict, settings, referral: bool, message: str) -> str:
    name = "GitHub" if provider == "github" else "Yandex ID"
    notices = {
        "Укажите имя или компанию и проект (от 2 до 255 символов).":
            "Enter your name or company and project (2 to 255 characters each).",
        "Для регистрации примите оба документа.": "Accept both documents to create an account.",
        "Регистрация временно недоступна. Повторите попытку позже.":
            "Registration is temporarily unavailable. Try again later.",
    }
    text = notices.get(message, "We could not complete registration. Try again." if message else "")
    disclosure = (
        "<p>A referral cookie retains the invitation for 24 hours. If it is still valid when you "
        "register, the partner may earn a reward on confirmed API balance top-ups. Your price does not change.</p>"
        if referral else ""
    )
    return (
        f'<section class="login-card"><h1>Register with {name}</h1>'
        f'<p>{name} was verified. Telegram is not required for registration or sign-in.</p>'
        f'<p>If you already have a funded account, sign in and link {name} in settings. '
        'This registration creates a separate account.</p>'
        f'{disclosure}<p role="status">{escape(text)}</p>'
        f'<form class="signup-form" method="post" action="/cabinet/{provider}/register">'
        f'<input type="hidden" name="csrf" value="{escape(data["csrf"], quote=True)}">'
        '<label>Company or name<input name="company_name" required minlength="2" maxlength="255"></label>'
        '<label>Project name<input name="project_name" required minlength="2" maxlength="255"></label>'
        f'<p>Document version: {escape(data["legal_version"])}</p>'
        '<p>The Russian originals below are authoritative.</p>'
        '<label class="consent"><input type="checkbox" name="accepted_terms" value="yes" required> <span>'
        f'I accept the <a href="{escape(settings.terms_url, quote=True)}" target="_blank" rel="noopener noreferrer">'
        'Terms of Use (Russian original)</a></span></label>'
        '<label class="consent"><input type="checkbox" name="accepted_privacy" value="yes" required> <span>'
        f'I accept the <a href="{escape(settings.privacy_policy_url, quote=True)}" target="_blank"'
        ' rel="noopener noreferrer">Privacy Policy (Russian original)</a></span></label>'
        '<button class="primary" type="submit">Create account</button></form>'
        '<a href="/cabinet?lang=en">Back to sign-in</a></section>'
    )


def english_login(csrf: str, model: str, bot: str, yandex: bool, github: bool) -> str:
    fields = (
        f'<input type="hidden" name="csrf" value="{escape(csrf, quote=True)}">'
        f'<input type="hidden" name="model" value="{escape(model, quote=True)}">'
    )
    content = '<section class="login-card"><h1>Partner dashboard</h1><a href="/cabinet?lang=ru" lang="ru">Русский</a>'
    if not (bot or yandex or github):
        content += "<p>Sign-in is temporarily unavailable.</p>"
    if bot:
        content += (
            '<p>Sign in with the Telegram account linked to this dashboard.</p>'
            '<div class="telegram-widget"><script async src="https://telegram.org/js/telegram-widget.js?22"'
            f' data-telegram-login="{escape(bot, quote=True)}"'
            ' data-size="large" data-radius="8" data-userpic="false"'
            ' data-onauth="NeironychTelegramAuth(user)"></script></div>'
            '<p id="login-error" class="error" role="alert" hidden></p>'
        )
    if yandex:
        content += (
            '<form class="login-options" method="post" action="/cabinet/yandex/start">' + fields +
            '<button type="submit" name="mode" value="login" class="outline">Sign in with Yandex ID</button>'
            '<button type="submit" name="mode" value="register" class="outline">Register with Yandex ID</button></form>'
        )
    if github:
        content += (
            '<form class="login-options" method="post" action="/cabinet/github/start">' + fields +
            '<button type="submit" class="outline">Continue with GitHub</button></form>'
        )
    return content + '</section>'
