from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from decimal import localcontext

import pytest
from pydantic import ValidationError

from app.catalog.comparison import RateSnapshot, Variant
from app.catalog.estimates import FxSnapshot, UsageLine, estimate

NOW = datetime(2026, 12, 21, tzinfo=UTC)
FX = FxSnapshot(snapshot_id="fx-1", rub_per_usd=D(100), retrieved_at=NOW, expires_at=NOW + timedelta(days=1))


def line(ours="1", theirs="0.01", volume=1, unit="image", source="kie", **changes):
    variant = Variant(model="text" if "token" in unit else "sample", version="v1",
                      modality="text" if "token" in unit else "image",
                      mode="default", resolution="default", size="default", reference="none",
                      tier="standard", unit=unit)
    values = dict(
        variant=variant, retrieved_at=NOW, valid_from=NOW, expires_at=NOW + timedelta(days=2),
        mapping="exact", confidence="verified", source_url="https://example.org/rates",
        digest="a" * 64, parser_version="v1", per=1, fee_profile="card",
        fee_fraction=D(0), discount_fraction=D(0),
    )
    return UsageLine(
        catalog=RateSnapshot(**values, source="catalog", snapshot_id="own", currency="RUB", price=D(ours)),
        other=RateSnapshot(**(values | changes), source=source, snapshot_id="alt",
                           price=D(theirs) if theirs is not None else None, currency="USD"),
        volume=volume,
    )


def quote(*lines, when=NOW, fx=FX):
    return estimate(lines, as_of=when, fx=fx, max_lines=5, max_volume=10**9)


def test_separate_units_adjustments_and_reproducibility():
    lines = (
        line("0.001", "20", 10000, "input_token", "openrouter", per=1000000),
        line("0.002", "40", 1000, "output_token", "openrouter", per=1000000),
        line("0", "0", 3000, "cache_read_token", "openrouter", per=1000000),
        line("5", "0.1", 2, fee_fraction=D("0.10"), discount_fraction=D("0.20"), source="openrouter"),
    )
    with localcontext() as ctx:
        ctx.prec = 5
        result = quote(*lines)
    assert result == quote(*lines)
    assert result.monthly.catalog_rub == D("22.00")
    assert result.monthly.other_rub == D("41.60")
    assert result.monthly.saving_rub == D("19.60")
    assert result.monthly.saving_percent == D("47.12")
    assert result.annual_if_unchanged.saving_rub == D("235.20")
    assert result.lines[0].catalog_id == "own" and result.lines[0].other_id == "alt"
    assert result.fx_id == "fx-1" and result.as_of == NOW


def test_negative_saving_and_free_alternative():
    result = quote(line("3", "0.02", 4))
    assert result.monthly.saving_rub == D("-4.00")
    assert result.monthly.saving_percent == D("-50.00")
    free = quote(line(theirs="0"))
    assert free.monthly.saving_rub == D("-1.00")
    assert free.monthly.saving_percent is None
    assert quote(line(volume=0)).monthly.saving_percent is None


def test_no_intermediate_rounding():
    result = quote(line("0.002", "0.00005"), line("0.003", "0.00005"))
    assert result.monthly.catalog_rub == D("0.01")
    assert result.monthly.other_rub == D("0.01")
    assert result.annual_if_unchanged.catalog_rub == D("0.06")


@pytest.mark.parametrize(("changes", "reason"), [
    ({"theirs": None}, "missing_price"), ({"mapping": "partial"}, "partial"),
    ({"fee_fraction": None}, "unknown_adjustment"), ({"confidence": "unverified"}, "unverified"),
])
def test_one_missing_component_blocks_misleading_total(changes, reason):
    result = quote(line(), line(**changes))
    assert result.lines[0].amounts is not None and result.lines[1].reason == reason
    assert result.monthly is None and result.annual_if_unchanged is None


def test_fx_boundaries_and_no_simulated_refresh():
    assert quote(line(), when=FX.expires_at).lines[0].reason == "fx_unavailable"
    assert quote(line(), fx=None).monthly is None
    assert quote(line(), when=NOW + timedelta(days=2)).lines[0].reason == "stale"
    with pytest.raises(ValidationError):
        FxSnapshot(snapshot_id="fx", rub_per_usd=D(0), retrieved_at=NOW, expires_at=FX.expires_at)


@pytest.mark.parametrize("volume", [-1, 0.1, True, 10**9 + 1])
def test_invalid_volume(volume):
    with pytest.raises(ValueError):
        quote(line(volume=volume))


def test_guardrails_and_profiles():
    for batch in [(), (line(),) * 6, (line(), line(source="openrouter")), (line(), line(fee_profile="business"))]:
        with pytest.raises(ValueError):
            quote(*batch)

def test_rub_does_not_depend_on_fx_and_default_context_is_isolated():
    original = line()
    rub = original.other.model_dump() | {"currency": "RUB", "price": D("2.555")}
    item = UsageLine(catalog=original.catalog, other=RateSnapshot(**rub), volume=1)
    result = quote(item, fx=None)
    assert result.fx_id is None
    assert result.monthly.other_rub == D("2.56")
    assert result.monthly.saving_rub == D("1.56")
