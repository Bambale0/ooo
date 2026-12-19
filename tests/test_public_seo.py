import json
import re
from decimal import Decimal
from xml.etree import ElementTree

import pytest

from app.catalog.models import Model, PartnerPrice
from app.infrastructure.config import get_settings


@pytest.mark.parametrize(
    "path,canonical",
    [
        ("/", "/"),
        ("/prices", "/models"),
        ("/price", "/models"),
        ("/models", "/models"),
        ("/guide?lang=en", "/docs?lang=en"),
        ("/docs?lang=ru", "/docs"),
    ],
)
async def test_public_metadata(client, path, canonical):
    response = await client.get(path)
    base = get_settings().public_api_base_url.rstrip("/")
    assert response.status_code == 200
    assert f'<link rel="canonical" href="{base}{canonical}">' in response.text
    assert 'property="og:title"' in response.text
    assert 'name="twitter:card"' in response.text
    assert 'name="robots" content="index,follow"' in response.text
    assert "X-Robots-Tag" not in response.headers
    for payload in re.findall(r'<script type="application/ld\+json">(.*?)</script>', response.text):
        assert json.loads(payload)["@context"] == "https://schema.org"


async def test_sitemap_and_detail_publish_only_priced_contracts(client, db_session):
    for slug, status, priced in [
        ("seedance-2.0", "production", True),
        ("seedance-2.5", "draft", True),
        ("gpt-image-2", "production", False),
        ("fake-model", "production", True),
    ]:
        model = Model(slug=slug, name=slug, modality="video", status=status)
        db_session.add(model)
        await db_session.flush()
        if priced:
            db_session.add(
                PartnerPrice(
                    model_id=model.id,
                    mode="default",
                    resolution="720p",
                    price_rub=Decimal("12.34"),
                    billing_unit="second",
                    provider_cost_usdt=Decimal("987.65"),
                )
            )
    await db_session.flush()
    sitemap = await client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    urls = [
        node.text
        for node in ElementTree.fromstring(sitemap.content).iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
    ]
    base = get_settings().public_api_base_url.rstrip("/")
    assert base + "/models/seedance-2.0" in urls
    assert not any(url.endswith(("/seedance-2.5", "/gpt-image-2", "/fake-model", "/prices", "/guide")) for url in urls)
    page = await client.get("/models/seedance-2.0")
    assert page.status_code == 200
    assert "12.34" in page.text and "987.65" not in page.text
    assert 'href="/models/seedance-2.0"' in (await client.get("/models")).text
    assert 'href="/models/video"' in (await client.get("/models")).text
    assert (await client.get("/models/video")).status_code == 200
    for slug in ["seedance-2.5", "gpt-image-2", "fake-model"]:
        response = await client.get("/models/" + slug)
        assert response.status_code == 404
        assert "noindex" in response.headers["X-Robots-Tag"]


async def test_crawler_controls(client):
    robots = await client.get("/robots.txt")
    assert robots.status_code == 200
    assert "Sitemap: " + get_settings().public_api_base_url.rstrip("/") + "/sitemap.xml" in robots.text
    assert "Disallow: /cabinet" not in robots.text  # allow crawling noindex, auth remains mandatory
    for path in ["/cabinet", "/v1/models", "/nonexistent-seo"]:
        assert "noindex" in (await client.get(path)).headers["X-Robots-Tag"]


async def test_partner_program_is_public_indexable_and_linked(client):
    from app.referrals.service import API_TOPUP_RATE, DEVELOPMENT_ORDER_RATE, rate_percent

    response = await client.get("/partners")
    assert response.status_code == 200
    base = get_settings().public_api_base_url.rstrip("/")
    assert f'<link rel="canonical" href="{base}/partners">' in response.text
    assert "X-Robots-Tag" not in response.headers
    assert rate_percent(API_TOPUP_RATE) in response.text
    assert rate_percent(DEVELOPMENT_ORDER_RATE) in response.text
    assert "/cabinet?section=referrals" in response.text
    assert 'src="/ui/motion-mascot-portrait.webp"' in response.text
    portrait = await client.get("/ui/motion-mascot-portrait.webp")
    assert portrait.status_code == 200 and portrait.headers["content-type"].startswith("image/webp")
    assert 'href="/partners"' in (await client.get("/")).text
    assert 'href="/partners"' in (await client.get("/prices")).text
    assert 'href="/partners"' not in (await client.get("/docs")).text
    assert f"<loc>{base}/partners</loc>" in (await client.get("/sitemap.xml")).text


