"""Navigation and public catalog regressions: availability, exact prices and safe docs links."""

import re
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.accounts.models import Partner
from app.catalog.models import Model, PartnerPrice
from app.dashboard.portal_ui import page_html


@pytest.mark.parametrize("language", ("ru", "en"))
async def test_documentation_is_a_navigable_developer_hub(client, language):
    response = await client.get("/docs", params={"lang": language})
    assert response.status_code == 200
    assert 'class="docs-page"' in response.text
    assert 'id="docs-nav-search"' in response.text
    assert 'id="public-api-base"' in response.text
    assert 'data-copy-target="public-api-base"' in response.text
    for anchor in ("connect", "models", "video", "errors"):
        assert f'href="#{anchor}"' in response.text
        assert f'id="{anchor}"' in response.text
    assert "/v1/models" in response.text
    assert "/v1/v1/" not in response.text
    assert "procurement" not in response.text.lower()


def test_portal_navigation_has_visible_docs_and_catalog_actions():
    partner = Partner(
        company_name="Example", project_name="Demo", telegram_id="123456",
        status="active", balance_rub=Decimal("100.00"),
    )
    response = page_html(partner, "overview", "<p>Safe</p>", "test-csrf")
    assert 'href="/guide?lang=ru"' in response.body.decode()
    assert 'href="/prices"' in response.body.decode()
    assert "Документация" in response.body.decode()
    assert 'class="topbar-actions"' in response.body.decode()


async def test_catalog_is_browsable_without_js_and_never_leaks_draft(client, db_session):
    public = Model(
        slug="gpt-6-astra", name="Example text model",
        modality="llm", status="production",
    )
    private = Model(
        slug="private-incomplete", name="PRIVATE_INTERNAL_MODEL", modality="llm", status="draft",
    )
    restricted = Model(
        slug="restricted-model", name="RESTRICTED_INTERNAL_MODEL",
        modality="video", status="restricted",
    )
    injected = Model(
        slug="public-special", name="<script>alert('x')</script>",
        modality="image", status="production",
    )
    db_session.add_all([public, private, restricted, injected])
    await db_session.flush()
    for model, amount in (
        (public, Decimal("9.55")),
        (private, Decimal("88888.00")),
        (restricted, Decimal("44444.00")),
        (injected, Decimal("25.00")),
    ):
        db_session.add(
            PartnerPrice(
                model_id=model.id, mode="default", resolution="default",
                price_rub=amount, billing_unit="million_tokens",
                provider_cost_usdt=Decimal("999.99"),
            )
        )
    await db_session.flush()
    response = await client.get("/models")
    assert response.status_code == 200
    body = response.text
    assert "Example text model" in body
    assert "gpt-6-astra" in body
    assert "9.55" in body
    assert "/v1/responses" in body
    assert "/v1/v1/" not in body
    assert "PRIVATE_INTERNAL_MODEL" not in body
    assert "RESTRICTED_INTERNAL_MODEL" not in body
    assert "88888.00" not in body
    assert "999.99" not in body
    assert '<script>alert(' not in body
    assert "&lt;script&gt;" in body
    assert 'id="price-search"' in body
    assert 'id="price-sort"' in body
    assert 'data-kind="text"' in body
    assert 'data-kind="image"' in body
    assert 'id="no-results"' in body
    assert "<tbody>" in body
    assert (await client.get("/prices")).text == body
    assert (await client.get("/price")).text == body


async def test_public_model_reference_keeps_exact_contract_endpoint(client, db_session):
    model = Model(
        slug="gpt-6-astra", name="GPT Astra Model",
        modality="llm", status="production",
    )
    db_session.add(model)
    await db_session.flush()
    html = (await client.get("/docs")).text
    assert "GPT Astra Model" in html
    assert "/v1/responses" in html
    assert "/v1/v1/responses" not in html


async def test_public_catalog_empty_state_has_fallback_for_no_javascript(client):
    response = await client.get("/models")
    assert response.status_code == 200
    assert "Приём заказов ещё не открыт" in response.text
    assert 'href="/docs">Открыть документацию' in response.text
    assert 'id="price-search"' not in response.text


