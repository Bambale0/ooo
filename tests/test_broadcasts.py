from decimal import Decimal

import pytest
from sqlalchemy import select

from app.accounts.models import Partner


async def test_publish_is_idempotent_and_includes_web_only_partner(db_session):
    from app.broadcasts.models import Broadcast, Recipient
    from app.broadcasts.service import publish

    admin = Partner(telegram_id='1', company_name='Admin', project_name='Admin', balance_rub=Decimal('0'))
    web = Partner(company_name='Web', project_name='Web', balance_rub=Decimal('0'))
    blocked = Partner(telegram_id='2', company_name='Blocked', project_name='Blocked', status='blocked')
    db_session.add_all([admin, web, blocked])
    await db_session.flush()
    campaign = Broadcast(created_by=admin.id, title='News', body='Hello')
    db_session.add(campaign)
    await db_session.flush()
    await publish(db_session, campaign.id, admin.id)
    await publish(db_session, campaign.id, admin.id)
    rows = (await db_session.execute(select(Recipient))).scalars().all()
    assert {row.partner_id for row in rows} == {admin.id, web.id}
    assert {row.partner_id: row.telegram_status for row in rows} == {admin.id: 'pending', web.id: 'skipped'}


@pytest.mark.parametrize('url', ['javascript:alert(1)', 'https://user:pass@example.com', '//example.org', 'https://'])
def test_unsafe_button_url_is_rejected(url):
    from app.broadcasts.service import validate_link

    with pytest.raises(ValueError):
        validate_link(url)


def test_upload_content_is_not_inferred_from_filename():
    import io

    from app.broadcasts.storage import inspect_file

    with pytest.raises(ValueError):
        inspect_file(io.BytesIO(b'<script>alert(1)</script>'), 'fake.jpg', max_bytes=1024)


def test_pdf_content_and_limit():
    import io

    from app.broadcasts.storage import inspect_file

    raw = b'%PDF-1.7\nbody'
    assert inspect_file(io.BytesIO(raw), 'report.pdf', max_bytes=1024) == (
        'report.pdf', 'application/pdf', len(raw),
    )
    with pytest.raises(ValueError):
        inspect_file(io.BytesIO(raw), 'report.pdf', max_bytes=5)


def test_image_validation_and_filename_sanitization():
    import io

    from PIL import Image

    from app.broadcasts.storage import inspect_file

    data = io.BytesIO()
    Image.new('RGB', (2, 2)).save(data, format='PNG')
    name, mime, size = inspect_file(data, '../../photo.png', max_bytes=1024)
    assert (name, mime, size) == ('photo.png', 'image/png', len(data.getvalue()))


async def test_scheduled_broadcast_not_visible_or_claimed(db_session):
    from datetime import UTC, datetime, timedelta

    from app.broadcasts.delivery import claim_next
    from app.broadcasts.models import Broadcast
    from app.broadcasts.service import publish
    from app.broadcasts.web import unread_count

    partner = Partner(telegram_id="1", company_name="Admin", project_name="Admin")
    db_session.add(partner)
    await db_session.flush()
    campaign = Broadcast(created_by=partner.id, title="Scheduled", body="Later")
    db_session.add(campaign)
    await db_session.flush()
    now = datetime.now(UTC)
    await publish(db_session, campaign.id, partner.id, scheduled_at=now + timedelta(hours=1))
    assert await unread_count(db_session, partner.id) == 0
    assert await claim_next(db_session, now) is None
    assert (await claim_next(db_session, now + timedelta(hours=2))) is not None


