from decimal import Decimal

from app.accounts.models import ApiKey, PartnerApplication
from app.accounts.router import _activate_application
from app.catalog.models import Model, PartnerPrice, PartnerPriceSnapshot
from app.catalog.pricing import effective_partner_prices, publish_global_partner_price
from app.dashboard.portal_ui import catalog_tariffs
from app.inference.accounting import charges
from app.inference.service import quote
from app.infrastructure.config import get_settings
from app.infrastructure.security import hash_secret


async def test_new_cohort_prices_across_public_personal_cabinet_and_billing(client, db_session, monkeypatch):
    cfg = get_settings()
    monkeypatch.setattr(cfg, "new_partner_min_gross_margin", Decimal(".35"))
    monkeypatch.setattr(cfg, "rub_per_usdt", Decimal("100"))
    assert not cfg.new_partner_margin_42_enabled
    model = Model(slug="nano-banana-2.1", name="Nano Banana 2.1", modality="image", status="production")
    db_session.add(model)
    await db_session.flush()
    price = PartnerPrice(model_id=model.id, mode="default", resolution="1K", price_rub=Decimal("3.08"),
                         new_partner_price_rub=Decimal("3.08"), provider_cost_usdt=Decimal(".02"))
    manual = PartnerPrice(model_id=model.id, mode="default", resolution="2K", price_rub=Decimal("2.50"),
                          provider_cost_usdt=Decimal(".02"))  # no standard cohort publication
    other = PartnerPrice(model_id=model.id, mode="default", resolution="4K", price_rub=Decimal("4.00"),
                         provider_cost_usdt=Decimal(".025"))
    db_session.add_all([price, manual, other])
    await db_session.commit()

    async def activate(account):
        application = PartnerApplication(telegram_id=account, company_name="Test", project_name="Test")
        db_session.add(application)
        await db_session.flush()
        return await _activate_application(
            application.id, db_session, require_provider_credential=False,
            require_dedicated_argolink_credential=False, reason="test_cohort",
        )

    old = await activate("cohort42-old")
    assert old.minimum_gross_margin == Decimal(".35")
    monkeypatch.setattr(cfg, "new_partner_margin_42_enabled", True)
    new = await activate("cohort42-new")
    assert new.minimum_gross_margin == Decimal(".42")
    reactivated = await activate("cohort42-old")
    assert reactivated.id == old.id
    assert reactivated.minimum_gross_margin == Decimal(".35")
    for partner, key in ((old, "fixture-old-new-key"), (new, "fixture-new-key")):
        db_session.add(ApiKey(partner_id=partner.id, name="Test", key_hash=hash_secret(key), key_prefix="test"))
    await db_session.commit()
    assert (
        await client.get("/api/v1/catalog/pricing")
    ).json()[0]["price_rub"] == "3.45"
    for partner, key, expected in ((old, "fixture-old-new-key", "3.08"), (new, "fixture-new-key", "3.45")):
        headers = {"Authorization": f"Bearer {key}"}
        own = await client.get("/api/v1/catalog/pricing/me", headers=headers)
        assert own.status_code == 200
        assert {r["resolution"]: r["price_rub"] for r in own.json()} == {
            "1K": expected, "2K": "2.50", "4K": "4.00",
        }
        page = await client.get("/prices", headers=headers)
        assert page.status_code == 200 and expected in page.text
        assert "no-store" in page.headers["cache-control"]
        snapshot = await db_session.get(PartnerPriceSnapshot, (partner.id, price.id))
        catalog = await catalog_tariffs(
            db_session, [(model, price, snapshot)], minimum_margin=partner.minimum_gross_margin,
        )
        assert expected in str(catalog)
        prices = await effective_partner_prices(db_session, partner_id=partner.id, model_id=model.id)
        rates, units, _ = quote("images/generations", {"model": model.slug, "resolution": "1K"},
                                prices, fx=Decimal("100"))
        actual, _ = charges(rates, units, round_charge_up=True)
        assert actual == Decimal(expected)

    old_snapshot = await db_session.get(PartnerPriceSnapshot, (old.id, price.id))
    old_snapshot.is_custom = True
    old_snapshot.price_rub = Decimal("3.10")
    await db_session.flush()
    price.new_partner_price_rub = Decimal("4.62")
    await publish_global_partner_price(
        db_session, price, Decimal("4.00"), fx=Decimal("100"), procurement=Decimal(".03"),
    )
    assert old_snapshot.price_rub == Decimal("3.10")
    assert (await db_session.get(PartnerPriceSnapshot, (new.id, price.id))).price_rub == Decimal("5.18")

    # Rollback enrollment does not undo a linked account's frozen profile.
    monkeypatch.setattr(cfg, "new_partner_margin_42_enabled", False)
    assert (await activate("cohort42-new")).minimum_gross_margin == Decimal(".42")
    assert (await activate("cohort42-after-rollback")).minimum_gross_margin == Decimal(".35")
