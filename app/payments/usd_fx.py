"""Official USD/RUB checkout quote; never use the internal RUB/USDT valuation."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from xml.etree.ElementTree import ParseError
from zoneinfo import ZoneInfo

import httpx
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from fastapi import HTTPException

from app.infrastructure.config import get_settings

logger = logging.getLogger(__name__)
CBR_DAILY_URL = "https://www.cbr.ru/scripts/XML_daily.asp"


@dataclass(frozen=True)
class UsdQuote:
    rate: Decimal
    effective_date: date
    fetched_at: datetime

    def amount(self, rub: Decimal) -> Decimal:
        usd = (rub / self.rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if usd <= 0:
            raise HTTPException(422, "invalid_invoice_amount")
        return usd

    def snapshot(self) -> dict[str, str]:
        return {
            "lava_checkout_rub_per_usd": str(self.rate),
            "lava_checkout_fx_source": "cbr",
            "lava_checkout_fx_effective_date": self.effective_date.isoformat(),
            "lava_checkout_fx_fetched_at": self.fetched_at.isoformat(),
        }


async def fetch_usd_quote() -> UsdQuote:
    """Get today's effective official rate, including weekends/holidays, or fail closed."""
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    timeout = get_settings().cbr_fx_timeout_seconds
    try:
        async with asyncio.timeout(timeout), httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(CBR_DAILY_URL, params={"date_req": today.strftime("%d/%m/%Y")})
            response.raise_for_status()
        body = response.content
        if len(body) > 256_000 or b"<!DOCTYPE" in body.upper():
            raise ValueError("invalid CBR document")
        root = fromstring(body, forbid_dtd=True, forbid_entities=True, forbid_external=True)
        effective = datetime.strptime(root.attrib["Date"], "%d.%m.%Y").date()
        if root.tag != "ValCurs" or not 0 <= (today - effective).days <= 14:
            raise ValueError("invalid effective date")
        usd = [item for item in root.findall("Valute") if item.findtext("CharCode") == "USD"]
        if len(usd) != 1:
            raise ValueError("missing or duplicate USD rate")
        nominal = int(usd[0].findtext("Nominal") or "")
        value = Decimal((usd[0].findtext("Value") or "").replace(",", "."))
        if nominal <= 0 or not value.is_finite() or not 0 < value < Decimal("1e12"):
            raise ValueError("invalid USD rate")
        rate = value / nominal
    except (
        TimeoutError, httpx.HTTPError, ParseError, DefusedXmlException, KeyError, ValueError, InvalidOperation,
    ) as exc:
        logger.warning("cbr_usd_fx_unavailable", extra={"error_type": type(exc).__name__})
        raise HTTPException(503, "payment_fx_unavailable") from exc
    return UsdQuote(rate, effective, datetime.now(UTC))
