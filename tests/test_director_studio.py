from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.telegram.ui import home_keyboard


def test_director_button_is_admin_beta_only():
    def callbacks(admin):
        return [b.callback_data for row in home_keyboard(admin=admin).inline_keyboard for b in row]

    assert "d:home" in callbacks(True)
    assert "d:home" not in callbacks(False)


async def test_private_asset_and_scene_isolation(db_session):
    from app.accounts.models import Partner
    from app.telegram.director import asset_for, scene_for
    from app.telegram.models import DirectorAsset, DirectorScene

    p = Partner(telegram_id="123", company_name="Company", project_name="Project")
    db_session.add(p)
    await db_session.flush()
    asset = DirectorAsset(partner_id=p.id, telegram_id="123", name="Max", kind="image", file_id="tg-file")
    scene = DirectorScene(partner_id=p.id, telegram_id="123", name="Scene A", kind="video", settings={}, refs=[])
    db_session.add_all([asset, scene])
    await db_session.flush()
    assert await asset_for(db_session, p.id, "123", asset.id) is asset
    assert await scene_for(db_session, p.id, "123", scene.id) is scene
    assert await asset_for(db_session, p.id, "456", asset.id) is None
    assert await scene_for(db_session, p.id, "456", scene.id) is None
    assert await asset_for(db_session, "other", "123", asset.id) is None
    assert await scene_for(db_session, "other", "123", scene.id) is None


def test_scene_reference_numbers_are_per_kind_and_per_scene():
    from app.telegram.director import build_body, numbered

    refs = [
        {"id": "max", "kind": "image", "name": "Max"},
        {"id": "audio", "kind": "audio", "name": "Voice"},
        {"id": "lera", "kind": "image", "name": "Lera"},
        {"id": "max", "kind": "image", "name": "Max"},
    ]
    assert [label for label, _ in numbered(refs)] == ["Image 1", "Audio 1", "Image 2", "Image 3"]
    assert [label for label, _ in numbered(refs[2:])] == ["Image 1", "Image 2"]
    p, body = build_body(
        "video",
        "Max @Image 1 and Lera @Image 2",
        {"resolution": "720p", "aspect_ratio": "16:9", "duration": 8},
        refs,
        {"max": "https://example.org/max", "lera": "https://example.org/lera", "audio": "https://example.org/sound"},
    )
    assert p == "videos/generations"
    assert body["reference_images"] == [
        {"url": "https://example.org/max"},
        {"url": "https://example.org/lera"},
        {"url": "https://example.org/max"},
    ]
    assert body["reference_audios"] == [{"url": "https://example.org/sound"}]
    assert body["prompt"] == "Max @Image 1 and Lera @Image 2"


def test_photo_reference_creation_uses_nano_banana_21():
    from app.telegram.director import build_body

    p, b = build_body("image", "draw Max", {"resolution": "2K", "aspect_ratio": "16:9"}, [], {})
    assert p == "images/generations" and b["model"] == "nano-banana-2.1" and b["n"] == 1


from tests.test_telegram_cabinet import cabinet  # noqa: E402,F401,F811


async def test_personal_director_access_is_not_admin_or_public(cabinet, db_session, monkeypatch):  # noqa: F811
    from app.accounts.models import Partner
    from app.infrastructure.config import get_settings
    from app.telegram.director import allowed
    from app.telegram.service import is_admin

    db_session.add_all([
        Partner(telegram_id="123", company_name="Allowed", project_name="Test"),
        Partner(telegram_id="124", company_name="Other", project_name="Test"),
    ])
    await db_session.commit()
    settings = get_settings()
    monkeypatch.setattr(settings, "telegram_director_public_enabled", False)
    monkeypatch.setattr(settings, "telegram_director_allowed_ids", " 123, 456 ")
    assert allowed("123") and allowed("456") and allowed("999")
    assert not allowed("124") and not allowed("12") and not is_admin("123")

    feed, _ = cabinet

    def callbacks(messages):
        return {
            b.callback_data
            for m in messages if getattr(m, "reply_markup", None)
            for row in m.reply_markup.inline_keyboard for b in row
        }

    menu = callbacks(await feed(user=123, callback="main_menu"))
    assert "d:home" in menu and "admin_menu" not in menu
    assert "d:home" not in callbacks(await feed(user=124, callback="main_menu"))
    messages = await feed(user=123, callback="d:home")
    assert any("Режиссёр" in (getattr(m, "text", "") or "") for m in messages)
    messages = await feed(user=124, callback="d:home")
    assert any("недоступен" in (getattr(m, "text", "") or "") for m in messages)
    messages = await feed(user=456, callback="d:home")
    assert any("недоступен" in (getattr(m, "text", "") or "") for m in messages)


