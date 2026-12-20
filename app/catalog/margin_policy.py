"""Cohort-specific minimum gross margin; all arithmetic uses exact Decimal."""

from decimal import ROUND_CEILING, Decimal

from fastapi import HTTPException


def minimum_partner_price(
    base: Decimal, procurement_usdt: Decimal, fx: Decimal | None, margin: Decimal,
) -> Decimal:
    """Keep the base tariff or round the minimum viable RUB price up to a cent.

    A zero margin denotes the legacy cohort: its existing pricing policy is
    untouched. Call only when publishing a tariff, never when quoting usage.
    """
    if margin == 0:
        return base
    if (
        fx is None or not fx.is_finite() or fx <= 0
        or not margin.is_finite() or not Decimal(0) < margin < Decimal(1)
        or not procurement_usdt.is_finite() or procurement_usdt < 0
        or not base.is_finite() or base < 0
    ):
        raise HTTPException(503, "provider_temporarily_unavailable")
    floor = (procurement_usdt * fx / (Decimal(1) - margin)).quantize(
        Decimal("0.01"), rounding=ROUND_CEILING,
    )
    return max(base, floor).quantize(Decimal("0.01"), rounding=ROUND_CEILING)


STANDARD_NEW_COHORT_MARGIN = Decimal("0.42")


def enrollment_margin() -> Decimal:
    from app.infrastructure.config import get_settings

    settings = get_settings()
    if settings.new_partner_margin_42_enabled:
        return STANDARD_NEW_COHORT_MARGIN
    return settings.new_partner_min_gross_margin
