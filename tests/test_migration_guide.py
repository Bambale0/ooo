import pytest


@pytest.mark.parametrize("route", ["/docs", "/guide"])
@pytest.mark.parametrize("lang,title", [("ru", "Переход с другого API"), ("en", "Migrating from another API")])
async def test_migration_scenarios_are_visible_without_a_session(client, route, lang, title):
    response = await client.get(route, params={"lang": lang})
    assert response.status_code == 200
    assert 'href="#migration"' in response.text
    section = response.text.split('<section id="migration">', 1)[1].split("</section>", 1)[0]
    assert title in section
    assert section.count("<details>") == 6
    assert all(f"<strong>{status}</strong>" in section for status in ("exact", "partial", "unsupported"))
    assert "<form" not in section and "<input" not in section and "<script" not in section
    assert 'href="#connect"' in section
