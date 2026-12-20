from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.happywan_pricing import MODEL, happywan_rate, happywan_smoke_allowed
from app.catalog.margin_policy import STANDARD_NEW_COHORT_MARGIN, minimum_partner_price
from app.catalog.models import Model, PartnerPrice, PartnerPriceSnapshot
from app.catalog.video_edit_pricing import published_new_partner_rate
from app.infrastructure.config import get_settings


@dataclass(frozen=True)
class EffectivePartnerPrice:
    id: str
    model_id: str
    mode: str
    resolution: str
    price_rub: Decimal
    provider_cost_usdt: Decimal
    billing_unit: str
    minimum_gross_margin: Decimal = Decimal(0)


def cohort_price(template, margin: Decimal, fx: Decimal | None, *, procurement=None) -> Decimal:
    """Freeze a standard cohort tariff only when a price snapshot is written."""
    if not margin:
        return template.price_rub
    published = published_new_partner_rate(template)
    if margin != STANDARD_NEW_COHORT_MARGIN or template.new_partner_price_rub is None:
        return published
    return minimum_partner_price(
        published, template.provider_cost_usdt if procurement is None else procurement, fx, margin,
    )


async def cohort_snapshot_fx(db, margins) -> Decimal | None:
    if STANDARD_NEW_COHORT_MARGIN not in margins:
        return None
    from app.billing.fx import current_fx

    return (await current_fx(db))["rate"]


async def snapshot_partner_prices(db: AsyncSession, partner_id: str) -> int:
    from app.accounts.models import Partner

    partner = await db.get(Partner, partner_id)
    if partner is None:
        return 0
    existing = set(
        (
            await db.execute(
                select(PartnerPriceSnapshot.partner_price_id).where(
                    PartnerPriceSnapshot.partner_id == partner_id
                )
            )
        ).scalars()
    )
    templates = list((await db.execute(select(PartnerPrice))).scalars())
    fx = await cohort_snapshot_fx(db, {partner.minimum_gross_margin}) if any(
        template.id not in existing and template.new_partner_price_rub is not None for template in templates
    ) else None
    created = 0
    for template in templates:
        if template.id in existing:
            continue
        db.add(
            PartnerPriceSnapshot(
                partner_id=partner_id,
                partner_price_id=template.id,
                price_rub=cohort_price(template, partner.minimum_gross_margin, fx),
            )
        )
        created += 1
    if created:
        await db.flush()
    return created


async def effective_partner_prices(
    db: AsyncSession,
    *,
    partner_id: str,
    model_id: str,
    fx: Decimal | None = None,
) -> list[EffectivePartnerPrice]:
    from app.accounts.models import Partner

    partner = await db.get(Partner, partner_id)
    if partner is None:
        return []
    margin = partner.minimum_gross_margin
    model = await db.get(Model, model_id)
    if model is not None and model.slug == MODEL:
        from app.billing.fx import current_fx

        settings = get_settings()
        configured_partner = settings.happywan_only_tm_partner_id
        if not configured_partner and not (
            model.status == "draft" and happywan_smoke_allowed(partner, settings)
        ):
            return []
        fx = fx if fx is not None else (await current_fx(db))["rate"]
        prices = (await db.scalars(select(PartnerPrice).where(PartnerPrice.model_id == model_id))).all()
        return [
            EffectivePartnerPrice(
                id=p.id, model_id=p.model_id, mode=p.mode, resolution=p.resolution,
                price_rub=happywan_rate(p.provider_cost_usdt, fx),
                provider_cost_usdt=p.provider_cost_usdt, billing_unit=p.billing_unit,
            )
            for p in prices
        ]
    await _snapshot_new_variants_for_partner(db, partner_id=partner_id, model_id=model_id)
    rows = (
        await db.execute(
            select(PartnerPrice, PartnerPriceSnapshot)
            .join(
                PartnerPriceSnapshot,
                PartnerPriceSnapshot.partner_price_id == PartnerPrice.id,
            )
            .where(
                PartnerPriceSnapshot.partner_id == partner_id,
                PartnerPrice.model_id == model_id,
            )
        )
    ).all()
    return [
        EffectivePartnerPrice(
            id=template.id,
            model_id=template.model_id,
            mode=template.mode,
            resolution=template.resolution,
            price_rub=snapshot.price_rub,
            provider_cost_usdt=template.provider_cost_usdt,
            billing_unit=template.billing_unit,
            minimum_gross_margin=margin,
        )
        for template, snapshot in rows
    ]


