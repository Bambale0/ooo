from decimal import Decimal

import pytest

from app.catalog.models import Model, PartnerPrice
from app.infrastructure.config import get_settings


async def test_metrika_controls_are_only_rendered_for_configured_api_site(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "privacy_policy_url", "https://example.org/privacy")
    assert 'id="site-analytics"' not in (await client.get("/models")).text

    monkeypatch.setattr(settings, "public_api_base_url", "https://api.xn--e1aikcel5c5a.online")
    public = await client.get("/models")
    assert 'id="site-analytics" data-counter="114887214" hidden' in public.text
    assert 'src="/ui/metrika.js"' in public.text
    assert "mc.yandex.ru" not in public.text
    assert 'id="site-analytics"' not in (await client.get("/cabinet")).text


async def test_root_is_a_working_public_entry(client):
    root = await client.get("/")
    docs = await client.get("/docs")
    assert root.status_code == 200
    assert "Интеллект<br><span>без границ.</span>" in root.text
    assert 'href="/models"' in root.text
    assert 'class="capability-index"' in root.text
    for category in ("text", "image", "video"):
        assert f'href="/models/{category}"' in root.text
    assert 'src="/ui/neuronych.webp"' in root.text
    assert 'href="/guide?lang=ru#connect"' in root.text
    assert 'href="/price"' in root.text
    assert root.text != docs.text
    assert (await client.get("/price")).text == (await client.get("/prices")).text


async def test_public_home_advertises_nano_banana_3_without_embedding_stale_prices(client):
    for path, cta, claim in (
        ("/", "Модель и цены", "до 14 референсов"),
        ("/?lang=en", "Model and pricing", "up to 14 reference images"),
    ):
        response = await client.get(path)
        assert response.status_code == 200
        assert 'aria-labelledby="nano3-launch-title"' in response.text
        assert '<h2 id="nano3-launch-title">Nano Banana 3</h2>' in response.text
        assert f'href="/models/nano-banana-3">{cta}' in response.text
        assert claim in response.text
        assert '<p id="nano3-launch-prices" hidden></p>' in response.text
        assert 'src="/ui/nano3-launch.js" defer' in response.text

    asset = await client.get("/ui/nano3-launch.js")
    assert asset.status_code == 200
    assert asset.headers["content-type"].startswith("text/javascript")
    assert "/api/v1/catalog/pricing" in asset.text


async def test_public_entry_links_ctas_to_the_configured_telegram_bot(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "telegram_bot_username", "apineurobrobot")
    root = await client.get("/")
    deep_link = "https://t.me/apineurobrobot"
    assert root.text.count(f'href="{deep_link}"') == 2
    assert "Telegram-бот" in root.text
    assert "Подать заявку" not in root.text
    assert "?start=apply" not in root.text
    assert 'class="button primary telegram-button"' in root.text
    assert 'class="telegram-link"' in root.text
    assert 'target="_blank" rel="noopener noreferrer"' in root.text
    assert '<svg viewBox="0 0 24 24" aria-hidden="true"' in root.text
    assert "8692549118:" not in root.text


