from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.accounts.models import ApiKey, Partner
from app.catalog.margin_policy import minimum_partner_price
from app.catalog.models import Model, PartnerPrice, PartnerPriceSnapshot
from app.catalog.pricing import effective_partner_prices, snapshot_partner_prices
from app.catalog.video_edit_pricing import retail_rate, standard_partner_rate
from app.inference.accounting import MILLION, charges
from app.inference.service import quote
from app.infrastructure.config import get_settings
from app.infrastructure.security import hash_secret


def test_new_cohort_rate_is_rounded_up_without_repricing_legacy():
    price = SimpleNamespace(
        price_rub=Decimal("2.00"), provider_cost_usdt=Decimal(".02"),
        mode="default", billing_unit="generation", minimum_gross_margin=Decimal(".30"),
    )
    price.price_rub = minimum_partner_price(price.price_rub, price.provider_cost_usdt, Decimal("84.50"), Decimal(".30"))
    assert retail_rate("nano-banana-2.1", price, Decimal("84.50")) == Decimal("2.42")
    assert retail_rate("nano-banana-2.1", price, Decimal("120")) == Decimal("2.42")
    price.price_rub = Decimal("2.00")
    price.minimum_gross_margin = Decimal(0)
    assert retail_rate("nano-banana-2.1", price, Decimal("84.50")) == Decimal("2.00")


@pytest.mark.parametrize("fx", [Decimal("84.50"), Decimal("100"), Decimal("123.456789")])
def test_floor_applies_to_each_usage_dimension_and_not_to_free_rates(fx):
    for cost in (Decimal(".000001"), Decimal(".02"), Decimal("1.4"), Decimal("7")):
        price = SimpleNamespace(
            price_rub=Decimal(".01"), provider_cost_usdt=cost, mode="default",
            billing_unit="million_tokens", minimum_gross_margin=Decimal(".30"),
        )
        rate = minimum_partner_price(price.price_rub, cost, fx, Decimal(".30"))
        assert rate >= cost * fx / Decimal(".70")
        assert rate - Decimal(".01") < cost * fx / Decimal(".70") or rate == Decimal(".01")
    free = SimpleNamespace(price_rub=Decimal(0), provider_cost_usdt=Decimal(0),
                           mode="cache_write_tokens", billing_unit="million_tokens",
                           minimum_gross_margin=Decimal(".30"))
    assert retail_rate("grok-4.7", free, fx) == 0


def test_new_cohort_seedance_actual_procurement_override_and_legacy_edit(monkeypatch):
    monkeypatch.setattr(get_settings(), "seedance_25_edit_markup_rub_per_second", Decimal("5"))
    price = SimpleNamespace(price_rub=Decimal("18.83"), provider_cost_usdt=Decimal(".117"),
                           mode="edit", billing_unit="second", minimum_gross_margin=Decimal(".30"))
    assert retail_rate("seedance-2.5", price, Decimal("84.50")) == Decimal("18.83")
    assert retail_rate("seedance-2.5", price, Decimal("120")) == Decimal("18.83")
    price.minimum_gross_margin = Decimal(0)
    assert retail_rate("seedance-2.5", price, Decimal("84.50")) == Decimal(".117") * Decimal("84.50") + 5


def test_microcharge_rounding_and_actual_usage():
    rates = {"input_tokens": {"retail": "142.86", "cost": "1"}}
    units = {"input_tokens": 1}
    old, cost = charges(rates, units, divisor=MILLION)
    new, same_cost = charges(rates, units, divisor=MILLION, round_charge_up=True)
    assert old == Decimal("0.00")
    assert new == Decimal(".01")
    assert same_cost == cost == Decimal(".000001")
    assert charges(rates, {"input_tokens": 0}, divisor=MILLION, round_charge_up=True)[0] == 0