async def test_real_telegram_flow_owner_files_persistent_scene_ordinals_and_confirm(cabinet, db_session, monkeypatch):  # noqa: F811
    from app.accounts.models import ApiKey, Partner
    from app.generations.models import Generation
    from app.infrastructure.config import get_settings
    from app.telegram.director_worker import claim
    from app.telegram.models import DirectorAsset, DirectorRun, DirectorScene
    from tests.test_native_inference import setup

    def upstream_forbidden(_):
        raise AssertionError("A quote or confirmation alone must not call provider")

    owner, _, upstream = await setup(
        db_session,
        monkeypatch,
        upstream_forbidden,
        model="happywan",
        category="video",
        rates=[("default", "720p", "second", Decimal("10"), Decimal(".058"))],
    )
    owner.telegram_id = "999"
    monkeypatch.setattr(get_settings(), "happywan_only_tm_partner_id", owner.id)
    other = Partner(telegram_id="123", company_name="Other", project_name="Other", balance_rub=100)
    db_session.add(other)
    await db_session.commit()
    feed, _ = cabinet
    await feed(user=999, callback="d:home")
    await feed(user=999, callback="d:upload:lib")
    document = {
        "file_id": "tg-max",
        "file_unique_id": "unique-max",
        "file_name": "max.png",
        "mime_type": "image/png",
        "file_size": 128,
    }
    await feed(user=999, document=document)
    await feed(user=999, text="Max")
    asset = await db_session.scalar(select(DirectorAsset))
    assert asset.name == "Max" and asset.telegram_id == "999" and asset.file_id == "tg-max"
    await feed(user=999, callback="d:new:video")
    await feed(user=999, text="Scene A")
    scene = await db_session.scalar(select(DirectorScene))
    sid = scene.id
    await feed(user=999, callback=f"d:add:{sid}:{asset.id}")
    await feed(user=999, callback=f"d:prompt:{sid}")
    await feed(user=999, text="Start with @Image 1")
    await feed(user=999, text="Then slow camera pan.")
    await feed(user=999, callback=f"d:scene:{sid}")
    await db_session.refresh(scene)
    assert scene.prompt == "Start with @Image 1\nThen slow camera pan."
    assert scene.refs[0]["id"] == asset.id
    # Public switch still cannot see another account's records.
    monkeypatch.setattr(get_settings(), "telegram_director_public_enabled", True)
    messages = await feed(user=123, callback=f"d:scene:{sid}")
    assert "Сцена не найдена" in messages[-1].text
    messages = await feed(user=123, callback="d:lib:0")
    assert all("Max" not in str(m) for m in messages)
    from types import SimpleNamespace

    from app.dashboard.playground import _estimate
    from app.telegram.director import build_body

    protocol, body = build_body(
        scene.kind,
        scene.prompt,
        scene.settings,
        scene.refs,
        {r["id"]: "https://example.invalid/ref" for r in scene.refs},
    )
    assert Decimal(await _estimate(db_session, owner, SimpleNamespace(protocol=protocol, body=body))) > 0
    messages = await feed(user=999, callback=f"d:quote:{sid}")
    run = await db_session.scalar(select(DirectorRun))
    assert run is not None, messages[-1].text
    assert run.status == "quoted" and run.snapshot["prompt"] == scene.prompt
    assert run.snapshot["request_prompt"] == "@Image 1 — Max\n\n" + scene.prompt
    assert await db_session.scalar(select(Generation)) is None
    await feed(user=123, callback=f"d:confirm:{run.id}")
    await db_session.refresh(run)
    assert run.status == "quoted"
    await feed(user=999, callback=f"d:confirm:{run.id}")
    await feed(user=999, callback=f"d:confirm:{run.id}")
    await db_session.refresh(run)
    assert run.status == "queued"
    assert (await claim(db_session)).id == run.id
    assert await claim(db_session) is None
    assert await db_session.scalar(select(Generation)) is None
    assert await db_session.scalar(select(ApiKey).where(ApiKey.id == run.api_key_id)) is not None
    await upstream.aclose()


