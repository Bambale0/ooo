"""Anonymous cabinet chrome must keep the login card out of the flex header."""

import re

import pytest

from app.dashboard import github_login, yandex
from app.infrastructure.config import get_settings


@pytest.mark.parametrize("language", ["ru", "en"])
async def test_cabinet_login_keeps_landmarks_separate(client, monkeypatch, language):
    monkeypatch.setattr(get_settings(), "telegram_bot_username", "example_api_bot")
    monkeypatch.setattr(yandex, "configured", lambda: True)
    monkeypatch.setattr(yandex, "configuration_errors", lambda: ())
    monkeypatch.setattr(github_login, "available", lambda: True)

    response = await client.get("/cabinet", params={"lang": language})
    assert response.status_code == 200 and 'no-store' in response.headers['cache-control']
    assert f'<html lang="{language}">' in response.text
    assert re.search(r'<header class="topbar">.*?</nav></header>\s*<main id="main".*?</main>\s*<footer', response.text)
    assert 'data-telegram-login="example_api_bot"' in response.text
    assert 'action="/cabinet/yandex/start"' in response.text
    assert 'name="mode" value="login"' in response.text
    assert 'name="mode" value="register"' in response.text
    assert 'action="/cabinet/github/start"' in response.text
    assert f'href="/cabinet?lang={"en" if language == "ru" else "ru"}"' in response.text