async def test_cohort_prices_and_api_preserve_legacy_snapshots(client, db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "new_partner_min_gross_margin", Decimal(".30"))
    monkeypatch.setattr(get_settings(), "rub_per_usdt", Decimal("100"))
    model = Model(slug="nano-banana-2.1", name="Nano Banana 2.1", modality="image", status="production")
    legacy = Partner(telegram_id="margin-old", company_name="Old", project_name="Old")
    new = Partner(telegram_id="margin-new", company_name="New", project_name="New",
                  minimum_gross_margin=Decimal(".30"))
    db_session.add_all([model, legacy, new])
    await db_session.flush()
    price = PartnerPrice(model_id=model.id, mode="default", resolution="1K",
                         price_rub=Decimal("2.00"), provider_cost_usdt=Decimal(".02"),
                         new_partner_price_rub=Decimal("2.86"))
    db_session.add(price)
    await db_session.flush()
    for partner, key in ((legacy, "legacy-test-key"), (new, "new-test-key")):
        await snapshot_partner_prices(db_session, partner.id)
        db_session.add(ApiKey(partner_id=partner.id, name="Test", key_hash=hash_secret(key), key_prefix="test"))
    await db_session.commit()
    legacy_rates = await effective_partner_prices(
        db_session, partner_id=legacy.id, model_id=model.id, fx=Decimal("100"),
    )
    new_rates = await effective_partner_prices(db_session, partner_id=new.id, model_id=model.id, fx=Decimal("100"))
    assert legacy_rates[0].price_rub == Decimal("2.00")
    assert new_rates[0].price_rub == Decimal("2.86")
    # New registrations have the public price; existing callers get their own authenticated price.
    public = await client.get("/api/v1/catalog/pricing")
    assert public.status_code == 200
    assert Decimal(public.json()[0]["price_rub"]) == Decimal("2.86")
    for key, amount in (("legacy-test-key", "2.00"), ("new-test-key", "2.86")):
        response = await client.get("/api/v1/catalog/pricing/me", headers={"Authorization": f"Bearer {key}"})
        assert response.status_code == 200, response.text
        assert Decimal(response.json()[0]["price_rub"]) == Decimal(amount)
    assert (await client.get("/api/v1/catalog/pricing/me")).status_code == 401
    assert (await db_session.get(PartnerPriceSnapshot, (legacy.id, price.id))).price_rub == Decimal("2.00")
    assert (await db_session.get(PartnerPriceSnapshot, (new.id, price.id))).price_rub == Decimal("2.86")
    new_rates = await effective_partner_prices(db_session, partner_id=new.id, model_id=model.id, fx=Decimal("120"))
    assert new_rates[0].price_rub == Decimal("2.86")
    monkeypatch.setattr(get_settings(), "rub_per_usdt", Decimal("120"))
    assert Decimal((await client.get("/api/v1/catalog/pricing")).json()[0]["price_rub"]) == Decimal("2.86")
    assert standard_partner_rate(model.slug, price, Decimal("140")) == Decimal("2.86")


def test_native_quote_uses_margin_floor_on_input_and_cached_output():
    rates = [
        SimpleNamespace(mode=mode, resolution="default", billing_unit="million_tokens",
                        price_rub=minimum_partner_price(Decimal("1"), cost, Decimal("100"), Decimal(".30")),
                        provider_cost_usdt=cost, minimum_gross_margin=Decimal(".30"))
        for mode, cost in (("input_tokens", Decimal("1")), ("cached_input_tokens", Decimal(".1")),
                           ("cache_write_tokens", Decimal("1.25")), ("output_tokens", Decimal("5")))
    ]
    accepted, _, _ = quote("responses", {"model": "gpt-6.2-sol", "input": "Hi"}, rates, fx=Decimal("100"))
    for rate in accepted.values():
        assert Decimal(rate["retail"]) >= Decimal(rate["cost"]) * 100 / Decimal(".70")

    later, _, _ = quote("responses", {"model": "gpt-6.2-sol", "input": "Hi"}, rates, fx=Decimal("120"))
    assert later == accepted


async def test_procurement_only_update_does_not_republish_cohort_tariff(client, db_session, admin_headers, monkeypatch):
    monkeypatch.setattr(get_settings(), "rub_per_usdt", Decimal("100"))
    model = Model(slug="nano-banana-2.1", name="Nano Banana 2.1", modality="image", status="production")
    new = Partner(telegram_id="fixed-new", company_name="New", project_name="New",
                  minimum_gross_margin=Decimal(".30"))
    db_session.add_all([model, new])
    await db_session.commit()
    payload = {"model_slug": model.slug, "mode": "default", "resolution": "1K",
               "price_rub": "2.50", "provider_cost_usdt": ".02", "billing_unit": "generation"}
    assert (await client.put("/api/v1/catalog/pricing", headers=admin_headers, json=payload)).status_code == 204
    rates = await effective_partner_prices(db_session, partner_id=new.id, model_id=model.id)
    assert rates[0].price_rub == Decimal("2.86")
    monkeypatch.setattr(get_settings(), "rub_per_usdt", Decimal("110"))
    payload["provider_cost_usdt"] = ".021"
    assert (await client.put("/api/v1/catalog/pricing", headers=admin_headers, json=payload)).status_code == 204
    rates = await effective_partner_prices(db_session, partner_id=new.id, model_id=model.id)
    assert rates[0].price_rub == Decimal("2.86")
    assert rates[0].provider_cost_usdt == Decimal(".021")
    public = await client.get("/api/v1/catalog/pricing")
    assert Decimal(public.json()[0]["price_rub"]) == Decimal("2.86")
