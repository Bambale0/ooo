from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.catalog.comparison import RateSnapshot, Variant, compare_rates

NOW = datetime(2026, 12, 21, tzinfo=UTC)
IMAGE = dict(model="example", version="v1", modality="image", mode="edit",
             resolution="2K", size="square", reference="image", tier="standard", unit="image")


def rate(source="catalog", **changes):
    values = dict(
        source=source, snapshot_id=source + "-1", variant=Variant(**IMAGE), retrieved_at=NOW,
        valid_from=NOW, expires_at=NOW + timedelta(hours=2), mapping="exact", confidence="verified",
        source_url="https://pricing.example.org/prices", digest="b" * 64, parser_version="v1",
        currency="RUB" if source == "catalog" else "USD", price=Decimal("2.50"), per=1,
        fee_profile="standard", fee_fraction=Decimal(0), discount_fraction=Decimal(0),
    )
    return RateSnapshot(**(values | changes))


@pytest.mark.parametrize(("field", "value"), [
    ("model", "different"), ("version", "v2"), ("resolution", "4K"), ("mode", "default"),
    ("tier", "flex"), ("reference", "none"), ("size", "wide"), ("unit", "generation"),
])
def test_mismatched_offer_not_comparable(field, value):
    other = rate("kie", variant=Variant(**(IMAGE | {field: value})))
    assert compare_rates(rate(), other, NOW) == "incompatible"


@pytest.mark.parametrize(("changes", "reason"), [
    ({"price": None}, "missing_price"), ({"fee_fraction": None}, "unknown_adjustment"),
    ({"discount_fraction": None}, "unknown_adjustment"), ({"mapping": "partial"}, "partial"),
    ({"mapping": "unsupported"}, "unsupported"), ({"confidence": "unverified"}, "unverified"),
    ({"valid_from": NOW + timedelta(hours=1)}, "not_yet_valid"),
])
def test_missing_evidence_cannot_be_a_saving(changes, reason):
    assert compare_rates(rate(), rate("openrouter", **changes), NOW) == reason


def test_interval_is_half_open_and_zero_is_exact():
    other = rate("kie", price=Decimal(0))
    assert compare_rates(rate(), other, NOW) == "exact"
    assert compare_rates(rate(), other, NOW - timedelta(seconds=1)) == "not_yet_valid"
    assert compare_rates(rate(), other, other.expires_at) == "stale"
    with pytest.raises(ValueError):
        compare_rates(rate(), other, NOW.replace(tzinfo=None))
    with pytest.raises(ValueError):
        compare_rates(other, rate(), NOW)


@pytest.mark.parametrize("changes", [
    {"price": 0.1}, {"price": Decimal("NaN")}, {"price": Decimal("-1")},
    {"per": 0}, {"per": True}, {"discount_fraction": Decimal("1.1")},
    {"source_url": "https://x:y@pricing.example.org/"}, {"source_url": "https://pricing.example.org/?secret=x"},
    {"expires_at": NOW}, {"retrieved_at": NOW.replace(tzinfo=None)}, {"digest": "broken"},
    {"provider_cost_usdt": Decimal(2)}, {"partner_id": "untrusted"},
])
def test_reject_bad_evidence(changes):
    with pytest.raises(ValidationError):
        rate(**changes)


def test_frozen_and_public_projection():
    snapshot = rate("kie")
    with pytest.raises(ValidationError):
        snapshot.variant.mode = "different"
    with pytest.raises(ValidationError):
        snapshot.price = Decimal(1)
    view = snapshot.public_fields()
    assert set(view) == {
        "source", "snapshot_id", "variant", "retrieved_at", "valid_from", "expires_at",
        "currency", "price", "per", "fee_profile", "fee_fraction", "discount_fraction", "mapping", "confidence",
    }
    assert view["price"] == "2.50"
    assert view["variant"]["resolution"] == "2K"
