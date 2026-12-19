"""Model-scoped Seedance 2.6 receipt amounts, independent of price configuration."""

from decimal import Decimal, InvalidOperation

from fastapi import HTTPException

from app.catalog.margin_policy import minimum_partner_price
from app.contracts.registry import MODELS, SEEDANCE_26, SEEDANCE_26_FAMILY

PLANNED_GROSS_MARGIN = Decimal("0.35")

USAGE_POLICY = "seedance-26-exact-video-input-v1"


def seedance_26_price_plan(
    fx: Decimal, *, include_video_input: bool = True, model_slug: str = SEEDANCE_26,
) -> list[dict[str, str]]:
    """Calculate proposed RUB/sec; never writes prices or opens the model."""
    if not fx.is_finite() or not 0 < fx < Decimal("1000000000000"):
        raise HTTPException(422, "invalid_fx_rate")
    if model_slug not in SEEDANCE_26_FAMILY:
        raise ValueError("unrecognized_seedance_26_model")
    procurement = MODELS[model_slug]["procurement"]
    rates = [("default", tier["label"], tier["price"]) for tier in procurement["tiers"]]
    if include_video_input:
        rates.extend(("video_input", tier, cost) for tier, cost in procurement["video_input_tiers"].items())
    return [
        {
            "mode": mode,
            "resolution": tier,
            "billing_unit": "second",
            "catalog_cost_usd": str(cost),
            "amount_rub": str(minimum_partner_price(Decimal(0), cost, fx, PLANNED_GROSS_MARGIN)),
        }
        for mode, tier, cost in rates
    ]


def seedance_26_no_reference_plan(fx: Decimal) -> list[dict[str, str]]:
    return seedance_26_price_plan(fx, include_video_input=False)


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
