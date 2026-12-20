from __future__ import annotations

import secrets
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.accounts.models import Partner
from app.infrastructure.config import get_settings
from app.referrals.models import ReferralAttribution, ReferralCommission, ReferralProfile

API_TOPUP_RATE = Decimal("0.07")
DEVELOPMENT_ORDER_RATE = Decimal("0.20")
RUB_CENT = Decimal("0.01")


def rate_percent(rate: Decimal) -> str:
    return f"{(rate * 100).normalize():f}%"


def commission_amount(base_amount_rub: Decimal, rate: Decimal) -> Decimal:
    base = Decimal(base_amount_rub)
    if base <= 0:
        raise ValueError("commission base must be positive")
    return (base * Decimal(rate)).quantize(RUB_CENT, rounding=ROUND_HALF_UP)


async def get_or_create_profile(db: AsyncSession, partner_id: str) -> ReferralProfile:
    owner = await db.get(Partner, partner_id, with_for_update=True)
    if owner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="partner_not_found")
    profile = await db.scalar(select(ReferralProfile).where(ReferralProfile.partner_id == partner_id))
    if profile is not None:
        return profile
    profile = ReferralProfile(partner_id=partner_id, code=secrets.token_hex(8))
    db.add(profile)
    await db.flush()
    return profile


async def bind_referral(db: AsyncSession, *, referred_telegram_id: str, code: str | None) -> bool:
    """Persist the first bot visit; only its valid referral code may attribute."""
    existing = await db.scalar(
        select(ReferralAttribution).where(ReferralAttribution.referred_telegram_id == referred_telegram_id)
    )
    if existing is not None:
        return False
    partner = await db.scalar(select(Partner).where(Partner.telegram_id == referred_telegram_id).with_for_update())
    if partner is not None and await _canonical_attribution(db, partner.id) is not None:
        return False
    profile = None
    owner = None
    admin = referred_telegram_id == get_settings().admin_telegram_id or (partner is not None and partner.is_admin)
    if not admin and code and code.isascii() and code.isalnum() and 8 <= len(code) <= 24:
        profile = await db.scalar(select(ReferralProfile).where(ReferralProfile.code == code))
        if profile is not None:
            owner = await db.get(Partner, profile.partner_id)
            if owner is None or owner.status != "active" or owner.telegram_id == referred_telegram_id:
                profile = None
                owner = None
    db.add(
        ReferralAttribution(
            referrer_partner_id=owner.id if owner else None,
            referred_partner_id=partner.id if partner is not None else None,
            referred_telegram_id=referred_telegram_id,
            referral_code=profile.code if profile else None,
        )
    )
    await db.flush()
    return owner is not None


async def _canonical_attribution(db: AsyncSession, partner_id: str) -> ReferralAttribution | None:
    return await db.scalar(
        select(ReferralAttribution).where(ReferralAttribution.referred_partner_id == partner_id)
    )


async def claim_web_attribution(db: AsyncSession, partner: Partner, *, code: str | None) -> bool:
    """Freeze first touch once for a newly activated web account, after consent.

    A caller must own the activation transaction and obtain the code through
    the server-side invite context, not a browser-supplied partner identifier.
    """
    buyer = await db.get(Partner, partner.id, with_for_update=True, populate_existing=True)
    if buyer is None or buyer.status != "active" or buyer.telegram_id is not None:
        return False
    if await _canonical_attribution(db, buyer.id) is not None:
        return False
    # A new account has not referred anyone. This also prevents creating a
    # cycle if an existing account ever reaches this activation-only path.
    referred_anyone = await db.scalar(
        select(ReferralAttribution.id).where(
            ReferralAttribution.referrer_partner_id == buyer.id,
        ).limit(1)
    )
    if referred_anyone is not None:
        return False
    referrer_id = None
    if not buyer.is_admin and code and code.isascii() and code.isalnum() and 8 <= len(code) <= 24:
        referrer_id = await db.scalar(
            select(ReferralProfile.partner_id)
            .join(Partner, Partner.id == ReferralProfile.partner_id)
            .where(ReferralProfile.code == code, Partner.status == "active", Partner.id != buyer.id)
        )
    db.add(ReferralAttribution(
        referred_partner_id=buyer.id,
        referrer_partner_id=referrer_id,
        referral_code=code if referrer_id is not None else None,
    ))
    await db.flush()
    return referrer_id is not None