@pytest.mark.parametrize(
    "asset,mime",
    [
        ("brand.css", "text/css"),
        ("cult.css", "text/css"),
        ("brand.js", "text/javascript"),
        ("motion.css", "text/css"),
        ("motion.js", "text/javascript"),
        ("metrika.js", "text/javascript"),
        ("logo-mark.svg", "image/svg+xml"),
        ("neuronych.webp", "image/webp"),
    ],
)
async def test_packaged_brand_assets_are_served_with_correct_type(client, asset, mime):
    response = await client.get(f"/ui/{asset}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(mime)
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content


@pytest.mark.parametrize("asset", ["guide.py", "catalog.json", ".env", "%2e%2e%2fguide.py"])
async def test_public_assets_do_not_expose_other_files(client, asset):
    assert (await client.get(f"/ui/{asset}")).status_code == 404


async def test_empty_prices_explain_next_step(client):
    response = await client.get("/prices")
    assert response.status_code == 200
    assert "Приём заказов ещё не открыт" in response.text
    assert 'href="/docs">Открыть документацию' in response.text
    assert '<input id="price-search"' not in response.text


async def test_prices_keep_precision_visibility_and_escape_untrusted_names(client, db_session):
    public = Model(slug="visible", name='<script>alert("x")</script>', modality="image", status="production")
    draft = Model(slug="draft", name="PRIVATE_DRAFT_NAME", modality="image", status="draft")
    db_session.add_all([public, draft])
    await db_session.flush()
    for model in (public, draft):
        db_session.add(
            PartnerPrice(
                model_id=model.id,
                mode="standard",
                resolution="1024",
                price_rub=Decimal("1234.50"),
                provider_cost_usdt=Decimal("987.654321"),
                billing_unit="generation",
            )
        )
    await db_session.flush()
    body = (await client.get("/prices")).text
    assert "1234.50" in body
    assert "987.654321" not in body
    assert "PRIVATE_DRAFT_NAME" not in body
    assert '<script>alert("x")</script>' not in body
    assert "&lt;script&gt;" in body
    assert "<tbody>" in body  # The actual prices remain readable without JavaScript.
    assert 'id="no-results"' in body


async def test_separate_docs_origin_uses_api_theme(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "public_docs_url", "https://docs.example.test/docs")
    monkeypatch.setattr(settings, "public_api_base_url", "https://api.example.test")
    docs = await client.get("/docs")
    assert docs.status_code == 200
    assert 'href="https://api.example.test/ui/cult.css?v=1"' in docs.text
    assert (await client.get("/ui/cult.css")).status_code == 200


MOTION_MEDIA = [
    "motion-hero.mp4", "motion-transform.mp4", "motion-chrome.mp4",
    "motion-hero-poster.webp", "motion-transform-poster.webp", "motion-chrome-poster.webp",
    "motion-ai-image-generation.webp", "motion-video-generation.webp", "motion-llm-text-models.webp",
    "motion-audio-speech.webp", "motion-code-api.webp", "motion-multimodal-tools.webp",
    "motion-neural-infrastructure.webp", "motion-mascot-portrait.webp",
]


async def test_cinematic_home_has_real_media_and_controls(client):
    root = await client.get("/")
    assert root.status_code == 200
    assert 'id="motion-hero"' in root.text
    assert 'data-src="/ui/motion-hero.mp4"' in root.text
    assert 'id="motion-transform"' in root.text
    assert 'data-src="/ui/motion-transform.mp4"' in root.text
    assert 'data-src="/ui/motion-chrome.mp4"' in root.text
    assert 'id="motion-play"' in root.text
    assert 'class="motion-halftone"' in root.text
    assert 'href="/models/image"' in root.text
    assert 'href="/models/video"' in root.text
    assert 'href="/models/text"' in root.text
    assert 'href="/models/audio"' not in root.text


@pytest.mark.parametrize("asset", MOTION_MEDIA)
async def test_release_contains_every_approved_motion_asset(client, asset):
    response = await client.get(f"/ui/{asset}")
    assert response.status_code == 200, asset
    expected = "video/mp4" if asset.endswith(".mp4") else "image/webp"
    assert response.headers["content-type"].startswith(expected)
    assert response.headers["x-content-type-options"] == "nosniff"
    assert len(response.content) > 1024


async def test_video_can_be_scrubbed_using_http_range(client):
    response = await client.get("/ui/motion-transform.mp4", headers={"Range": "bytes=0-127"})
    assert response.status_code == 206
    assert response.headers["content-range"].startswith("bytes 0-127/")
    assert len(response.content) == 128
    assert "bytes" in response.headers["accept-ranges"]


async def test_public_home_content_and_footer_navigation(client):
    response = await client.get("/")
    assert response.status_code == 200
    for anchor in ("possibilities", "use-cases", "home-faq", "getting-started"):
        assert f'id="{anchor}"' in response.text
    assert response.text.index('id="possibilities"') < response.text.index('class="motion-scroll"')
    assert 'aria-label="Разделы сайта"' in response.text


async def test_referral_estimate_has_no_money_side_effects(client, db_session):
    from sqlalchemy import func, select

    from app.referrals.models import ReferralCommission

    for lang in ("ru", "en"):
        data = {"topup": "100.50", "order": "500", "lang": lang}
        reply = await client.post("/partners/estimate", data=data)
        assert reply.status_code == 200 and f'<html lang="{lang}">' in reply.text
        assert 'id="reward-total">107.04 ₽' in reply.text
        assert "no-store" in reply.headers["cache-control"]
        assert 'name="topup"' in (await client.get("/partners?lang=" + lang)).text
    for invalid in ("-1", "nan", "1.555", "1e90", "99999999999999999"):
        assert (await client.post("/partners/estimate", data=dict(data, topup=invalid))).status_code == 422
    zero = await client.post("/partners/estimate", data=dict(data, order="0", topup="0"))
    assert 'id="reward-total">0.00 ₽' in zero.text
    assert not await db_session.scalar(select(func.count()).select_from(ReferralCommission))
