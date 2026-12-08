"""Model-scoped HappyWan prices and exact upstream video usage."""

from decimal import Decimal, InvalidOperation

MODEL = "happywan"
MARKUP = Decimal("1.50")
COST_SHARE = Decimal("0.80")


def happywan_smoke_allowed(partner, settings) -> bool:
    # Follow the existing Telegram operator identity, but additionally pin the
    # authorized active API partner. Do not grant the general database admin role.
    return bool(
        settings.happywan_smoke_admin_partner_id
        and settings.admin_telegram_id
        and partner.status == "active"
        and partner.id == settings.happywan_smoke_admin_partner_id
        and partner.telegram_id == settings.admin_telegram_id
    )


def happywan_rate(cost: Decimal, fx: Decimal, *, only_tm: bool = False) -> Decimal:
    if not cost.is_finite() or not fx.is_finite() or cost <= 0 or fx <= 0:
        raise ValueError("invalid_happywan_procurement")
    cost_rub = cost * fx
    return cost_rub + MARKUP if only_tm else cost_rub / COST_SHARE


def _seconds(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError("invalid_happywan_usage")
    try:
        # str(float) preserves the JSON number's practical decimal value while
        # avoiding Decimal's binary float expansion.
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("invalid_happywan_usage") from exc
    if not parsed.is_finite() or not 0 <= parsed <= 90:
        raise ValueError("invalid_happywan_usage")
    return parsed


def happywan_usage(usage: object, *, reserved: object, has_video_input: bool) -> str:
    """Lack of verified upstream usage is a reconciliation case, not an estimate."""
    if not isinstance(usage, dict):
        raise ValueError("invalid_happywan_usage")
    total = _seconds(usage.get("billed_seconds"))
    output = _seconds(usage.get("output_seconds"))
    reference = _seconds(usage.get("reference_video_seconds", None if has_video_input else 0))
    if not 2 <= output <= 45 or reference > 45 or total != output + reference:
        raise ValueError("invalid_happywan_usage")
    if has_video_input:
        # The provider's legacy three fields are whole seconds; with video
        # input only billed_seconds_exact is the billable hundredth-second value.
        total = _seconds(usage.get("billed_seconds_exact"))
        if reference < 2 or total < 4 or total != total.quantize(Decimal("0.01")):
            raise ValueError("invalid_happywan_usage")
    elif reference != 0:
        raise ValueError("invalid_happywan_usage")
    if total > _seconds(reserved):
        raise ValueError("invalid_happywan_usage")
    # Canonical JSON-safe Decimal representation also makes a repeated poll
    # compare equal even if the vendor varies its formatting of the same value.
    return format(total.normalize(), "f")
