import asyncio
import logging
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.infrastructure.config import get_settings

logger = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")


def format_msk(value: object, fmt: str = "%d.%m.%Y %H:%M") -> str:
    """Localize only rendered text; naive DB datetimes represent UTC.

    Never depend on the process timezone or modify persisted timestamps.
    This matches the existing Moscow timezone of the admin usage report.
    """
    if not isinstance(value, datetime):
        return str(value or "—")
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return f"{aware.astimezone(MSK).strftime(fmt)} МСК"


def transaction_label(operation_type: str) -> str:
    return {
        "generation_charge": "Списание",
        "payment_credit": "Пополнение",
        "payment_refund_adjustment": "Возврат платежа",
        "manual_adjustment": "Корректировка баланса",
    }.get(operation_type, "Операция")


def keyboard(*buttons: tuple[str, str], back: str | None = "main_menu") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for label, data in buttons:
        if data.startswith("https://"):
            builder.button(text=label, url=data, style="primary")
        else:
            builder.button(text=label, callback_data=data, style="primary")
    if back:
        builder.button(text="← Назад", callback_data=back, style="primary")
    return builder.adjust(1).as_markup()


def home_keyboard(*, admin: bool = False) -> InlineKeyboardMarkup:
    """Mobile-first hub: two primary paths, compact grouped secondary actions."""
    builder = InlineKeyboardBuilder()
    actions = [
        ("Заказать разработку бота", "5372981976804366741", "dev:start"),
        ("Веб-кабинет", "5399898266265475100", get_settings().public_api_base_url.rstrip("/") + "/cabinet"),
        ("Баланс", "5375296873982604963", "balance"),
        ("API-ключи", "5330115548900501467", "api_keys:0"),
        ("История", "5431736674147114227", "history:0"),
        ("Партнёрская программа", "5357080225463149588", "referrals"),
        ("Документация", "5373098009640836781", "docs"),
        ("Поддержка", "5465300082628763143", "support"),
        ("Ещё", "5449428597922079323", "more_menu"),
    ]
    if admin:
        actions.append(("Администратор", "5330115548900501467", "admin_menu"))
    for label, icon_id, callback in actions:
        if callback.startswith("https://"):
            builder.button(text=label, icon_custom_emoji_id=icon_id, url=callback, style="primary")
        else:
            builder.button(text=label, icon_custom_emoji_id=icon_id, callback_data=callback, style="primary")
    builder.adjust(1, 1, 2, 2, 2, *([1] if admin else []))
    return builder.as_markup()



async def highlight_pressed(event: CallbackQuery) -> None:
    """Best-effort feedback; a Telegram edit failure must not cancel the action."""
    if not isinstance(event.message, Message) or not event.message.reply_markup or not event.data:
        return
    try:
        # Incoming markup is bound to a live Bot. Copy only Telegram fields,
        # never its private HTTP session / event loop state.
        markup = InlineKeyboardMarkup.model_validate(event.message.reply_markup.model_dump())
        matched = False
        for row in markup.inline_keyboard:
            for button in row:
                pressed = button.callback_data == event.data
                button.style = "success" if pressed else "primary"
                matched |= pressed
        if matched:
            async with asyncio.timeout(1.5):
                await event.message.edit_reply_markup(reply_markup=markup)
    except (TelegramAPIError, TimeoutError):
        pass
    except Exception as exc:
        # Cosmetic feedback must not suppress the requested action. Avoid
        # logging the callback, message content, or raw transport exception.
        logger.warning("cabinet_feedback_failed", extra={"error_type": type(exc).__name__})


async def show(
    event: Message | CallbackQuery,
    text: str,
    markup: InlineKeyboardMarkup | None = None,
    *,
    parse_mode: str | None = None,
) -> None:
    if isinstance(event, CallbackQuery):
        try:
            await event.message.edit_text(text, reply_markup=markup or keyboard(), parse_mode=parse_mode)
        except TelegramBadRequest as exc:
            if "message is not modified" not in exc.message:
                raise
    else:
        await event.answer(text, reply_markup=markup or keyboard(), parse_mode=parse_mode)


STATUS = {
    "queued": "В очереди",
    "submitting": "Отправляется",
    "processing": "Выполняется",
    "completed": "Готово",
    "failed": "Ошибка",
    "cancelled": "Отменено",
    "reconciliation_required": "Проверяется оператором",
    "active": "Ожидает оплаты",
    "creating": "Счёт создаётся",
    "creation_unknown": "Создание счёта проверяется оператором",
    "paid": "Оплачен",
    "paid_waiting_credit": "Оплачен, ожидает зачисления",
    "credited": "Зачислен",
    "expired": "Срок истёк",
    "refunded": "Возвращён",
    "partially_refunded": "Частичный возврат",
    "open": "Открыто",
    "in_progress": "В работе",
    "closed": "Закрыто",
}


def status_label(value: str) -> str:
    return STATUS.get(value, "Проверяется")
