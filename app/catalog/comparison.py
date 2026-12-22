"""Immutable comparison inputs from reviewed public sources. No pricing or billing writes."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Label = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[a-zA-Z0-9._:/+-]+$")]
Rate = Annotated[Decimal, Field(ge=0, max_digits=36, decimal_places=24, allow_inf_nan=False)]
Unit = Literal[
    "generation", "image", "second", "reference_second", "input_token", "output_token",
    "cache_read_token", "cache_write_token", "image_token", "video_token", "audio_token", "request",
]
Comparison = Literal[
    "exact", "partial", "unsupported", "incompatible", "unverified", "stale",
    "not_yet_valid", "missing_price", "unknown_adjustment",
]


class FrozenInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class Variant(FrozenInput):
    """Equality requires explicit canonical values, including non-applicable dimensions."""

    model: Label
    version: Label
    modality: Literal["text", "image", "video", "audio"]
    mode: Label
    resolution: Label
    size: Label
    reference: Label
    tier: Label
    unit: Unit


class RateSnapshot(FrozenInput):
    """One public rate per unit or token block. Unknown adjustments must remain None."""

    source: Literal["catalog", "kie", "openrouter"]
    snapshot_id: Label
    variant: Variant
    retrieved_at: AwareDatetime
    valid_from: AwareDatetime
    expires_at: AwareDatetime
    source_url: str = Field(max_length=2048)
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    parser_version: Label
    confidence: Literal["verified", "unverified"]
    mapping: Literal["exact", "partial", "unsupported"]
    currency: Literal["USD", "RUB"]
    price: Rate | None
    per: int = Field(gt=0, le=10**12)
    fee_profile: Label
    fee_fraction: Rate | None
    discount_fraction: Annotated[Rate, Field(le=1)] | None

    @model_validator(mode="after")
    def check_provenance(self) -> Self:
        parts = urlsplit(self.source_url)
        if (
            parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or parts.port not in (443, None)
            or any(c.isspace() or c == "\\" for c in self.source_url)
        ):
            raise ValueError("invalid provenance URL")
        if self.expires_at <= max(self.retrieved_at, self.valid_from):
            raise ValueError("empty validity interval")
        if self.source == "catalog" and self.currency != "RUB":
            raise ValueError("published catalog rates must be RUB")
        return self

    def public_fields(self) -> dict:
        return self.model_dump(mode="json", include={
            "source", "snapshot_id", "variant", "retrieved_at", "valid_from", "expires_at",
            "currency", "price", "per", "fee_profile", "fee_fraction", "discount_fraction", "mapping", "confidence",
        })


def compare_rates(catalog: RateSnapshot, other: RateSnapshot, as_of: datetime) -> Comparison:
    if catalog.source != "catalog" or other.source == "catalog":
        raise ValueError("expected catalog and competitor")
    if as_of.utcoffset() is None:
        raise ValueError("timezone required")
    if catalog.variant != other.variant:
        return "incompatible"
    for rate in (catalog, other):
        if as_of < max(rate.valid_from, rate.retrieved_at):
            return "not_yet_valid"
        if as_of >= rate.expires_at:
            return "stale"
        if rate.mapping != "exact":
            return rate.mapping
        if rate.confidence != "verified":
            return "unverified"
        if rate.price is None:
            return "missing_price"
        if rate.fee_fraction is None or rate.discount_fraction is None:
            return "unknown_adjustment"
    return "exact"
