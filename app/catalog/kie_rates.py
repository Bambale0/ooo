"""Read one explicitly mapped Kie price from the public pricing page, never a 'from' price."""

import json
import re
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from hashlib import sha256
from html.parser import HTMLParser

from pydantic import Field

from app.catalog.comparison import FrozenInput, RateSnapshot, Variant

_VERSION = "kie-pricing-seed-v1"


class KieMapping(FrozenInput):
    description: str = Field(min_length=1, max_length=360)
    variant: Variant
    reference_billed: bool = False


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.collecting = False
        self.payloads: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("id") == "__NEXT_DATA__":
            self.collecting = True
            self.payloads.append("")

    def handle_data(self, data):
        if self.collecting:
            self.payloads[-1] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self.collecting = False


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("ambiguous pricing data")
        result[key] = value
    return result


def _read_card(raw: bytes, mapping: KieMapping) -> tuple[dict, datetime]:
    page = _Page()
    page.feed(raw.decode("utf-8"))
    page.close()
    if page.collecting or len(page.payloads) != 1:
        raise ValueError("pricing payload missing or ambiguous")
    try:
        seed = json.loads(page.payloads[0], object_pairs_hook=_unique)["props"]["pageProps"]["pricingSeed"]
        when = datetime.fromisoformat(seed["fetchedAt"])
        rows = seed["rows"]
        if not isinstance(rows, list) or not all(isinstance(item, dict) for item in rows):
            raise ValueError("invalid rows")
        matches = [item for item in rows if item.get("modelDescription") == mapping.description]
    except (TypeError, KeyError) as exc:
        raise ValueError("invalid pricing metadata") from exc
    if len(matches) != 1:
        raise ValueError("no unique exact price")
    return matches[0], when


def _amount(raw: object) -> Decimal:
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,12}(?:[.][0-9]{1,24})?", raw):
        raise ValueError("invalid credit amount")
    return Decimal(raw)


def _check_unit(card: dict, mapping: KieMapping) -> None:
    variant = mapping.variant
    if card.get("interfaceType") != variant.modality or card.get("discountPrice") is not False:
        raise ValueError("unverified modality or promotion")
    if variant.modality == "image" and variant.unit == "image" and not mapping.reference_billed:
        if card.get("creditUnit") == "per image":
            return
    if variant.modality == "video" and card.get("creditUnit") == "per second":
        if mapping.reference_billed and variant.reference == "video" and variant.unit in {"second", "reference_second"}:
            return
        if not mapping.reference_billed and variant.reference == "none" and variant.unit == "second":
            return
    raise ValueError("unverified billing unit or reference policy")


def read_price(raw: bytes, mapping: KieMapping, *, status: int, source_url: str, retrieved_at: datetime,
               ttl: timedelta, usd_per_credit: Decimal | None, bonus: Decimal = Decimal(0),
               profile: str = "standard") -> RateSnapshot:
    """Parse bounded, trusted HTML. The caller retains the last valid snapshot on any failure."""
    if status != 200:
        raise ValueError("pricing page unavailable")
    if any(not isinstance(x, Decimal) or not x.is_finite() for x in (usd_per_credit, bonus)):
        raise ValueError("unverified credit terms")
    if usd_per_credit <= 0 or bonus < 0 or (bonus and profile == "standard"):
        raise ValueError("invalid credit profile")
    card, when = _read_card(raw, mapping)
    if when.utcoffset() is None or retrieved_at.utcoffset() is None or not when <= retrieved_at < when + ttl:
        raise ValueError("stale or future-dated price")
    _check_unit(card, mapping)
    credits, published = _amount(card.get("creditPrice")), _amount(card.get("usdPrice"))
    with localcontext(Context(prec=90, rounding=ROUND_HALF_UP)):
        if credits * usd_per_credit != published:
            raise ValueError("credit and published USD prices disagree")
        effective = (published / (1 + bonus)).quantize(Decimal("1e-24")) if bonus else published
    digest = sha256(raw).hexdigest()
    identity = json.dumps([_VERSION, source_url, digest, retrieved_at.isoformat(), (when + ttl).isoformat(),
                           mapping.model_dump(mode="json"), str(usd_per_credit), profile, str(bonus)],
                          sort_keys=True, separators=(",", ":"))
    return RateSnapshot(
        source="kie", snapshot_id=sha256(identity.encode()).hexdigest(), variant=mapping.variant,
        currency="USD", price=effective, per=1, fee_profile=profile,
        fee_fraction=Decimal(0), discount_fraction=Decimal(0), source_url=source_url,
        retrieved_at=retrieved_at, valid_from=when, expires_at=when + ttl,
        parser_version=_VERSION, digest=digest, confidence="verified", mapping="exact",
    )