@pytest.mark.parametrize("current_rate", (Decimal("84.50"), Decimal("91.73"), None))
async def test_happywan_html_uses_public_price_fx_without_repricing_other_models(
    client, db_session, monkeypatch, current_rate,
):
    happywan = Model(slug="happywan", name="HappyWan", modality="video", status="production")
    other = Model(slug="seedance-2.0", name="Seedance 2.0", modality="video", status="production")
    db_session.add_all([happywan, other])
    await db_session.flush()
    for resolution, cost in (("480p", "0.029"), ("720p", "0.058"), ("1080p", "0.116")):
        db_session.add(PartnerPrice(
            model_id=happywan.id, mode="default", resolution=resolution,
            price_rub=Decimal("999.99"), billing_unit="second", provider_cost_usdt=Decimal(cost),
        ))
    db_session.add(PartnerPrice(
        model_id=other.id, mode="default", resolution="720p", price_rub=Decimal("9.55"),
        new_partner_price_rub=Decimal("10.27"), billing_unit="second", provider_cost_usdt=Decimal("0.07"),
    ))
    await db_session.commit()

    calls = 0

    async def current_fx(db):
        nonlocal calls
        calls += 1
        if current_rate is None:
            raise HTTPException(503, "provider_temporarily_unavailable")
        return {"rate": current_rate}

    monkeypatch.setattr("app.billing.fx.current_fx", current_fx)
    public = await client.get("/api/v1/catalog/pricing")
    if current_rate is None:
        assert public.status_code == 503
        expected = {}
    else:
        assert public.status_code == 200
        expected = {
            row["resolution"]: f'{Decimal(row["price_rub"]):.2f}'
            for row in public.json() if row["model_slug"] == "happywan"
        }
        assert len(expected) == 3

    for path in ("/prices", "/models", "/models/video", "/models/happywan"):
        response = await client.get(path)
        assert response.status_code == 200
        body = response.text
        rows = {
            resolution: row
            for row in re.findall(r'<tr [^>]*data-model-slug="happywan">.*?</tr>', body)
            for resolution in re.findall(r'<span>([0-9]+p)</span>', row)
        }
        assert set(rows) == {"480p", "720p", "1080p"}
        for resolution, row in rows.items():
            if expected:
                assert f'data-price="{expected[resolution]}"' in row
                assert f'{expected[resolution]} ₽' in row
            else:
                assert "data-price=" not in row
                assert "Цена временно недоступна" in row
        if path != "/models/happywan":
            assert 'data-price="10.27" data-model-slug="seedance-2.0"' in body
            if expected:
                assert f'от {min(expected.values(), key=Decimal)} ₽' in body
            else:
                assert "Цена временно недоступна" in body.split('class="directory-prices"', 1)[1]
        assert "999.99" not in body
    assert calls == 5

    fixed_price_page = await client.get("/models/seedance-2.0")
    assert fixed_price_page.status_code == 200
    assert "10.27 ₽" in fixed_price_page.text
    assert calls == 5


async def test_public_catalog_english_empty_state_and_canonical(client):
    response = await client.get("/prices?lang=en")
    assert response.status_code == 200
    assert '<html lang="en">' in response.text
    assert "Ordering is not open yet" in response.text
    assert 'href="/models?lang=en"' in response.text
    assert re.search(r'<link rel="canonical" href="[^"]+/models\?lang=en">', response.text)
    assert 'hreflang="ru"' in response.text
    assert 'href="/docs?lang=en"' in response.text


async def test_public_catalog_english_keeps_price_and_contract_from_same_rows(client, db_session):
    model = Model(slug="gpt-6-astra", name="Example <model>", modality="llm", status="production")
    db_session.add(model)
    await db_session.flush()
    db_session.add(PartnerPrice(
        model_id=model.id, mode="default", resolution="default",
        price_rub=Decimal("9.55"), billing_unit="million_tokens",
        provider_cost_usdt=Decimal("999.99"),
    ))
    await db_session.flush()
    ru = (await client.get("/models")).text
    en = (await client.get("/models?lang=en")).text
    assert "Models and pricing" in en
    assert "Sort by" in en
    assert "No matches" in en
    assert "per 1 million tokens" in en
    assert "Example &lt;model&gt;" in en
    assert 'href="/guide?lang=en#text"' in en
    assert 'href="/docs?lang=en&amp;model=gpt-6-astra#integrations"' in en
    assert 'href="/models/gpt-6-astra?lang=en"' in en
    for invariant in ('data-price="9.55"', "/v1/responses", "gpt-6-astra", "9.55 ₽"):
        assert invariant in en and invariant in ru
    assert "999.99" not in en
    assert "за 1 млн токенов" not in en