async def test_delivery_retry_and_uncertain_outcome_do_not_replay(db_session):
    from contextlib import asynccontextmanager
    from datetime import UTC, datetime, timedelta

    from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter
    from aiogram.methods import SendMessage

    from app.broadcasts.delivery import deliver_one
    from app.broadcasts.models import Broadcast, Recipient
    from app.broadcasts.service import publish

    partner = Partner(telegram_id="1", company_name="Admin", project_name="Admin")
    db_session.add(partner)
    await db_session.flush()
    campaign = Broadcast(created_by=partner.id, title="News", body="Hello")
    db_session.add(campaign)
    await db_session.flush()
    await publish(db_session, campaign.id, partner.id)
    row = (await db_session.execute(select(Recipient))).scalar_one()
    await db_session.commit()

    @asynccontextmanager
    async def factory():
        yield db_session

    class Bot:
        calls = 0

        async def send_message(self, chat_id, text, **kwargs):
            self.calls += 1
            method = SendMessage(chat_id=chat_id, text=text)
            if self.calls == 1:
                raise TelegramRetryAfter(method=method, message="rate limit", retry_after=60)
            raise TelegramNetworkError(method=method, message="lost response")

    bot = Bot()
    assert await deliver_one(bot, session_factory=factory)
    assert row.telegram_status == "pending" and row.next_part == 0
    assert not await deliver_one(bot, session_factory=factory)
    row.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    assert await deliver_one(bot, session_factory=factory)
    assert row.telegram_status == "unknown"
    assert not await deliver_one(bot, session_factory=factory)
    assert bot.calls == 2


@pytest.mark.parametrize(("filename", "content_type", "raw", "method"), [
    ("test.pdf", "application/pdf", b"%PDF-1.7", "document"),
    ("test.mp4", "video/mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00", "video"),
])
async def test_delivery_uses_native_attachment_and_progress(
    db_session, monkeypatch, tmp_path, filename, content_type, raw, method,
):
    import io
    from contextlib import asynccontextmanager
    from datetime import UTC, datetime, timedelta

    from app.broadcasts.delivery import deliver_one
    from app.broadcasts.models import Attachment, Broadcast, Recipient
    from app.broadcasts.service import publish
    from app.broadcasts.storage import inspect_file, store
    from app.infrastructure.config import get_settings

    monkeypatch.setattr(get_settings(), "broadcast_storage_dir", str(tmp_path))
    partner = Partner(telegram_id="1", company_name="Admin", project_name="Admin")
    db_session.add(partner)
    await db_session.flush()
    campaign = Broadcast(created_by=partner.id, title="News", body="Hello")
    db_session.add(campaign)
    await db_session.flush()
    assert inspect_file(io.BytesIO(raw), filename, max_bytes=1024) == (filename, content_type, len(raw))
    file = Attachment(broadcast_id=campaign.id, file_name=filename, content_type=content_type, size_bytes=len(raw))
    db_session.add(file)
    await db_session.flush()
    await store(file.id, io.BytesIO(raw), file.content_type)
    await publish(db_session, campaign.id, partner.id)
    row = (await db_session.execute(select(Recipient))).scalar_one()
    await db_session.commit()

    @asynccontextmanager
    async def factory():
        yield db_session

    class Bot:
        calls = []

        async def send_message(self, chat_id, text, **kwargs):
            self.calls.append(("message", text))

        async def send_document(self, chat_id, document):
            self.calls.append(("document", document.filename))

        async def send_video(self, chat_id, video, *, supports_streaming):
            assert supports_streaming is True
            self.calls.append(("video", video.filename))

    bot = Bot()
    assert await deliver_one(bot, session_factory=factory)
    assert row.next_part == 1 and row.telegram_status == "pending"
    row.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    assert await deliver_one(bot, session_factory=factory)
    assert row.next_part == 2 and row.telegram_status == "sent"
    assert not await deliver_one(bot, session_factory=factory)
    assert bot.calls == [("message", "News\n\nHello"), (method, filename)]


async def test_test_publication_is_immutable_and_only_for_operator(db_session):
    from app.broadcasts.models import Attachment, Broadcast, Recipient
    from app.broadcasts.service import test_publication

    admin = Partner(telegram_id="1", company_name="Admin", project_name="Admin")
    other = Partner(telegram_id="2", company_name="Client", project_name="Client")
    db_session.add_all([admin, other])
    await db_session.flush()
    draft = Broadcast(created_by=admin.id, title="Original", body="Text")
    db_session.add(draft)
    await db_session.flush()
    file = Attachment(broadcast_id=draft.id, file_name="test.pdf", content_type="application/pdf", size_bytes=9)
    db_session.add(file)
    await db_session.flush()
    first = await test_publication(db_session, draft.id, admin.id)
    second = await test_publication(db_session, draft.id, admin.id)
    assert first.id == second.id and draft.published_at is None
    recipient = (await db_session.execute(select(Recipient))).scalar_one()
    assert recipient.partner_id == admin.id
    copy = (await db_session.execute(
        select(Attachment).where(Attachment.broadcast_id == first.id)
    )).scalar_one()
    assert copy.object_id == file.id
    draft.title = "Updated"
    third = await test_publication(db_session, draft.id, admin.id)
    assert third.id != first.id and first.title == "Original"


