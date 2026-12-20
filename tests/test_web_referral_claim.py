import os
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.accounts.models import Partner
from app.infrastructure.database import Base
from app.referrals import service
from app.referrals.models import ReferralAttribution


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
async def db_backend(request, db_session):
    if request.param == "sqlite":
        yield db_session
        return
    url = os.getenv("TEST_POSTGRES_DATABASE_URL")
    if not url:
        pytest.skip("CI PostgreSQL is not configured")
    schema = "web_referral_" + uuid4().hex
    control = create_async_engine(url)
    async with control.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()
        async with control.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await control.dispose()


async def partner(db, name, *, is_admin=False):
    row = Partner(company_name=name, project_name="test", is_admin=is_admin)
    db.add(row)
    await db.flush()
    return row


async def test_web_canonical_claim_survives_repeat_and_later_telegram_link(db_backend):
    db_session = db_backend
    first = await partner(db_session, "first")
    other = await partner(db_session, "other")
    visitor = await partner(db_session, "visitor")
    a = await service.get_or_create_profile(db_session, first.id)
    b = await service.get_or_create_profile(db_session, other.id)

    assert await service.claim_web_attribution(db_session, visitor, code=a.code)
    assert not await service.claim_web_attribution(db_session, visitor, code=b.code)
    visitor.telegram_id = "81234"
    await db_session.flush()
    assert not await service.bind_referral(db_session, referred_telegram_id=visitor.telegram_id, code=b.code)
    rows = (await db_session.scalars(select(ReferralAttribution))).all()
    assert len(rows) == 1
    assert rows[0].referred_partner_id == visitor.id
    assert rows[0].referrer_partner_id == first.id


async def test_admin_self_referral_and_direct_first_touch_do_not_earn(db_backend):
    db_session = db_backend
    owner = await partner(db_session, "owner")
    visitor = await partner(db_session, "visitor")
    admin = await partner(db_session, "admin", is_admin=True)
    profile = await service.get_or_create_profile(db_session, owner.id)
    assert not await service.claim_web_attribution(db_session, admin, code=profile.code)
    assert not await service.claim_web_attribution(db_session, owner, code=profile.code)
    assert not await service.claim_web_attribution(db_session, visitor, code=None)
    assert not await service.claim_web_attribution(db_session, visitor, code=profile.code)
    rows = (await db_session.scalars(select(ReferralAttribution))).all()
    assert all(row.referrer_partner_id is None for row in rows)


async def test_web_only_credit_and_reversal_use_original_commission(db_backend):
    db_session = db_backend
    from decimal import Decimal

    from app.payments.models import PaymentInvoice
    from app.payments.service import credit_paid_invoice, record_confirmed_refund
    from app.referrals.models import ReferralCommission

    owner = await partner(db_session, "owner")
    visitor = await partner(db_session, "visitor")
    profile = await service.get_or_create_profile(db_session, owner.id)
    assert await service.claim_web_attribution(db_session, visitor, code=profile.code)

    payment = PaymentInvoice(
        partner_id=visitor.id, status="paid_waiting_credit",
        requested_rub=Decimal("1000.00"), idempotency_key="web-invite-pay",
    )
    db_session.add(payment)
    await db_session.flush()
    await credit_paid_invoice(db_session, payment_id=payment.id)
    await credit_paid_invoice(db_session, payment_id=payment.id)
    credit = await db_session.scalar(select(ReferralCommission).where(ReferralCommission.kind == "api_topup"))
    assert credit is not None
    assert (credit.referred_partner_id, credit.referred_telegram_id) == (visitor.id, None)
    assert credit.amount_rub == Decimal("70.00")

    visitor.telegram_id = "81234"
    await db_session.flush()
    for key, amount in (("web-refund-one", "333.33"), ("web-refund-two", "666.67"), ("web-refund-two", "666.67")):
        await record_confirmed_refund(
            db_session, payment_id=payment.id, amount_rub=Decimal(amount), idempotency_key=key, reason="fixture",
        )
    rows = (await db_session.scalars(select(ReferralCommission))).all()
    assert len(rows) == 3
    assert sum(row.amount_rub for row in rows) == Decimal("0.00")
    assert all(row.referrer_partner_id == owner.id and row.referred_telegram_id is None for row in rows)


async def test_refund_without_original_commission_never_creates_a_referrer_debit(db_backend):
    db_session = db_backend
    from decimal import Decimal

    from app.payments.models import PaymentInvoice
    from app.payments.service import credit_paid_invoice, record_confirmed_refund
    from app.referrals.models import ReferralCommission

    owner = await partner(db_session, "owner")
    visitor = await partner(db_session, "visitor")
    payment = PaymentInvoice(
        partner_id=visitor.id, status="paid_waiting_credit",
        requested_rub=Decimal("100.00"), idempotency_key="historical-payment",
    )
    db_session.add(payment)
    await db_session.flush()
    await credit_paid_invoice(db_session, payment_id=payment.id)
    profile = await service.get_or_create_profile(db_session, owner.id)
    assert await service.claim_web_attribution(db_session, visitor, code=profile.code)
    await record_confirmed_refund(
        db_session, payment_id=payment.id, amount_rub=Decimal("100.00"),
        idempotency_key="historical-refund", reason="fixture",
    )
    assert await db_session.scalar(select(ReferralCommission)) is None