async def test_actual_native_image_run_bills_once_and_saves_generated_reference(db_session, monkeypatch, tmp_path):
    import base64
    import io
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import httpx
    from PIL import Image

    from app.accounts.models import ApiKey
    from app.dashboard.playground import _estimate
    from app.generations.models import Generation
    from app.infrastructure.config import get_settings
    from app.infrastructure.retry import utc_now
    from app.telegram.director import build_body
    from app.telegram.director_worker import claim, process_claimed, recover_and_deliver
    from app.telegram.models import DirectorAsset, DirectorRun, DirectorScene
    from tests.test_native_inference import setup

    buffer = io.BytesIO()
    Image.new("RGB", (1024, 1024), "red").save(buffer, format="PNG")
    content = buffer.getvalue()
    calls = []

    def upstream_handler(request):
        calls.append(request)
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(content).decode()}]})

    owner, _, upstream = await setup(
        db_session,
        monkeypatch,
        upstream_handler,
        model="nano-banana-2.1",
        category="image",
        rates=[
            ("default", tier, "generation", Decimal("10"), Decimal(".025") if tier == "4K" else Decimal(".02"))
            for tier in ("1K", "2K", "4K")
        ],
    )
    owner.telegram_id = "999"
    monkeypatch.setattr(get_settings(), "happywan_only_tm_partner_id", owner.id)
    monkeypatch.setattr(get_settings(), "admin_telegram_id", "999")
    monkeypatch.setattr(get_settings(), "media_local_storage_dir", str(tmp_path))
    key = await db_session.scalar(select(ApiKey).where(ApiKey.partner_id == owner.id))
    scene = DirectorScene(
        partner_id=owner.id,
        telegram_id="999",
        name="Max",
        kind="image",
        prompt="A red square",
        refs=[],
        settings={"resolution": "1K", "aspect_ratio": "1:1"},
    )
    db_session.add(scene)
    await db_session.flush()
    protocol, body = build_body(scene.kind, scene.prompt, scene.settings, scene.refs, {})
    estimate = Decimal(await _estimate(db_session, owner, SimpleNamespace(protocol=protocol, body=body)))
    run = DirectorRun(
        partner_id=owner.id,
        telegram_id="999",
        scene_id=scene.id,
        api_key_id=key.id,
        estimate_rub=estimate,
        expires_at=utc_now() + timedelta(minutes=5),
        status="queued",
        snapshot={
            "name": scene.name,
            "kind": scene.kind,
            "prompt": scene.prompt,
            "refs": [],
            "settings": scene.settings,
            "revision": scene.revision,
        },
    )
    db_session.add(run)
    await db_session.commit()

    @asynccontextmanager
    async def session():
        yield db_session

    monkeypatch.setattr("app.telegram.director_worker.SessionLocal", session)
    bot = AsyncMock()
    bot.send_document.return_value = SimpleNamespace(
        document=SimpleNamespace(file_id="generated-file", file_size=len(content))
    )
    rid = (await claim(db_session)).id
    await process_claimed(bot, rid)
    gen = await db_session.scalar(select(Generation))
    assert gen and gen.status == "completed" and gen.actual_charge_rub == Decimal("10")
    assert len(calls) == 1
    await recover_and_deliver(bot)
    asset = await db_session.scalar(select(DirectorAsset))
    assert asset and asset.name == "Max" and asset.file_id == "generated-file" and asset.source_generation_id == gen.id
    await process_claimed(bot, rid)
    await recover_and_deliver(bot)
    assert len(calls) == 1 and bot.send_document.await_count == 1
    await db_session.refresh(owner)
    assert owner.balance_rub == Decimal("999990")
    await upstream.aclose()