async def test_external_docs_origin_keeps_api_and_public_reference_separate(client, monkeypatch, db_session):
    settings = get_settings()
    docs = "https://xn--e1aikcel5c5a.online/docs"
    api = settings.public_api_base_url.rstrip("/")
    monkeypatch.setattr(settings, "public_docs_url", docs)
    db_session.add(Model(slug="seedance-2.5", name="Seedance 2.5", modality="video", status="production"))
    await db_session.flush()

    page = await client.get("/docs?lang=en")
    assert page.status_code == 200
    assert f'<link rel="canonical" href="{docs}?lang=en">' in page.text
    assert f'href="{docs}?lang=ru"' in page.text
    assert api in page.text
    assert f'href="{api}/?lang=en"' in page.text
    assert f'href="{api}/price?lang=en"' in page.text
    assert f'href="{docs}?lang=ru#connect"' in (await client.get("/")).text
    selected = await client.get("/docs", params={"model": "seedance-2.5"})
    assert f'{docs}?lang=ru&amp;integration=1&amp;model=seedance-2.5&amp;format=pdf' in selected.text
    agent = await client.get("/docs", params={"model": "seedance-2.5", "format": "agent"})
    assert docs in agent.text and api in agent.text
    assert docs not in (await client.get("/sitemap.xml")).text
    assert f"<loc>{docs}</loc>" in (await client.get("/docs/sitemap.xml")).text


async def test_new_publication_refreshes_price_docs_detail_and_sitemap(client, db_session):
    slug = "deepseek-v4-pro"
    model = Model(slug=slug, name="DeepSeek V4 Pro", modality="llm", status="draft")
    db_session.add(model)
    await db_session.flush()
    db_session.add(PartnerPrice(model_id=model.id, mode="input_tokens", resolution="default",
                                price_rub=Decimal("65.00"), provider_cost_usdt=Decimal(".396"),
                                billing_unit="million_tokens"))
    await db_session.commit()
    assert (await client.get("/models/" + slug)).status_code == 404
    assert (await client.get("/docs", params={"model": slug})).status_code == 404
    assert slug not in (await client.get("/price")).text
    model.status = "production"
    await db_session.commit()
    for path in ("/price", "/models", "/models/" + slug, "/docs", "/sitemap.xml"):
        response = await client.get(path)
        assert response.status_code == 200 and slug in response.text
        assert "no-store" in response.headers["Cache-Control"]
    selected = await client.get("/docs", params={"model": slug, "format": "agent"})
    assert selected.status_code == 200 and slug in selected.text
    prices = (await client.get("/api/v1/catalog/pricing")).json()
    assert any(p["model_slug"] == slug and p["mode"] == "input_tokens" for p in prices)


async def test_nano_banana_3_8k_uses_existing_canonical_and_live_tariff(client, db_session, monkeypatch):
    from app.contracts.registry import MODELS

    slug = "nano-banana-3"
    image = MODELS[slug]["image"]
    monkeypatch.setitem(image, "resolutions", list(dict.fromkeys([*image["resolutions"], "8k"])))
    model = Model(slug=slug, name="Nano Banana 3", modality="image", status="production")
    db_session.add(model)
    await db_session.flush()

    def add_price(resolution, rub):
        db_session.add(PartnerPrice(
            model_id=model.id, mode="default", resolution=resolution,
            price_rub=Decimal(rub), billing_unit="generation", provider_cost_usdt=Decimal("0.000001"),
        ))

    add_price("4K", "3.02")
    await db_session.flush()
    path = "/models/" + slug
    before = await client.get(path)
    assert before.status_code == 200 and "изображений в 8K" not in before.text
    add_price("8K", "4.37")
    await db_session.flush()

    result = await client.get(path)
    canonical = get_settings().public_api_base_url.rstrip("/") + path
    assert result.status_code == 200
    assert f'<link rel="canonical" href="{canonical}">' in result.text
    assert "изображений в 8K" in result.text
    assert "4.37 ₽" in result.text
    assert "0.000001" not in result.text
    assert (await client.get("/sitemap.xml")).text.count(f"<loc>{canonical}</loc>") == 1
