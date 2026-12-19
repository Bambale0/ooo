from sqlalchemy import select

from app.accounts.models import Partner
from app.referrals import service
from app.referrals.models import ReferralAttribution


async def partner(db, name, *, is_admin=False):
    row = Partner(company_name=name, project_name="test", is_admin=is_admin)
    db.add(row)
    await db.flush()
    return row


async def test_web_canonical_claim_survives_repeat_and_later_telegram_link(db_session):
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


async def test_admin_self_referral_and_direct_first_touch_do_not_earn(db_session):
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
