"""Reproducible monthly estimates, independent from billing, settlement and the current FX feed."""

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from typing import Self

from pydantic import AwareDatetime, Field, model_validator

from app.catalog.comparison import FrozenInput, Label, Rate, RateSnapshot, compare_rates

CENT = Decimal("0.01")


class FxSnapshot(FrozenInput):
    snapshot_id: Label
    rub_per_usd: Rate = Field(gt=0)
    retrieved_at: AwareDatetime
    expires_at: AwareDatetime

    @model_validator(mode="after")
    def check_interval(self) -> Self:
        if self.expires_at <= self.retrieved_at:
            raise ValueError("invalid FX window")
        return self


class UsageLine(FrozenInput):
    catalog: RateSnapshot
    other: RateSnapshot
    volume: int = Field(ge=0, le=10**18)


@dataclass(frozen=True)
class Amounts:
    catalog_rub: Decimal
    other_rub: Decimal
    saving_rub: Decimal
    saving_percent: Decimal | None


@dataclass(frozen=True)
class LineResult:
    catalog_id: str
    other_id: str
    reason: str
    amounts: Amounts | None


@dataclass(frozen=True)
class Estimate:
    as_of: datetime
    fx_id: str | None
    lines: tuple[LineResult, ...]
    monthly: Amounts | None
    annual_if_unchanged: Amounts | None
    definition_version: int = 1


def _cost(rate: RateSnapshot, volume: int, fx: FxSnapshot | None) -> Decimal:
    # Only called for exact rates. The adapter must supply explicit zero adjustments.
    conversion = Decimal(1) if rate.currency == "RUB" else fx.rub_per_usd
    return (rate.price * volume * conversion * (1 - rate.discount_fraction)
            * (1 + rate.fee_fraction) / rate.per)


def _amounts(ours: Decimal, theirs: Decimal) -> Amounts:
    ours, theirs = ours.quantize(CENT), theirs.quantize(CENT)
    saving = theirs - ours
    return Amounts(ours, theirs, saving, (100 * saving / theirs).quantize(CENT) if theirs else None)


def estimate(lines: tuple[UsageLine, ...], *, as_of: datetime, fx: FxSnapshot | None,
             max_lines: int, max_volume: int) -> Estimate:
    """Compare one competitor and fee profile. Caller provides limits from configuration."""
    if not 0 < len(lines) <= max_lines or any(line.volume > max_volume for line in lines):
        raise ValueError("invalid estimate size")
    if len({(line.other.source, line.other.fee_profile, line.catalog.fee_profile) for line in lines}) != 1:
        raise ValueError("mixed sources or fee profiles")
    results = []
    ours = theirs = Decimal(0)
    fx_id = None
    with localcontext(Context(prec=180, rounding=ROUND_HALF_UP)):
        for line in lines:
            catalog, other = line.catalog, line.other
            reason = compare_rates(catalog, other, as_of)
            if reason == "exact" and other.currency == "USD":
                if fx is None or not fx.retrieved_at <= as_of < fx.expires_at:
                    reason = "fx_unavailable"
                else:
                    fx_id = fx.snapshot_id
            amounts = None
            if reason == "exact":
                left, right = _cost(catalog, line.volume, fx), _cost(other, line.volume, fx)
                ours += left
                theirs += right
                amounts = _amounts(left, right)
            results.append(LineResult(catalog.snapshot_id, other.snapshot_id, reason, amounts))
        if any(result.amounts is None for result in results):
            return Estimate(as_of, fx_id, tuple(results), None, None)
        return Estimate(as_of, fx_id, tuple(results), _amounts(ours, theirs), _amounts(ours * 12, theirs * 12))
