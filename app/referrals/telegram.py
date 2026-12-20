from app.infrastructure.config import get_settings
from app.referrals.service import (
    API_TOPUP_RATE,
    DEVELOPMENT_ORDER_RATE,
    get_or_create_profile,
    rate_percent,
    referral_stats,
)
from app.referrals.web_context import share_link
from app.referrals.web_switch import web_referrals_enabled
from app.telegram.i18n import t
from app.telegram.ui import keyboard, show


async def show_program(event, db, partner) -> None:
    profile = await get_or_create_profile(db, partner.id)
    stats = await referral_stats(db, partner.id)
    username = (get_settings().telegram_bot_username or "").lstrip("@")
    link = f"https://t.me/{username}?start=ref_{profile.code}" if username else None
    text = t(
        "referral.home", rate_percent(DEVELOPMENT_ORDER_RATE), rate_percent(API_TOPUP_RATE),
        stats["invited"], stats["balance_rub"],
    )
    buttons = []
    if link:
        text += t('referral.link', link)
        buttons.append((t('button.open_referral'), link))
    else:
        text += t('referral.code', profile.code)
    web = share_link(profile.code, enabled=await web_referrals_enabled(db))
    if web:
        text += t("referral.web", web)
        buttons.append((t("button.web_referral"), web))
    await show(event, text, keyboard(*buttons) if buttons else keyboard())