async def test_dashboard_popup_is_opt_in_recipient_scoped_and_dismissible(client, db_session, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.broadcasts.models import Attachment, Broadcast, Recipient
    from app.broadcasts.service import publish, test_publication
    from app.dashboard.web import _csrf_for_session
    from app.infrastructure.config import get_settings

    admin = Partner(telegram_id="1", company_name="Admin", project_name="Admin")
    client_partner = Partner(telegram_id="2", company_name="Client", project_name="Client")
    stranger = Partner(telegram_id="3", company_name="Other", project_name="Other")
    db_session.add_all([admin, client_partner, stranger])
    await db_session.flush()
    campaign = Broadcast(created_by=admin.id, title="Video news", body="<script>raw</script>")
    routine = Broadcast(created_by=admin.id, title="Routine update", body="Text")
    future = Broadcast(created_by=admin.id, title="Scheduled", body="Later")
    db_session.add_all([campaign, routine, future])
    await db_session.flush()
    video = Attachment(broadcast_id=campaign.id, file_name="model.mp4", content_type="video/mp4", size_bytes=123)
    db_session.add(video)
    test = await test_publication(db_session, campaign.id, admin.id)
    assert not test.show_on_dashboard
    await publish(db_session, campaign.id, admin.id, [client_partner.id], show_on_dashboard=True)
    await publish(db_session, routine.id, admin.id, [client_partner.id])
    await publish(
        db_session, future.id, admin.id, [client_partner.id],
        scheduled_at=datetime.now(UTC) + timedelta(days=1), show_on_dashboard=True,
    )
    popup_id = (await db_session.execute(
        select(Recipient.id).where(Recipient.broadcast_id == campaign.id),
    )).scalar_one()

    admin_id, client_id, stranger_id = admin.id, client_partner.id, stranger.id
    actor, session_id = client_id, "session-fixture"

    async def signed_in(_request, _db):
        return await _db.get(Partner, actor), session_id

    monkeypatch.setattr("app.dashboard.web._partner_from_cookie", signed_in)
    origin = get_settings().public_api_base_url.rstrip("/")
    csrf = _csrf_for_session(session_id, get_settings().telegram_bot_token or "")
    overview = "/cabinet/workspace-data?section=overview"
    read = f"/cabinet/broadcast-read/{popup_id}"
    headers = {"origin": origin, "accept": "application/json"}

    response = await client.get(overview)
    assert response.status_code == 200 and response.headers["Vary"] == "Cookie"
    popup = response.json()["broadcastPopup"]
    assert popup["id"] == popup_id and popup["title"] == "Video news" and popup["csrf"] == csrf
    assert popup["attachments"] == [{"id": video.id, "name": "model.mp4", "contentType": "video/mp4"}]
    classic = await client.get("/cabinet?section=overview&ui=classic")
    assert classic.status_code == 200
    assert "data-dashboard-broadcast" in classic.text and "playsinline" in classic.text
    assert "&lt;script&gt;raw&lt;/script&gt;" in classic.text and "<script>raw</script>" not in classic.text

    actor = stranger_id
    assert (await client.get(overview)).json()["broadcastPopup"] is None
    assert (await client.post(read, data={"csrf": csrf}, headers=headers)).status_code == 404
    actor = admin_id
    assert (await client.get(overview)).json()["broadcastPopup"] is None  # Test copy is never a popup.
    actor = client_id
    assert (await client.post(read, data={"csrf": "wrong"}, headers=headers)).status_code == 403
    assert (await client.get(overview)).json()["broadcastPopup"]["id"] == popup_id

    for _ in range(2):
        response = await client.post(read, data={"csrf": csrf}, headers=headers)
        assert response.status_code == 200 and response.json() == {"ok": True}
    assert (await client.get(overview)).json()["broadcastPopup"] is None
    inbox = (await client.get("/cabinet/workspace-data?section=notifications")).json()
    assert {row["title"]: row["read"] for row in inbox["rows"]} == {"Video news": True, "Routine update": False}
