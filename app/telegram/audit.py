"""Cabinet telemetry: classify input without storing any of its contents."""
from aiogram.types import CallbackQuery, Message

# Stable UI action names only. Never copy a callback argument (including UUIDs)
# or an unrecognized action from Telegram into the log.
BUTTONS = frozenset("""
    accept_legal admin_account admin_app admin_app_key admin_approve admin_apps
    admin_argolink_pool admin_argolink_pool_add admin_attachment admin_catalog
    admin_catalog_import admin_credentials admin_credit admin_dev admin_dev_invoice
    admin_dev_quote admin_dev_status admin_dev_view admin_disable admin_enable
    admin_form admin_fx admin_fx_auto admin_fx_manual admin_health admin_infai
    admin_menu admin_mute admin_ops admin_partners admin_partners_all
    admin_partners_search admin_payments admin_reject admin_stw admin_support
    admin_support_page admin_threshold_history admin_ticket admin_ticket_close
    admin_transfer api_keys attachment balance confirm delete dev docs docs_agent
    docs_model docs_models docs_pdf history key key_create key_revoke key_webhook
    legal_accept_current legal_documents main_menu more_menu payment payment_cancel
    payment_email payments referrals register search_prompt settings support
    support_new support_page ticket topup topup_method trial_model trials
""".split())


def message_command(text: str) -> str:
    """Parse like the existing cabinet command handler."""
    return text.strip().split(" ", 1)[0].split("@", 1)[0]


def classify_interaction(event: Message | CallbackQuery) -> tuple[str, str]:
    if isinstance(event, CallbackQuery):
        name = (event.data or "").partition(":")[0]
        return "button", name if name in BUTTONS else "other"
    command = message_command(event.text or "")
    if command in {"/start", "/app", "/cancel"}:
        return "command", command[1:]
    if command.startswith("/"):
        return "command", "other"
    if event.text is not None:
        return "input", "text"
    if event.document or event.photo or event.video or event.audio or event.voice or event.animation:
        return "input", "attachment"
    return "input", "other"