async def claim_partner_attribution(db: AsyncSession, partner: Partner) -> ReferralAttribution | None:
    canonical = await _canonical_attribution(db, partner.id)
    if canonical is not None:
        return canonical
    if partner.telegram_id is None:
        return None
    attribution = await db.scalar(
        select(ReferralAttribution).where(ReferralAttribution.referred_telegram_id == partner.telegram_id)
    )
    if attribution is not None and attribution.referred_partner_id is None:
        attribution.referred_partner_id = partner.id
        await db.flush()
    return attribution


async def accrue_commission(
    db: AsyncSession,
    *,
    referred_telegram_id: str | None,
    referred_partner_id: str | None = None,
    kind: str,
    source_id: str,
    event_key: str,
    base_amount_rub: Decimal,
    rate: Decimal,
    reverse: bool = False,
    amount_rub: Decimal | None = None,
) -> ReferralCommission | None:
    existing = await db.scalar(select(ReferralCommission).where(ReferralCommission.event_key == event_key))
    if existing is not None:
        return existing
    if referred_telegram_id is None and referred_partner_id is None:
        return None
    attribution = None
    if referred_partner_id is not None:
        attribution = await db.scalar(
            select(ReferralAttribution).where(ReferralAttribution.referred_partner_id == referred_partner_id)
        )
    if attribution is None and referred_telegram_id is not None:
        attribution = await db.scalar(
            select(ReferralAttribution).where(ReferralAttribution.referred_telegram_id == referred_telegram_id)
        )
        if attribution is not None and referred_partner_id is not None:
            if attribution.referred_partner_id not in (None, referred_partner_id):
                return None
            if attribution.referred_partner_id is None:
                attribution.referred_partner_id = referred_partner_id
    if attribution is None or attribution.referrer_partner_id is None:
        return None
    amount = Decimal(amount_rub) if amount_rub is not None else commission_amount(base_amount_rub, rate)
    amount = amount.quantize(RUB_CENT, rounding=ROUND_HALF_UP)
    if amount == 0 and amount_rub is None:
        return None
    if amount <= 0:
        raise ValueError("commission amount must be positive")
    if reverse:
        amount = -amount
    commission = ReferralCommission(
        referrer_partner_id=attribution.referrer_partner_id,
        referred_telegram_id=referred_telegram_id,
        referred_partner_id=attribution.referred_partner_id,
        kind=kind,
        event_key=event_key,
        source_id=source_id,
        base_amount_rub=Decimal(base_amount_rub),
        rate=Decimal(rate),
        amount_rub=amount,
    )
    db.add(commission)
    await db.flush()
    return commission


async def reverse_topup_commission(
    db: AsyncSession, *, payment_id: str, refund_id: str, amount_rub: Decimal, cumulative_rub: Decimal,
) -> ReferralCommission | None:
    """Compensate the original ledger entry, never the current referral edge."""
    event_key = f"api-topup-refund:{refund_id}"
    existing = await db.scalar(select(ReferralCommission).where(ReferralCommission.event_key == event_key))
    if existing is not None:
        return existing
    original = await db.scalar(select(ReferralCommission).where(
        ReferralCommission.event_key == f"api-topup:{payment_id}",
        ReferralCommission.kind == "api_topup",
    ))
    if original is None:
        return None
    prior_refunds = cumulative_rub - amount_rub
    previous = min(original.amount_rub, commission_amount(prior_refunds, original.rate)) if prior_refunds else 0
    current = min(original.amount_rub, commission_amount(cumulative_rub, original.rate))
    if current <= previous:
        return None
    reversal = ReferralCommission(
        referrer_partner_id=original.referrer_partner_id,
        referred_partner_id=original.referred_partner_id,
        referred_telegram_id=original.referred_telegram_id,
        kind="api_topup_refund",
        event_key=event_key,
        source_id=refund_id,
        base_amount_rub=amount_rub,
        rate=original.rate,
        amount_rub=previous - current,
    )
    db.add(reversal)
    await db.flush()
    return reversal


async def referral_stats(db: AsyncSession, partner_id: str) -> dict[str, Decimal | int]:
    invited = await db.scalar(
        select(func.count())
        .select_from(ReferralAttribution)
        .where(ReferralAttribution.referrer_partner_id == partner_id)
    )
    earned = await db.scalar(
        select(func.coalesce(func.sum(ReferralCommission.amount_rub), 0)).where(
            ReferralCommission.referrer_partner_id == partner_id
        )
    )
    return {"invited": int(invited or 0), "balance_rub": Decimal(earned or 0)}