async def test_public_model_pages_keep_language_and_exact_tariff(client, db_session):
    model = Model(slug="gpt-6-astra", name="Example Astra", modality="llm", status="production")
    db_session.add(model)
    await db_session.flush()
    db_session.add(PartnerPrice(
        model_id=model.id, mode="default", resolution="default",
        price_rub=Decimal("9.55"), billing_unit="million_tokens",
        provider_cost_usdt=Decimal("999.99"),
    ))
    await db_session.flush()
    category = await client.get("/models/text?lang=en")
    assert category.status_code == 200
    assert "Language models and LLMs" in category.text
    assert 'href="/models/gpt-6-astra?lang=en"' in category.text
    detail = await client.get("/models/gpt-6-astra?lang=en")
    assert detail.status_code == 200
    assert '<html lang="en">' in detail.text
    assert "Sign in to try the model" in detail.text
    assert "Request examples" in detail.text and "POST /v1/responses" in detail.text
    assert "9.55 ₽" in detail.text and "999.99" not in detail.text
    assert 'href="/models?lang=en"' in detail.text
    assert 'href="/models/text?lang=en"' in detail.text
    assert 'href="/models/gpt-6-astra?lang=ru" lang="ru"' in detail.text
    assert '/models/gpt-6-astra?lang=en">' in detail.text
    assert 'hreflang="ru"' in detail.text
    assert "private, no-store" in detail.headers["Cache-Control"]
    assert detail.headers["Vary"] == "Cookie"
    assert (await client.get("/models/unavailable?lang=en")).status_code == 404
    assert '<html lang="ru">' in (await client.get("/models/gpt-6-astra")).text


@pytest.mark.parametrize("language", ("ru", "en"))
async def test_agent_guides_open_from_public_docs_and_only_offer_public_native_models(client, db_session, language):
    db_session.add_all([
        Model(slug="gpt-6.2-sol", name="GPT", modality="llm", status="production"),
        Model(slug="claude-sonnet-5-5", name="CLAUDE", modality="llm", status="production"),
        Model(slug="glm-5.3-flashx", name="GLM", modality="llm", status="production"),
        Model(slug="claude-opus-5-5", name="RESTRICTED", modality="llm", status="restricted"),
    ])
    await db_session.flush()
    response = await client.get("/docs", params={"lang": language})
    assert response.status_code == 200
    body = response.text.split('<section class="agent-guides"', 1)[1].split("</section>", 1)[0]
    for agent in ("claude-code", "codex", "cline", "copilot", "openclaw", "hermes", "opencode", "zcode",
                  "jetbrains", "cursor", "gemini", "antigravity", "grok", "claude-desktop"):
        assert f'id="agent-{agent}"' in body
    for protocol, model in (("messages", "claude-sonnet-5-5"), ("responses", "gpt-6.2-sol"),
                            ("chat/completions", "glm-5.3-flashx")):
        assert f'data-agent-model="{protocol}"' in body
        assert f'<option value="{model}">' in body
    assert "claude-opus-5-5" not in body
    assert "data-copy-target" in body
    assert "Read-Host" in body and "read -rsp" in body
    assert "/agents/v1" in body
    assert 'href="#agents"' in response.text
    assert 'type="password"' not in body
    openclaw = body.split('id="agent-openclaw"', 1)[1].split("</details>", 1)[0]
    for compatibility, provider, slug in (
        ("anthropic", "neuronych-claude", "claude-sonnet-5-5"),
        ("openai-responses", "neuronych-gpt", "gpt-6.2-sol"),
        ("openai", "neuronych-chat", "glm-5.3-flashx"),
    ):
        assert f"--custom-compatibility {compatibility}" in openclaw
        assert f"--custom-provider-id {provider}" in openclaw
        assert f"{provider}/{slug}" in openclaw
    assert "--custom-api-key" not in openclaw
    assert "--accept-risk" not in openclaw
    assert "OPENCLAW_STATE_DIR" in openclaw
    assert "OPENCLAW_CONFIG_PATH" in openclaw
    assert "NEURONYCH_API_KEY" in openclaw
    assert "anthropic-messages" in openclaw
