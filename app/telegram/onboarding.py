"""Private Telegram presentation of the existing canonical onboarding state."""
import re
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.infrastructure.config import get_settings
from app.onboarding import handoff
from app.onboarding.navigation import cabinet_path, intent_label, label, steps
from app.onboarding.service import (
    OnboardingCommand,
    OnboardingIntent,
    OnboardingVersionConflict,
    can_access_onboarding,
    read_onboarding,
    transition_onboarding,
)
from app.telegram.i18n import current_locale, locale_scope
from app.telegram.service import partner_for
from app.telegram.ui import keyboard, show


def _web_base() -> str:
    configured = get_settings().public_api_base_url.rstrip("/")
    parts = urlsplit(configured)
    if parts.scheme != "https" or not parts.hostname or parts.path or parts.query or parts.fragment or parts.username:
        return ""
    return configured


async def _render(event, snapshot, *, changed=False) -> None:
    language = current_locale()
    text = [label("title", language)]
    if snapshot.intent is not None:
        text.append(intent_label(snapshot.intent, language))
    if changed:
        text.append(label("changed", language))
    revision = snapshot.revision
    if snapshot.status == "skipped":
        text.append(label("skipped", language))
        buttons = [(label("resume", language), f"onb:resume:{revision}")]
    else:
        text.append(label("choose", language))
        buttons = [
            (intent_label(value, language), f"onb:select_intent:{revision}:{value.value}") for value in OnboardingIntent
        ]
        buttons.append((label("skip", language), f"onb:skip:{revision}"))
    base = _web_base()
    if base:
        milestones = snapshot.milestones.model_dump()
        for name, path, field in steps(language):
            if field:
                text.append(f'{label(name, language)}: {label("done" if milestones[field] else "not_done", language)}')
            buttons.append((label(name, language), base + path))
        buttons.append((label("web", language), "onb:web"))
    await show(event, "\n".join(text), keyboard(*buttons))


async def handle_start(event, db, token: str) -> None:
    language = current_locale()
    if not get_settings().onboarding_enabled:
        await show(event, label("expired", language))
        return
    partner = await partner_for(db, str(event.from_user.id))
    snapshot = await read_onboarding(db, actor_partner_id=partner.id if partner else None)
    if partner is None or snapshot is None:
        await show(event, label("expired", language))
        return
    requested = await handoff.consume(token, partner.id, "telegram")
    if requested is None:
        await show(event, label("expired", language))
        return
    # Do not change the stored preference. Existing bot language policy
    # takes precedence over an optional hint transported from the web.
    with locale_scope(requested if get_settings().telegram_english_enabled else language):
        await _render(event, snapshot)


async def handle_callback(event, db, data: str) -> None:
    language = current_locale()
    if not get_settings().onboarding_enabled:
        await show(event, label("expired", language))
        return
    partner = await partner_for(db, str(event.from_user.id))
    if partner is None or not await can_access_onboarding(db, partner.id):
        await show(event, label("expired", language))
        return
    if data == "onb:open":
        snapshot = await read_onboarding(db, actor_partner_id=partner.id)
    elif data == "onb:web":
        base = _web_base()
        token = await handoff.issue(partner.id, "web", language) if base else None
        if token is None:
            await show(event, label("try_again", language), keyboard((label("back", language), "onb:open")))
            return
        await show(event, label("web", language), keyboard(
            (label("web", language), base + cabinet_path(language) + "#onb_" + token), back="onb:open",
        ))
        return
    else:
        match = re.fullmatch(r"onb:(select_intent|skip|resume):([0-9]{1,9})(?::([a-z_]{1,24}))?", data)
        if match is None:
            await show(event, label("changed", language), keyboard((label("back", language), "onb:open")))
            return
        action, rev, intent = match.groups()
        try:
            command = OnboardingCommand(action=action, expected_revision=int(rev), intent=intent)
        except ValidationError:
            await show(event, label("changed", language), keyboard((label("back", language), "onb:open")))
            return
        try:
            snapshot = await transition_onboarding(db, actor_partner_id=partner.id, command=command)
        except OnboardingVersionConflict:
            snapshot = await read_onboarding(db, actor_partner_id=partner.id)
            if snapshot is not None:
                await _render(event, snapshot, changed=True)
                return
        await db.commit()
    if snapshot is None:
        await show(event, label("expired", language))
        return
    await _render(event, snapshot)
