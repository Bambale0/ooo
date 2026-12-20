from sqlalchemy import select

from app.accounts.models import Partner
from app.dashboard import web
from app.infrastructure.config import get_settings
from app.referrals.models import ReferralAttribution

URL = "/cabinet/admin/web-referrals"


async def test_admin_can_toggle_web_referrals_without_touching_existing_records(client, db_session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "admin_telegram_id", "881")
    monkeypatch.setattr(settings, "public_api_base_url", "https://testserver")
    admin = Partner(company_name="Admin", project_name="Admin", telegram_id="881")
    guest = Partner(company_name="Guest", project_name="Guest", telegram_id="882")
    db_session.add_all([admin, guest])
    await db_session.commit()
    admin_id, guest_id = admin.id, guest.id
    actor = None
    sid = "private-admin-session"

    async def session(request, db):
        return (await db.get(Partner, actor), sid) if actor else (None, None)

    monkeypatch.setattr(web, "_partner_from_cookie", session)
    client.base_url = "https://testserver"
    headers = {"origin": "https://testserver"}
    form = {"enabled": "1", "csrf": web._csrf_for_session(sid, settings.telegram_bot_token or "")}
    assert (await client.get(URL)).status_code == 401
    actor = guest_id
    assert (await client.get(URL)).status_code == 403
    assert (await client.post(URL, data=form, headers=headers)).status_code == 403
    actor = admin_id
    assert "Выключена" in (await client.get(URL)).text
    assert (await client.get("/r/UNKNOWN1")).status_code == 404
    assert (await client.post(URL, data=form, headers={"origin": "https://other.test"})).status_code == 403
    assert (await client.post(URL, data={**form, "csrf": "invalid"}, headers=headers)).status_code == 403
    assert (await client.post(URL, data={**form, "enabled": "yes"}, headers=headers)).status_code == 422
    assert (await client.post(URL, data=form, headers=headers)).status_code == 303
    assert "Включена" in (await client.get(URL)).text
    assert (await client.get("/r/UNKNOWN1")).status_code == 303
    assert (await client.post(URL, data={**form, "enabled": "0"}, headers=headers)).status_code == 303
    assert "Выключена" in (await client.get(URL)).text
    assert (await client.get("/r/UNKNOWN1")).status_code == 404
    assert await db_session.scalar(select(ReferralAttribution)) is None
