"""Scoped API Studio launch through the Telegram chat menu and /app only."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetChatMenuButton, SetMyCommands
from aiogram.types import MenuButtonCommands, MenuButtonWebApp

from app.infrastructure.config import get_settings
from app.telegram.app import open_studio, set_bot_commands
from app.telegram.ui import home_keyboard


async def test_native_menu_and_quick_command_use_same_studio_path_without_chat_overrides(monkeypatch):
    monkeypatch.setattr(get_settings(), "public_api_base_url", "https://studio.example.org")
    bot = SimpleNamespace(
        set_my_commands=AsyncMock(), get_chat_menu_button=AsyncMock(return_value=MenuButtonCommands()),
        set_chat_menu_button=AsyncMock(),
    )
    await set_bot_commands(bot)
    assert [cmd.command for cmd in bot.set_my_commands.call_args.args[0]] == ["start", "app", "cancel"]
    bot.get_chat_menu_button.assert_awaited_once_with(request_timeout=8)
    args = bot.set_chat_menu_button.call_args.kwargs
    menu = args["menu_button"]
    assert set(args) == {"menu_button", "request_timeout"}
    assert isinstance(menu, MenuButtonWebApp)
    assert menu.web_app.url == "https://studio.example.org/cabinet-ui/telegram/"
    returned = MenuButtonWebApp.model_validate(menu.model_dump(), context={"bot": bot})
    assert returned.bot is bot and returned != menu
    bot.get_chat_menu_button.return_value = returned
    await set_bot_commands(bot)
    assert bot.set_chat_menu_button.await_count == 1
    message = SimpleNamespace(chat=SimpleNamespace(type="private"), answer=AsyncMock())
    await open_studio(message)
    [[button]] = message.answer.call_args.kwargs["reply_markup"].inline_keyboard
    assert button.web_app.url == menu.web_app.url and button.url is None
    group = SimpleNamespace(chat=SimpleNamespace(type="group"), answer=AsyncMock())
    await open_studio(group)
    group.answer.assert_not_called()
    for admin in (False, True):
        buttons = [b for row in home_keyboard(admin=admin).inline_keyboard for b in row]
        assert not any(b.web_app or b.url for b in buttons)
        assert ("admin_menu" in {b.callback_data for b in buttons}) is admin


async def test_navigation_registration_failure_does_not_break_bot_or_leak_diagnostics(monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "public_api_base_url", "https://studio.example.org")
    bot = SimpleNamespace(
        set_my_commands=AsyncMock(
            side_effect=TelegramBadRequest(SetMyCommands(commands=[]), "never-log-private-input"),
        ),
        get_chat_menu_button=AsyncMock(
            side_effect=TelegramBadRequest(GetChatMenuButton(), "never-log-private-input"),
        ),
        set_chat_menu_button=AsyncMock(),
    )
    await set_bot_commands(bot)
    assert bot.get_chat_menu_button.await_count == 1
    assert "telegram_commands_registration_failed" in caplog.text
    assert "telegram_studio_menu_registration_failed" in caplog.text
    assert "never-log-private-input" not in caplog.text
    bot.set_chat_menu_button.assert_not_called()


async def test_invalid_https_origin_does_not_publish_a_menu(monkeypatch):
    monkeypatch.setattr(get_settings(), "public_api_base_url", "http://localhost:8000")
    bot = SimpleNamespace(set_my_commands=AsyncMock(), get_chat_menu_button=AsyncMock())
    await set_bot_commands(bot)
    assert [cmd.command for cmd in bot.set_my_commands.call_args.args[0]] == ["start", "cancel"]
    bot.get_chat_menu_button.assert_not_called()