async def effective_partner_price(
    db: AsyncSession,
    *,
    partner_id: str,
    model_id: str,
    mode: str,
    resolution: str,
    fx: Decimal | None = None,
) -> EffectivePartnerPrice | None:
    rows = await effective_partner_prices(db, partner_id=partner_id, model_id=model_id, fx=fx)
    return next(
        (row for row in rows if row.mode == mode and row.resolution == resolution),
        None,
    )


async def snapshot_price_for_existing_partners(
    db: AsyncSession,
    template: PartnerPrice,
) -> int:
    from app.accounts.models import Partner

    partners = list(
        (
            await db.execute(
                select(Partner).where(Partner.status != "deleted")
            )
        ).scalars()
    )
    existing = set(
        (
            await db.execute(
                select(PartnerPriceSnapshot.partner_id).where(
                    PartnerPriceSnapshot.partner_price_id == template.id
                )
            )
        ).scalars()
    )
    fx = await cohort_snapshot_fx(db, {p.minimum_gross_margin for p in partners if p.id not in existing})
    created = 0
    for partner in partners:
        partner_id = partner.id
        if partner_id in existing:
            continue
        db.add(
            PartnerPriceSnapshot(
                partner_id=partner_id,
                partner_price_id=template.id,
                price_rub=cohort_price(template, partner.minimum_gross_margin, fx),
            )
        )
        created += 1
    if created:
        await db.flush()
    return created


async def publish_global_partner_price(
    db: AsyncSession,
    template: PartnerPrice,
    price_rub: Decimal,
    *,
    fx: Decimal | None = None,
    procurement: Decimal | None = None,
) -> int:
    """Publish the global price only to non-custom partner rates.

    Partner-specific rates are immutable with respect to later global price
    publications. Accepted and in-flight generation prices never change.
    """
    from app.accounts.models import Partner

    snapshots = list(
        (
            await db.execute(
                select(PartnerPriceSnapshot, Partner.minimum_gross_margin)
                .join(Partner, Partner.id == PartnerPriceSnapshot.partner_id)
                .where(
                    PartnerPriceSnapshot.partner_price_id == template.id,
                    PartnerPriceSnapshot.is_custom.is_(False),
                )
                .with_for_update()
            )
        ).all()
    )
    template.price_rub = Decimal(price_rub)
    for snapshot, margin in snapshots:
        snapshot.price_rub = cohort_price(template, margin, fx, procurement=procurement)
    await db.flush()
    return len(snapshots)


async def _snapshot_new_variants_for_partner(
    db: AsyncSession,
    *,
    partner_id: str,
    model_id: str,
) -> int:
    from app.accounts.models import Partner

    partner = await db.get(Partner, partner_id)
    if partner is None:
        return 0
    existing = set(
        (
            await db.execute(
                select(PartnerPriceSnapshot.partner_price_id).where(
                    PartnerPriceSnapshot.partner_id == partner_id
                )
            )
        ).scalars()
    )
    templates = list(
        (
            await db.execute(
                select(PartnerPrice).where(PartnerPrice.model_id == model_id)
            )
        ).scalars()
    )
    fx = await cohort_snapshot_fx(db, {partner.minimum_gross_margin}) if any(
        t.id not in existing and t.created_at >= partner.created_at and t.new_partner_price_rub is not None
        for t in templates
    ) else None
    created = 0
    for template in templates:
        if template.id in existing:
            continue
        # Safe lazy enrollment is only for a pricing variant introduced after
        # this partner existed. Missing snapshots for older variants are a
        # rollout/data-integrity error and must stay fail-closed.
        if template.created_at < partner.created_at:
            continue
        db.add(
            PartnerPriceSnapshot(
                partner_id=partner_id,
                partner_price_id=template.id,
                price_rub=cohort_price(template, partner.minimum_gross_margin, fx),
            )
        )
        created += 1
    if created:
        await db.flush()
    return created
