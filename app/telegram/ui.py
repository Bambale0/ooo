import asyncio
import logging
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.telegram.i18n import t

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
    return f"{aware.astimezone(MSK).strftime(fmt)} {t('time.moscow')}"


def transaction_label(operation_type: str) -> str:
    return t({
        "generation_charge": "status.20",
        "payment_credit": "status.21",
        "payment_refund_adjustment": "status.22",
        "manual_adjustment": "status.23",
    }.get(operation_type, "status.24"))


def keyboard(*buttons: tuple[str, str], back: str | None = "main_menu") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for label, data in buttons:
        if data.startswith("https://"):
            builder.button(text=label, url=data, style="primary")
        else:
            builder.button(text=label, callback_data=data, style="primary")
    if back:
        builder.button(text=t('button.back'), callback_data=back, style="primary")
    return builder.adjust(1).as_markup()


def home_keyboard(*, admin: bool = False, director: bool = False) -> InlineKeyboardMarkup:
    """Mobile-first bot actions; Studio only launches from native Telegram controls."""
    builder = InlineKeyboardBuilder()
    actions = [
        (t('button.development'), "5372981976804366741", "dev:start"),
        (t('button.balance'), "5375296873982604963", "balance"),
        (t('button.keys'), "5330115548900501467", "api_keys:0"),
        (t('button.history'), "5431736674147114227", "history:0"),
        (t('button.referrals'), "5357080225463149588", "referrals"),
        (t('button.docs'), "5373098009640836781", "docs"),
        (t('button.support'), "5465300082628763143", "support"),
        (t('button.more'), "5449428597922079323", "more_menu"),
    ]
    if admin or director:
        actions.append(("🎬 Режиссёр", None, "d:home"))
    if admin:
        actions.append(("Администратор", "5330115548900501467", "admin_menu"))
    for label, icon_id, callback in actions:
        builder.button(text=label, icon_custom_emoji_id=icon_id, callback_data=callback, style="primary")
    builder.adjust(1, 2, 2, 2, 1, *([1] if admin or director else []), *([1] if admin else []))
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
    "queued": "status.0",
    "submitting": "status.1",
    "processing": "status.2",
    "completed": "status.3",
    "failed": "status.4",
    "cancelled": "status.5",
    "reconciliation_required": "status.6",
    "active": "status.7",
    "creating": "status.8",
    "creation_unknown": "status.9",
    "paid": "status.10",
    "paid_waiting_credit": "status.11",
    "credited": "status.12",
    "expired": "status.13",
    "refunded": "status.14",
    "partially_refunded": "status.15",
    "open": "status.16",
    "in_progress": "status.17",
    "closed": "status.18",
}


def status_label(value: str) -> str:
    return t(STATUS.get(value, "status.19"))
