"""Model-scoped Seedance 2.6 receipt amounts, independent of price configuration."""

from decimal import Decimal, InvalidOperation

USAGE_POLICY = "seedance-26-exact-video-input-v1"


def _seconds(value: object, *, whole: bool = True) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("invalid_seedance_26_usage")
    try:
        seconds = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("invalid_seedance_26_usage") from exc
    if not seconds.is_finite() or not 0 <= seconds <= 60:
        raise ValueError("invalid_seedance_26_usage")
    granularity = Decimal(1) if whole else Decimal("0.01")
    if seconds != seconds.quantize(granularity):
        raise ValueError("invalid_seedance_26_usage")
    return seconds


def seedance_26_usage(
    usage: object, *, reserved: object, output_seconds: object, has_video_input: bool,
) -> str:
    """Return canonical billable seconds, or send unsupported evidence to reconciliation."""
    if not isinstance(usage, dict):
        raise ValueError("invalid_seedance_26_usage")
    output = _seconds(usage.get("output_seconds"))
    reference = _seconds(usage.get("reference_video_seconds", None if has_video_input else 0))
    total = _seconds(usage.get("billed_seconds"))
    if not 4 <= output <= 30 or output != _seconds(output_seconds) or total != output + reference:
        raise ValueError("invalid_seedance_26_usage")
    if has_video_input:
        if not 2 <= reference <= 30:
            raise ValueError("invalid_seedance_26_usage")
        total = _seconds(usage.get("billed_seconds_exact"), whole=False)
        minimum_reference = (2 * int(output) + 2) // 3
        if not output + minimum_reference <= total <= output + 30:
            raise ValueError("invalid_seedance_26_usage")
    elif reference != 0:
        raise ValueError("invalid_seedance_26_usage")
    if total > _seconds(reserved):
        raise ValueError("invalid_seedance_26_usage")
    return format(total.normalize(), "f")