@pytest.mark.parametrize("pad_case", ["legacy", "pad", "failure"])
async def test_video_worker_stages_ordered_private_refs_and_admits_native_debit_once(db_session, monkeypatch, pad_case):
    import io
    import wave
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from PIL import Image

    from app.accounts.models import ApiKey
    from app.dashboard.playground import _estimate
    from app.generations.models import Generation
    from app.infrastructure.config import get_settings
    from app.infrastructure.retry import utc_now
    from app.media.models import PlaygroundUpload
    from app.telegram.director import build_body
    from app.telegram.director_worker import claim, process_claimed
    from app.telegram.models import DirectorAsset, DirectorRun, DirectorScene
    from tests.test_native_inference import setup

    def upstream_forbidden(_):
        raise AssertionError("Native video admission must enqueue, not call external service")

    owner, _, upstream = await setup(
        db_session,
        monkeypatch,
        upstream_forbidden,
        model="happywan",
        category="video",
        rates=[("default", "720p", "second", Decimal("10"), Decimal(".058"))],
    )
    owner.telegram_id = "999"
    settings = get_settings()
    monkeypatch.setattr(settings, "admin_telegram_id", "999")
    monkeypatch.setattr(settings, "happywan_only_tm_partner_id", owner.id)
    monkeypatch.setattr(settings, "public_api_base_url", "https://example.org")
    key = await db_session.scalar(select(ApiKey).where(ApiKey.partner_id == owner.id))
    pic = io.BytesIO()
    Image.new("RGB", (64, 64), "red").save(pic, format="PNG")
    audio = io.BytesIO()
    with wave.open(audio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0" * (64000 if pad_case == "legacy" else 32000))
    assets = [
        DirectorAsset(partner_id=owner.id, telegram_id="999", name="Max", kind="image", file_id="private-max"),
        DirectorAsset(partner_id=owner.id, telegram_id="999", name="Dialogue", kind="audio", file_id="private-audio"),
    ]
    db_session.add_all(assets)
    await db_session.flush()
    refs = [{"id": a.id, "kind": a.kind, "name": a.name} for a in assets]
    scene = DirectorScene(
        partner_id=owner.id,
        telegram_id="999",
        name="Scene",
        kind="video",
        prompt="@Image 1 @Audio 1",
        settings={"resolution": "720p", "duration": 8, "aspect_ratio": "16:9"},
        refs=refs,
    )
    db_session.add(scene)
    await db_session.flush()
    protocol, body = build_body(
        scene.kind, scene.prompt, scene.settings, refs, {r["id"]: "https://example.invalid/" + r["id"] for r in refs}
    )
    amount = Decimal(await _estimate(db_session, owner, SimpleNamespace(protocol=protocol, body=body)))
    run = DirectorRun(
        partner_id=owner.id,
        telegram_id="999",
        scene_id=scene.id,
        api_key_id=key.id,
        estimate_rub=amount,
        expires_at=utc_now() + timedelta(minutes=5),
        status="queued",
        snapshot={
            "name": scene.name,
            "kind": scene.kind,
            "prompt": scene.prompt,
            "request_prompt": "@Image 1 — Max\n@Audio 1 — Dialogue\n\n" + scene.prompt,
            "audio_pad": pad_case != "legacy",
            "settings": scene.settings,
            "refs": refs,
            "revision": 0,
        },
    )
    db_session.add(run)
    await db_session.commit()

    @asynccontextmanager
    async def session():
        yield db_session

    monkeypatch.setattr("app.telegram.director_worker.SessionLocal", session)
    bot = AsyncMock()

    async def download(file_id, destination, **kwargs):
        destination.write({"private-max": pic.getvalue(), "private-audio": audio.getvalue()}[file_id])

    bot.download.side_effect = download
    padded = io.BytesIO()
    with wave.open(padded, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0" * 76800)
    original_audio = audio.getvalue()
    from media_probe.measurement import ProbeError

    async def pad(data, *, socket_path):
        assert data == original_audio and socket_path == "/mock/probe.sock"
        if pad_case == "failure":
            raise ProbeError("invalid_media")
        return padded.getvalue()

    probe = AsyncMock(side_effect=pad)
    monkeypatch.setattr("app.telegram.director_worker.pad_audio_bytes", probe)
    monkeypatch.setattr(settings, "media_probe_socket", "/mock/probe.sock")
    rid = (await claim(db_session)).id
    await process_claimed(bot, rid)
    gen = await db_session.scalar(select(Generation))
    if pad_case == "failure":
        assert gen is None and run.status == "failed"
        assert probe.await_count == 1
        assert "Списания нет" in bot.send_message.call_args.args[1]
        await upstream.aclose()
        return
    assert probe.await_count == int(pad_case == "pad")
    assert gen is not None and gen.status == "queued" and gen.actual_charge_rub is None
    assert gen.model_slug == "happywan"
    assert gen.request_payload["native_body"]["prompt"] == "@Image 1 — Max\n@Audio 1 — Dialogue\n\n@Image 1 @Audio 1"
    assert gen.request_payload["native_body"]["reference_images"][0]["url"].startswith("https://example.org")
    assert gen.request_payload["native_body"]["reference_audios"][0]["url"].startswith("https://example.org")
    assert "private-max" not in str(gen.request_payload) and "private-audio" not in str(gen.request_payload)
    uploads = (await db_session.scalars(select(PlaygroundUpload))).all()
    assert len(uploads) == 2 and all(u.partner_id == owner.id for u in uploads)
    audio_upload = next(u for u in uploads if u.content_type == "audio/wav")
    await db_session.refresh(audio_upload, ["content"])
    assert audio_upload.content == (padded.getvalue() if pad_case == "pad" else original_audio)
    assert audio.getvalue() == original_audio
    assert bot.download.await_count == 2
    await process_claimed(bot, rid)
    assert len((await db_session.scalars(select(Generation))).all()) == 1 and bot.download.await_count == 2
    await upstream.aclose()


def test_director_migration_upgrade_downgrade():
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect, text

    path = Path(__file__).parents[1] / "alembic/versions/20261225_director.py"
    spec = importlib.util.spec_from_file_location("director_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE partners (id VARCHAR(36) PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
            assert set(inspect(conn).get_table_names()) == {
                "partners",
                "director_assets",
                "director_scenes",
                "director_runs",
            }
            module.downgrade()
            assert inspect(conn).get_table_names() == ["partners"]


async def test_batch_naming_and_replace_keep_slot_in_real_bot(cabinet, db_session):  # noqa: F811
    from app.accounts.models import Partner
    from app.telegram.models import DirectorAsset, DirectorScene

    owner = Partner(telegram_id="999", company_name="Test", project_name="Test", balance_rub=100)
    db_session.add(owner)
    await db_session.commit()
    feed, _ = cabinet
    await feed(user=999, callback="d:upload:lib")
    for number in (1, 2):
        await feed(
            user=999,
            document={
                "file_id": f"tg-photo-{number}",
                "file_unique_id": f"unique-{number}",
                "file_name": f"photo{number}.png",
                "mime_type": "image/png",
                "file_size": 128,
            },
        )
    await feed(user=999, text="Max")
    await feed(user=999, text="Lera")
    assets = (await db_session.scalars(select(DirectorAsset).order_by(DirectorAsset.name))).all()
    assert [a.name for a in assets] == ["Lera", "Max"]
    await feed(user=999, callback="d:new:video")
    await feed(user=999, text="Scene B")
    scene = await db_session.scalar(select(DirectorScene))
    await feed(user=999, callback=f"d:add:{scene.id}:{assets[1].id}")
    await feed(user=999, callback=f"d:add:{scene.id}:{assets[0].id}")
    old_revision = scene.revision
    await feed(user=999, callback=f"d:swap:{scene.id}:{old_revision}:0:{assets[0].id}")
    await db_session.refresh(scene)
    assert scene.refs[0]["id"] == assets[0].id and len(scene.refs) == 2
    # A stale callback cannot swap the slot again.
    await feed(user=999, callback=f"d:swap:{scene.id}:{old_revision}:0:{assets[1].id}")
    await db_session.refresh(scene)
    assert scene.refs[0]["id"] == assets[0].id
    await feed(user=999, callback=f"d:copy:{scene.id}")
    copies = (await db_session.scalars(select(DirectorScene))).all()
    assert len(copies) == 2 and copies[0].refs == copies[1].refs


def test_photo_edit_contract_preserves_reference_order():
    from app.telegram.director import build_body

    refs = [{"id": "max", "kind": "image", "name": "Max"}, {"id": "lera", "kind": "image", "name": "Lera"}]
    p, b = build_body(
        "image",
        "Draw a turnaround",
        {"resolution": "2K", "aspect_ratio": "16:9"},
        refs,
        {"max": "https://example.org/max", "lera": "https://example.org/lera"},
    )
    assert p == "images/edits"
    assert b["images"] == [{"image_url": "https://example.org/max"}, {"image_url": "https://example.org/lera"}]


async def test_clear_audio_only_keeps_library_and_other_slots(cabinet, db_session):  # noqa: F811
    from app.accounts.models import Partner
    from app.telegram.models import DirectorAsset, DirectorScene

    owner = Partner(telegram_id="999", company_name="Test", project_name="Test")
    db_session.add(owner)
    await db_session.flush()
    assets = [
        DirectorAsset(partner_id=owner.id, telegram_id="999", name=name, kind=kind, file_id=f"tg-{i}")
        for i, (name, kind) in enumerate([("Max", "image"), ("Max", "audio"), ("clip", "video"), ("Lera", "audio")])
    ]
    db_session.add_all(assets)
    await db_session.flush()
    refs = [{"id": a.id, "kind": a.kind, "name": a.name} for a in assets]
    scene = DirectorScene(
        partner_id=owner.id, telegram_id="999", name="Scene", kind="video",
        settings={"resolution": "720p", "aspect_ratio": "16:9", "duration": 8},
        refs=refs, prompt="Scene prompt", revision=7
    )
    db_session.add(scene)
    await db_session.commit()
    feed, _ = cabinet
    messages = await feed(user=999, callback=f"d:scene:{scene.id}")
    assert any("Очистить аудиорефы" in str(m) for m in messages)
    await feed(user=999, callback=f"d:clearaudio:{scene.id}:7")
    await db_session.refresh(scene)
    assert scene.refs == [refs[0], refs[2]]
    assert scene.revision == 8 and scene.prompt == "Scene prompt"
    assert len((await db_session.scalars(select(DirectorAsset))).all()) == 4
    await feed(user=999, callback=f"d:add:{scene.id}:{assets[1].id}")
    await feed(user=999, callback=f"d:clearaudio:{scene.id}:7")
    await db_session.refresh(scene)
    assert scene.refs == [refs[0], refs[2], refs[1]]
    assert scene.revision == 9


def test_request_prompt_matches_provider_arrays_and_preserves_input():
    from app.telegram.director import request_prompt

    refs = [
        {"id": "i1", "kind": "image", "name": "Max"},
        {"id": "a1", "kind": "audio", "name": "gena"},
        {"id": "v1", "kind": "video", "name": "clip"},
        {"id": "i2", "kind": "image", "name": "gena"},
        {"id": "a2", "kind": "audio", "name": "max"},
        {"id": "i3", "kind": "image", "name": "parking"},
        {"id": "i4", "kind": "image", "name": "lera"},
        {"id": "a3", "kind": "audio", "name": "lera"},
    ]
    text = "Макс выходит на улицу.\n@Image 1"
    expected = (
        "@Image 1 — Max\n@Image 2 — gena\n@Image 3 — parking\n@Image 4 — lera\n"
        "@Video 1 — clip\n@Audio 1 — gena\n@Audio 2 — max\n@Audio 3 — lera\n\n" + text
    )
    assert request_prompt("video", text, refs) == expected
    assert request_prompt("video", expected, refs) == expected
    assert request_prompt("video", text, []) == text
    assert request_prompt("video", "", refs) == ""
    assert request_prompt("image", text, refs) == text
    assert "@Audio" not in request_prompt("video", text, [r for r in refs if r["kind"] != "audio"])


async def test_long_prompt_with_legend_refuses_quote_without_truncating(cabinet, db_session, monkeypatch):  # noqa: F811
    from app.telegram.models import DirectorAsset, DirectorRun, DirectorScene
    from tests.test_native_inference import setup

    owner, _, upstream = await setup(
        db_session, monkeypatch, lambda _: None, model="happywan", category="video",
        rates=[("default", "720p", "second", Decimal("10"), Decimal(".058"))],
    )
    owner.telegram_id = "999"
    asset = DirectorAsset(partner_id=owner.id, telegram_id="999", name="Max", kind="image", file_id="tg-max")
    db_session.add(asset)
    await db_session.flush()
    scene = DirectorScene(
        partner_id=owner.id, telegram_id="999", name="Scene", kind="video",
        settings={"resolution": "720p", "aspect_ratio": "16:9", "duration": 8},
        refs=[{"id": asset.id, "kind": asset.kind, "name": asset.name}], prompt="x" * 20000,
    )
    db_session.add(scene)
    await db_session.commit()
    feed, _ = cabinet
    messages = await feed(user=999, callback=f"d:quote:{scene.id}")
    assert "вместе с метками" in messages[-1].text
    assert await db_session.scalar(select(DirectorRun)) is None
    await db_session.refresh(scene)
    assert scene.prompt == "x" * 20000
    await upstream.aclose()


async def test_video_tail_edit_is_slot_specific_and_invalidates_quote(cabinet, db_session, monkeypatch):  # noqa: F811
    from app.accounts.models import Partner
    from app.infrastructure.config import get_settings
    from app.telegram.models import DirectorAsset, DirectorScene

    monkeypatch.setattr(get_settings(), 'admin_telegram_id', '999')
    from app.telegram import director
    monkeypatch.setattr(director, 'trim_enabled', lambda: True, raising=False)
    p = Partner(telegram_id='999', company_name='Owner', project_name='Project')
    db_session.add(p)
    await db_session.flush()
    asset = DirectorAsset(partner_id=p.id, telegram_id='999', name='Episode', kind='video', file_id='tg-original')
    db_session.add(asset)
    await db_session.flush()
    ref = {'id':asset.id, 'kind':'video', 'name':'Episode'}
    scene = DirectorScene(partner_id=p.id, telegram_id='999', name='Scene', kind='video',
                          refs=[dict(ref),dict(ref)], settings={'duration':8,'resolution':'720p','aspect_ratio':'16:9'})
    db_session.add(scene)
    await db_session.commit()
    sid, rev = scene.id, scene.revision
    feed, _ = cabinet
    await feed(user=999, callback=f'd:trim:{sid}:{rev}:1')
    await feed(user=999, text='14')
    await db_session.refresh(scene)
    assert scene.refs[0] == ref
    assert scene.refs[1] == {**ref,'tail_seconds':14}
    assert scene.revision == rev + 1 and scene.settings['duration'] == 8
    await db_session.refresh(asset)
    assert asset.file_id == 'tg-original'
    # Old callback cannot modify the updated slot.
    await feed(user=999, callback=f'd:trim:{sid}:{rev}:0')
    await feed(user=999, text='12')
    await db_session.refresh(scene)
    assert scene.refs[0] == ref


async def test_materialize_distinct_video_tails_and_never_falls_back(db_session, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import pytest

    from app.accounts.models import Partner
    from app.infrastructure.config import get_settings
    from app.media.models import PlaygroundUpload
    from app.telegram.director import build_body, reference_key
    from app.telegram.director_worker import materialize
    from app.telegram.models import DirectorAsset
    from media_probe.measurement import ProbeError

    owner = Partner(telegram_id="999", company_name="Owner", project_name="Test")
    db_session.add(owner)
    await db_session.flush()
    asset = DirectorAsset(partner_id=owner.id, telegram_id="999", name="episode", kind="video", file_id="private-video")
    db_session.add(asset)
    await db_session.commit()
    original = b"\x00\x00\x00\x20ftypisomoriginal"
    cropped = b"\x00\x00\x00\x20ftypisomcropped"
    ref = {"id": asset.id, "kind": "video", "name": "episode"}
    tail = {**ref, "tail_seconds": 14}
    run = SimpleNamespace(partner_id=owner.id, telegram_id="999", snapshot={"refs": [ref, tail, tail]})
    monkeypatch.setattr(get_settings(), "public_api_base_url", "https://example.org")
    monkeypatch.setattr(get_settings(), "media_probe_socket", "/unused")
    monkeypatch.setattr(get_settings(), "telegram_director_trim_enabled", True)
    cut = AsyncMock(return_value=cropped)
    monkeypatch.setattr("app.telegram.director_worker.trim_bytes", cut)
    bot = AsyncMock()

    async def download(file_id, destination, **kwargs):
        assert file_id == "private-video"
        destination.write(original)

    bot.download.side_effect = download
    urls = await materialize(bot, db_session, run)
    assert urls[reference_key(ref)] != urls[reference_key(tail)]
    cut.assert_awaited_once_with(original, seconds=14, socket_path="/unused")
    _, body = build_body("video", "@Video 2", {"resolution": "720p", "aspect_ratio": "16:9", "duration": 8},
                         run.snapshot["refs"], urls)
    assert body["reference_videos"] == [{"url": urls[reference_key(r)]} for r in run.snapshot["refs"]]
    uploads = (await db_session.scalars(select(PlaygroundUpload.content))).all()
    assert set(uploads) == {original, cropped}
    cut.side_effect = ProbeError("unavailable")
    run.snapshot["refs"] = [tail]
    with pytest.raises(ProbeError, match="unavailable"):
        await materialize(bot, db_session, run)
    assert len((await db_session.scalars(select(PlaygroundUpload))).all()) == 2
