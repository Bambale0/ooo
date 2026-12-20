import base64
import io
import json
from decimal import Decimal
from urllib.parse import urlsplit

import httpx
import pytest
from PIL import Image
from sqlalchemy import select

from app.accounts.models import ApiKey, Partner
from app.billing.models import LedgerEntry
from app.catalog.models import Model, PartnerPrice
from app.generations.models import Generation
from app.inference.accounting import token_usage
from app.infrastructure.config import get_settings
from app.infrastructure.security import encrypt_secret, hash_secret
from app.providers.argolink import ArgoLinkAdapter
from app.providers.models import ProviderCredential, ProviderModelCapability


async def test_minimax_native_references_default_tier_and_actual_video_seconds(client, db_session, monkeypatch):
    from app.generations.service import dispatch_generation_to_provider, poll_generation_provider

    submitted = []

    def handler(request):
        if request.method == "POST":
            submitted.append(json.loads(request.content))
            return httpx.Response(202, json={"request_id": "private-minimax-task"})
        return httpx.Response(
            200,
            json={
                "status": "done",
                "model": "minimax-h3",
                "video": {"url": "https://argolink.io/v1/videos/private-minimax-task/content"},
                "usage": {"output_seconds": 4, "reference_video_seconds": 6, "billed_seconds": 10},
            },
        )

    partner, headers, upstream = await setup(
        db_session,
        monkeypatch,
        handler,
        model="minimax-h3",
        category="video",
        rates=[("default", "768p", "second", Decimal(10), Decimal(".044"))],
    )
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        "app.generations.service.get_partner_provider_adapter",
        AsyncMock(return_value=ArgoLinkAdapter(api_key="upstream", client=upstream)),
    )
    body = {
        "model": "minimax-h3",
        "prompt": "Use @Image 1 and @Video 1",
        "duration": 4,
        "reference_images": [{"url": "https://example.org/reference.jpg"}],
        "reference_videos": [{"url": "https://example.org/reference.mp4"}],
        "aspect_ratio": "adaptive",
    }
    response = await client.post("/v1/videos/generations", json=body, headers=headers)
    assert response.status_code == 202
    generation = await db_session.get(Generation, response.json()["request_id"])
    assert generation.resolution == "768p" and generation.partner_price_rub == Decimal(190)
    attempt = await dispatch_generation_to_provider(db_session, generation)
    attempt.next_poll_at = None
    await db_session.commit()
    await poll_generation_provider(db_session, generation)
    assert submitted == [body] and generation.status == "completed"
    assert generation.actual_charge_rub == 100 and generation.actual_provider_cost_usdt == Decimal(".44")
    assert partner.balance_rub == Decimal(999900)
    await upstream.aclose()


@pytest.mark.parametrize(
    "media",
    [
        {"reference_images": [{"url": "https://example.org/photo.jpg"}], "aspect_ratio": "adaptive"},
        {"start_image": {"url": "https://example.org/photo.jpg"}, "aspect_ratio": "16:9"},
        {
            "reference_images": [{"url": "https://example.org/photo.jpg"}],
            "start_image": {"url": "https://example.org/a.jpg"},
        },
    ],
)
async def test_seedance_invalid_reference_combination_does_not_reserve(client, db_session, monkeypatch, media):
    def handler(request):
        raise AssertionError("Invalid request must not reach the provider")

    partner, headers, upstream = await setup(
        db_session,
        monkeypatch,
        handler,
        model="seedance-2.5",
        category="video",
        rates=[("default", "480p", "second", Decimal("20"), Decimal(".078"))],
    )
    response = await client.post(
        "/v1/videos/generations",
        headers=headers,
        json={
            "model": "seedance-2.5",
            "prompt": "Animate",
            "duration": 4,
            "resolution": "480p",
            **media,
        },
    )
    assert response.status_code == 422
    await db_session.refresh(partner)
    assert partner.balance_rub == Decimal("1000000")
    assert (await db_session.execute(select(LedgerEntry))).scalars().all() == []
    assert (await db_session.execute(select(Generation))).scalars().all() == []
    await upstream.aclose()


async def setup(db, monkeypatch, handler, *, model="gpt-5.4", category="llm", rates=None):
    partner = Partner(
        telegram_id="native-1",
        company_name="Test",
        project_name="Test",
        balance_rub=Decimal("1000000"),
        cost_coverage_rub=Decimal("1000000"),
    )
    db.add(partner)
    db.add(Model(slug=model, name=model, modality=category, status="production"))
    await db.flush()
    m = (await db.execute(select(Model).where(Model.slug == model))).scalar_one()
    db.add(ApiKey(partner_id=partner.id, name="test", key_hash=hash_secret("partner-native-key"), key_prefix="test"))
    db.add(
        ProviderCredential(
            provider="argolink",
            label="test",
            partner_id=partner.id,
            key_hash=hash_secret("upstream"),
            key_prefix="upstream",
            encrypted_api_key=encrypt_secret("upstream", get_settings().provider_credentials_master_key),
        )
    )
    if rates is None:
        rates = [
            (k, "default", "million_tokens", Decimal("1000"), Decimal("1"))
            for k in ("input_tokens", "cached_input_tokens", "cache_write_tokens", "output_tokens")
        ]
    for mode, res, unit, price, cost in rates:
        db.add(
            PartnerPrice(
                model_id=m.id, mode=mode, resolution=res, billing_unit=unit, price_rub=price, provider_cost_usdt=cost
            )
        )
    for mode, res, _unit, _price, _cost in rates:
        db.add(ProviderModelCapability(provider="argolink", model_id=m.id, mode=mode, resolution=res, is_active=True))
    await db.commit()
    upstream = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://argolink.io")
    adapter = ArgoLinkAdapter(api_key="upstream", client=upstream)

    async def get_adapter(*a, **kw):
        return adapter

    monkeypatch.setattr("app.inference.router.get_partner_provider_adapter", get_adapter)
    headers = {"Authorization": "Bearer partner-native-key", "Idempotency-Key": "test-native-key"}
    return partner, headers, upstream


async def test_native_actual_usage_and_duplicate_never_resubmits(client, db_session, monkeypatch):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "private-provider-id",
                "output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}],
                "usage": {"input_tokens": 10, "output_tokens": 20, "cost": 44},
                "provider": "secret",
            },
        )

    partner, headers, upstream = await setup(db_session, monkeypatch, handler)
    body = {
        "model": "gpt-5.4",
        "input": "Hello",
        "max_output_tokens": 128,
        "tools": [{"type": "function", "name": "foo", "parameters": {"type": "object"}}],
    }
    response = await client.post("/v1/responses", json=body, headers=headers)
    assert response.status_code == 200
    assert calls == [body]
    result = response.json()
    assert result["id"] != "private-provider-id" and "provider" not in result and "cost" not in result["usage"]
    generation = await db_session.get(Generation, result["id"])
    assert generation.actual_charge_rub == Decimal(".03")
    assert generation.provider_cost_usdt_snapshot > generation.actual_provider_cost_usdt
    await db_session.refresh(partner)
    assert partner.balance_rub == Decimal("999999.97")
    again = await client.post("/v1/responses", json=body, headers=headers)
    assert again.status_code == 200 and again.json() == result and len(calls) == 1
    changed = await client.post("/v1/responses", json={**body, "input": "different"}, headers=headers)
    assert changed.status_code == 409 and changed.json()["detail"] == "idempotency_conflict"
    entries = list((await db_session.execute(select(LedgerEntry))).scalars())
    assert len(entries) == 1
    await upstream.aclose()


async def test_grok_local_tool_small_balance_and_separate_reasoning_settle_once(client, db_session, monkeypatch):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "upstream-tool-id",
                "choices": [{"message": {"content": "OK"}}],
                "usage": {
                    "prompt_tokens": 314,
                    "completion_tokens": 11,
                    "total_tokens": 459,
                    "completion_tokens_details": {"reasoning_tokens": 134},
                },
            },
        )

    partner, headers, upstream = await setup(db_session, monkeypatch, handler, model="grok-4.5")
    partner.balance_rub = Decimal("100")
    await db_session.commit()
    body = {
        "model": "grok-4.5",
        "max_tokens": 8192,
        "messages": [{"role": "user", "content": "Search with web_search"}],
        "tools": [{"type": "function", "function": {"name": "web_search", "parameters": {"type": "object"}}}],
    }
    response = await client.post("/v1/chat/completions", json=body, headers=headers)
    assert response.status_code == 200
    assert calls == [body]
    generation = await db_session.get(Generation, response.json()["id"])
    assert generation.actual_charge_rub == Decimal("0.46")
    assert generation.usage_snapshot["output_tokens"] == 145
    assert response.json()["usage"]["completion_tokens"] == 145
    await db_session.refresh(partner)
    assert partner.balance_rub == Decimal("99.54")
    duplicate = await client.post("/v1/chat/completions", json=body, headers=headers)
    assert duplicate.status_code == 200 and duplicate.json() == response.json()
    assert len(calls) == 1
    await db_session.refresh(partner)
    assert partner.balance_rub == Decimal("99.54")
    await upstream.aclose()


@pytest.mark.parametrize("status,held", [(402, False), (429, False), (408, True), (500, True)])
async def test_native_rejections_and_ambiguous_outcomes(client, db_session, monkeypatch, status, held):
    def handler(request):
        return httpx.Response(
            status, json={"error": {"message": "private provider detail"}}, headers={"Retry-After": "7"}
        )

    partner, headers, upstream = await setup(db_session, monkeypatch, handler)
    body = {"model": "gpt-5.4", "input": "Hello", "max_output_tokens": 128}
    result = await client.post("/v1/responses", json=body, headers=headers)
    assert "private provider detail" not in result.text
    await db_session.refresh(partner)
    assert partner.balance_rub == Decimal("1000000")  # Even ambiguous responses have no advance hold
    g = (await db_session.execute(select(Generation))).scalar_one()
    assert g.status == "failed" and g.billing_status == "not_chargeable"
    from app.providers.models import ProviderAttempt

    attempt = await db_session.scalar(select(ProviderAttempt))
    assert attempt.status == ("reconciliation_required" if held else "failed")
    assert attempt.cost_status == ("unknown" if held else "confirmed_free")
    replay = await client.post("/v1/responses", json=body, headers=headers)
    assert replay.status_code == result.status_code and replay.json() == result.json()
    await upstream.aclose()


async def test_sse_usage_split_chunks_and_messages_auth(client, db_session, monkeypatch):
    events = [
        {
            "type": "message_start",
            "message": {
                "id": "private",
                "usage": {
                    "input_tokens": 100,
                    "cache_read_input_tokens": 20,
                    "cache_creation_input_tokens": 30,
                    "output_tokens": 0,
                },
            },
        },
        {"type": "message_delta", "usage": {"output_tokens": 50}},
        {"type": "message_stop"},
    ]
    payload = "".join("event: " + v["type"] + "\ndata: " + json.dumps(v) + "\n\n" for v in events)

    class Chunks(httpx.AsyncByteStream):
        async def __aiter__(self):
            for b in payload.encode():
                yield bytes([b])

    def handler(request):
        return httpx.Response(200, stream=Chunks(), headers={"Content-Type": "text/event-stream"})

    partner, headers, upstream = await setup(db_session, monkeypatch, handler, model="claude-opus-5")
    headers = {"x-api-key": "partner-native-key", "Idempotency-Key": headers["Idempotency-Key"]}
    response = await client.post(
        "/v1/messages",
        headers=headers,
        json={
            "model": "claude-opus-5",
            "messages": [{"role": "user", "content": "Hi"}],
            "max_tokens": 128,
            "stream": True,
        },
    )
    assert response.status_code == 200 and "private" not in response.text
    g = (await db_session.execute(select(Generation))).scalar_one()
    assert g.actual_charge_rub == Decimal(".20") and g.status == "completed"
    assert g.usage_snapshot == {
        "input_tokens": 100,
        "cached_input_tokens": 20,
        "cache_write_tokens": 30,
        "output_tokens": 50,
    }
    await upstream.aclose()


async def test_truncated_stream_retains_only_procurement_obligation(client, db_session, monkeypatch):
    def handler(request):
        return httpx.Response(
            200, content=b'data: {"type":"response.created"}\n\n', headers={"Content-Type": "text/event-stream"}
        )

    partner, headers, upstream = await setup(db_session, monkeypatch, handler)
    result = await client.post(
        "/v1/responses",
        headers=headers,
        json={"model": "gpt-5.4", "input": "hi", "stream": True, "max_output_tokens": 128},
    )
    assert result.status_code == 200
    g = (await db_session.execute(select(Generation))).scalar_one()
    assert g.status == "failed" and g.actual_charge_rub is None
    assert g.billing_status == "not_chargeable" and "stream_interrupted" in result.text
    await upstream.aclose()


@pytest.mark.parametrize("reference_count", [1, 16])
@pytest.mark.parametrize("model", ["gpt-image-2", "gpt-image-2.5-sunburst"])
async def test_image_actual_dimensions_count_and_multipart(client, db_session, monkeypatch, reference_count, model):
    def encoded(w):
        buf = io.BytesIO()
        Image.new("RGB", (w, 1)).save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode()

    def handler(request):
        assert "multipart/form-data; boundary=" in request.headers["Content-Type"]
        assert request.content.count(b'name="image[]"') == reference_count
        assert b'name="mask"' in request.content
        return httpx.Response(200, json={"data": [{"b64_json": encoded(1000)}, {"b64_json": encoded(2048)}]})

    rates = [
        ("default", tier, "generation", Decimal(price), Decimal(".01"))
        for tier, price in [("1K", "10"), ("2K", "20"), ("4K", "30")]
    ]
    partner, headers, upstream = await setup(
        db_session, monkeypatch, handler, model=model, category="image", rates=rates
    )
    r = await client.post(
        "/v1/images/edits",
        headers=headers,
        data={"model": model, "prompt": "edit", "n": "2"},
        files=[("image[]", (f"x{i}.png", b"input-image", "image/png")) for i in range(reference_count)]
        + [("mask", ("mask.png", b"input-mask", "image/png"))],
    )
    assert r.status_code == 200
    g = (await db_session.execute(select(Generation))).scalar_one()
    assert g.partner_price_rub == Decimal("60") and g.actual_charge_rub == Decimal("30")
    assert g.usage_snapshot == {"1K": 1, "2K": 1}
    assert "input-image" not in json.dumps(g.request_payload)
    assert "b64_json" not in json.dumps(g.request_payload)
    await upstream.aclose()


@pytest.mark.parametrize("multipart", [False, True])
async def test_nano_pro_fourteen_references_and_4k_settle_once(client, db_session, monkeypatch, multipart):
    image = io.BytesIO()
    Image.new("RGB", (4096, 1)).save(image, format="JPEG")
    output = base64.b64encode(image.getvalue()).decode()
    submitted = []

    def handler(request):
        submitted.append(request.content)
        if multipart:
            assert request.content.count(b'name="image[]"') == 14
            assert b'name="resolution"\r\n\r\n4k' in request.content
            assert b'name="aspect_ratio"\r\n\r\n21:9' in request.content
        else:
            assert json.loads(request.content) == body
        return httpx.Response(200, json={"data": [{"b64_json": output}]})

    rates = [("default", tier, "generation", Decimal("10"), Decimal(".03")) for tier in ("1K", "2K", "4K")]
    partner, headers, upstream = await setup(
        db_session, monkeypatch, handler, model="nano-banana-pro", category="image", rates=rates
    )
    body = {
        "model": "nano-banana-pro",
        "prompt": "Combine the objects",
        "resolution": "4k",
        "aspect_ratio": "21:9",
        "n": 1,
        "response_format": "b64_json",
    }
    if multipart:
        payload = {
            "data": body,
            "files": [("image[]", (f"ref-{i}.jpg", b"reference-image", "image/jpeg")) for i in range(14)],
        }
    else:
        body["images"] = [{"image_url": f"https://example.org/ref-{i}.jpg"} for i in range(14)]
        payload = {"json": body}
    response = await client.post("/v1/images/edits", headers=headers, **payload)
    assert response.status_code == 200
    generation = (await db_session.execute(select(Generation))).scalar_one()
    assert (generation.status, generation.usage_snapshot, generation.actual_charge_rub) == (
        "completed",
        {"4K": 1},
        Decimal("10.00"),
    )
    duplicate = await client.post("/v1/images/edits", headers=headers, **payload)
    assert duplicate.status_code == 200 and duplicate.json() == response.json() and len(submitted) == 1
    await upstream.aclose()


@pytest.mark.parametrize("multipart", [False, True])
async def test_nano_pro_fifteenth_reference_fails_before_reservation(client, db_session, monkeypatch, multipart):
    def handler(request):
        raise AssertionError("Invalid references must not reach the provider")

    partner, headers, upstream = await setup(
        db_session, monkeypatch, handler, model="nano-banana-pro", category="image", rates=[]
    )
    body = {"model": "nano-banana-pro", "prompt": "Combine the objects"}
    if multipart:
        payload = {
            "data": body,
            "files": [("image[]", (f"ref-{i}.jpg", b"reference-image", "image/jpeg")) for i in range(15)],
        }
    else:
        payload = {"json": {**body, "images": [{"image_url": "https://example.org/ref.jpg"}] * 15}}
    response = await client.post("/v1/images/edits", headers=headers, **payload)
    assert response.status_code == 422
    await db_session.refresh(partner)
    assert partner.balance_rub == Decimal("1000000")
    assert (await db_session.execute(select(Generation))).scalars().all() == []
    assert (await db_session.execute(select(LedgerEntry))).scalars().all() == []
    await upstream.aclose()


async def test_native_video_reserves_references_and_preserves_controls(client, db_session, monkeypatch):
    rates = [("default", "480p", "second", Decimal("20"), Decimal(".078"))]
    partner, headers, upstream = await setup(
        db_session, monkeypatch, lambda r: None, model="seedance-2.5", category="video", rates=rates
    )
    body = {
        "model": "seedance-2.5",
        "prompt": "edit this clip",
        "resolution": "480p",
        "omni_reference_task_type": "edit",
        "reference_videos": [{"url": "https://public.example/clip.mp4"}],
    }
    r = await client.post("/v1/videos/generations", headers=headers, json=body)
    assert r.status_code == 202
    g = await db_session.get(Generation, r.json()["request_id"])
    assert g.request_payload["native_body"] == body and g.request_payload["reserved_units"] == {"seconds": 60}
    assert g.partner_price_rub == Decimal("1200")
    r2 = await client.post("/v1/videos/generations", headers=headers, json=body)
    assert r2.json() == r.json()
    from app.inference.accounting import settle_actual

    await settle_actual(db_session, g, {"seconds": 9})
    await settle_actual(db_session, g, {"seconds": 9})
    assert g.actual_charge_rub == Decimal("180")
    entries = list((await db_session.execute(select(LedgerEntry))).scalars())
    assert len(entries) == 1
    await upstream.aclose()


async def test_seedance_draft_completion_resolves_private_provider_task_and_pins_credential(
    client, db_session, monkeypatch
):
    from unittest.mock import AsyncMock

    from app.generations.service import dispatch_generation_to_provider, poll_generation_provider

    submitted = []

    def handler(request):
        if request.method == "POST":
            submitted.append(json.loads(request.content))
            task_id = "private-draft-task" if len(submitted) == 1 else "private-full-task"
            return httpx.Response(202, json={"request_id": task_id})
        task_id = request.url.path.rsplit("/", 1)[-1]
        duration = 7
        return httpx.Response(
            200,
            json={
                "request_id": task_id,
                "model": "seedance-2.5",
                "status": "done",
                "usage": {
                    "output_seconds": duration,
                    "reference_video_seconds": 0,
                    "billed_seconds": duration,
                },
            },
        )

    partner, headers, upstream = await setup(
        db_session,
        monkeypatch,
        handler,
        model="seedance-2.5",
        category="video",
        rates=[
            ("default", "480p", "second", Decimal("20"), Decimal(".0874")),
            ("default", "1080p", "second", Decimal("80"), Decimal(".483")),
        ],
    )
    adapter = ArgoLinkAdapter(api_key="upstream", client=upstream)
    monkeypatch.setattr(
        "app.generations.service.get_partner_provider_adapter",
        AsyncMock(return_value=adapter),
    )
    try:
        preview_body = {
            "model": "seedance-2.5",
            "prompt": "Preview this shot",
            "duration": 7,
            "draft": True,
        }
        preview = await client.post("/v1/videos/generations", headers=headers, json=preview_body)
        assert preview.status_code == 202, preview.text
        preview_generation = await db_session.get(Generation, preview.json()["request_id"])
        preview_attempt = await dispatch_generation_to_provider(db_session, preview_generation)
        preview_attempt.next_poll_at = None
        await db_session.commit()
        await poll_generation_provider(db_session, preview_generation)
        assert preview_generation.status == "completed"

        completion_body = {
            "model": "seedance-2.5",
            "draft_task": {"id": preview_generation.id},
        }
        completion = await client.post(
            "/v1/videos/generations",
            headers={**headers, "Idempotency-Key": "draft-completion-key"},
            json=completion_body,
        )
        assert completion.status_code == 202, completion.text
        full = await db_session.get(Generation, completion.json()["request_id"])
        assert full.resolution == "1080p" and full.duration_seconds == 7
        assert full.request_payload["native_body"] == completion_body
        assert full.request_payload["effective_native_body"] == {
            "model": "seedance-2.5",
            "draft_task": {"id": "private-draft-task"},
        }
        assert full.request_payload["draft_source_credential_id"] == preview_attempt.credential_id

        await dispatch_generation_to_provider(db_session, full)
        assert submitted == [preview_body, full.request_payload["effective_native_body"]]
    finally:
        await upstream.aclose()


async def test_kling_preview_draft_is_inherited_private_and_single_use(
    client, db_session, monkeypatch
):
    from unittest.mock import AsyncMock

    from app.generations.service import dispatch_generation_to_provider, poll_generation_provider

    monkeypatch.setattr(get_settings(), "kling_45_draft_conversion_enabled", True)
    submitted = []

    def handler(request):
        if request.method == "POST":
            submitted.append(json.loads(request.content))
            task_id = "private-draft-task" if len(submitted) == 1 else "private-full-task"
            return httpx.Response(202, json={"request_id": task_id})
        task_id = request.url.path.rsplit("/", 1)[-1]
        duration = 43
        return httpx.Response(
            200,
            json={
                "request_id": task_id,
                "model": "kling-4.5-preview",
                "status": "done",
                "usage": {
                    "output_seconds": duration,
                    "reference_video_seconds": 0,
                    "billed_seconds": duration,
                },
            },
        )

    partner, headers, upstream = await setup(
        db_session,
        monkeypatch,
        handler,
        model="kling-4.5-preview",
        category="video",
        rates=[
            ("default", "480p", "second", Decimal("20"), Decimal(".0392")),
            ("default", "1080p", "second", Decimal("80"), Decimal(".1576")),
        ],
    )
    adapter = ArgoLinkAdapter(api_key="upstream", client=upstream)
    monkeypatch.setattr(
        "app.generations.service.get_partner_provider_adapter",
        AsyncMock(return_value=adapter),
    )
    try:
        preview_body = {
            "model": "kling-4.5-preview",
            "prompt": "Preview this shot",
            "seconds": 43,
            "draft": True,
        }
        preview = await client.post("/v1/videos/generations", headers=headers, json=preview_body)
        assert preview.status_code == 202, preview.text
        preview_generation = await db_session.get(Generation, preview.json()["request_id"])
        preview_attempt = await dispatch_generation_to_provider(db_session, preview_generation)
        preview_attempt.next_poll_at = None
        await db_session.commit()
        await poll_generation_provider(db_session, preview_generation)
        assert preview_generation.status == "completed"

        completion_body = {
            "model": "kling-4.5-preview",
            "draft_task": {"id": preview_generation.id},
        }
        completion = await client.post(
            "/v1/videos/generations",
            headers={**headers, "Idempotency-Key": "draft-completion-key"},
            json=completion_body,
        )
        assert completion.status_code == 202, completion.text
        full = await db_session.get(Generation, completion.json()["request_id"])
        assert full.resolution == "1080p" and full.duration_seconds == 43
        assert full.request_payload["native_body"] == completion_body
        assert full.request_payload["effective_native_body"] == {
            "model": "kling-4.5-preview",
            "draft_task": {"id": "private-draft-task"},
        }
        assert full.request_payload["draft_source_credential_id"] == preview_attempt.credential_id

        replay = await client.post(
            "/v1/videos/generations",
            headers={**headers, "Idempotency-Key": "draft-completion-key"},
            json=completion_body,
        )
        assert replay.json()["request_id"] == full.id
        repeated = await client.post(
            "/v1/videos/generations",
            headers={**headers, "Idempotency-Key": "different-completion-key"},
            json=completion_body,
        )
        assert repeated.status_code == 409, repeated.text
        await db_session.refresh(full)
        original = await db_session.get(ProviderCredential, full.request_payload["draft_source_credential_id"])
        alternate = ProviderCredential(
            provider="argolink", partner_id=full.partner_id, label="replacement",
            key_hash=hash_secret("replacement"), key_prefix="replacement",
            encrypted_api_key=encrypt_secret("replacement", get_settings().provider_credentials_master_key),
        )
        db_session.add(alternate)
        await db_session.commit()
        calls = []

        async def adapter_for_credential(*args, credential_id=None):
            calls.append(credential_id)
            assert credential_id != alternate.id
            return adapter

        monkeypatch.setattr("app.generations.service.get_partner_provider_adapter", adapter_for_credential)
        await dispatch_generation_to_provider(db_session, full)
        assert calls == [original.id]
        assert submitted == [preview_body, full.request_payload["effective_native_body"]]
    finally:
        await upstream.aclose()


@pytest.mark.parametrize("media_field", ["reference_audios", "reference_videos"])
async def test_edit_extra_media_rejected_before_money_or_job(client, db_session, monkeypatch, media_field):
    def forbidden(request):
        raise AssertionError("Invalid edit must not contact the provider")

    partner, headers, upstream = await setup(
        db_session,
        monkeypatch,
        forbidden,
        model="seedance-2.5",
        category="video",
        rates=[("default", "480p", "second", Decimal("20"), Decimal(".078"))],
    )
    body = {
        "model": "seedance-2.5",
        "prompt": "Make the colors warmer",
        "resolution": "480p",
        "omni_reference_task_type": "edit",
        "reference_videos": [{"url": "https://public.example/clip.mp4"}],
    }
    if media_field == "reference_videos":
        body[media_field] *= 2
    else:
        body[media_field] = [{"url": "https://public.example/extra-media"}]
    try:
        result = await client.post("/v1/videos/generations", headers=headers, json=body)
        assert result.status_code == 422
        assert result.json()["detail"] == "invalid_request_contract"
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("1000000")
        assert list((await db_session.scalars(select(Generation))).all()) == []
        assert list((await db_session.scalars(select(LedgerEntry))).all()) == []
    finally:
        await upstream.aclose()


@pytest.mark.parametrize(
    "media",
    [
        {"reference_images": [{"url": "https://example.org/photo.jpg"}], "aspect_ratio": "9:16"},
        {"image_urls": ["https://example.org/photo.jpg"]},
        {"input_references": [{"type": "image_url", "image_url": {"url": "https://example.org/photo.jpg"}}]},
        {"start_image": {"url": "https://example.org/photo.jpg"}, "aspect_ratio": "adaptive"},
    ],
)
async def test_seedance_reference_queue_content_and_settlement_are_idempotent(client, db_session, monkeypatch, media):
    from unittest.mock import AsyncMock

    from app.generations.service import dispatch_generation_to_provider, poll_generation_provider

    submitted = []

    def handler(request):
        if request.method == "POST":
            submitted.append(json.loads(request.content))
            return httpx.Response(202, json={"request_id": "private-reference-job"})
        if request.url.path.endswith("/content"):
            assert request.headers["Range"] == "bytes=0-1023"
            return httpx.Response(206, content=b"video-fixture", headers={"content-type": "video/mp4"})
        return httpx.Response(
            200,
            json={
                "status": "done",
                "model": "seedance-2.5",
                "usage": {"billed_seconds": 4, "output_seconds": 4, "reference_video_seconds": 0},
            },
        )

    partner, headers, upstream = await setup(
        db_session,
        monkeypatch,
        handler,
        model="seedance-2.5",
        category="video",
        rates=[("default", "480p", "second", Decimal("20"), Decimal(".078"))],
    )
    adapter = ArgoLinkAdapter(api_key="upstream", client=upstream)
    for target in ("app.generations.service", "app.media.router"):
        monkeypatch.setattr(target + ".get_partner_provider_adapter", AsyncMock(return_value=adapter))
    body = {"model": "seedance-2.5", "prompt": "Animate the poster", "duration": 4, "resolution": "480p", **media}
    client_request_id = "8223eceb-447e-42a1-b9d3-3722293e9df9"
    headers = {**headers, "Idempotency-Key": f"generation:{client_request_id}:provider:0"}
    response = await client.post("/v1/videos/generations", headers=headers, json=body)
    assert response.status_code == 202
    assert response.json()["client_request_id"] == client_request_id
    identity = response.json()["request_id"]
    generation = await db_session.get(Generation, identity)
    assert generation.request_payload["client_request_id"] == client_request_id
    assert generation.partner_price_rub == Decimal("80")  # image references add no video seconds
    attempt = await dispatch_generation_to_provider(db_session, generation)
    await db_session.commit()
    await dispatch_generation_to_provider(db_session, generation)
    attempt.next_poll_at = None
    await db_session.commit()
    await poll_generation_provider(db_session, generation)
    await db_session.commit()
    await poll_generation_provider(db_session, generation)
    duplicate = await client.post("/v1/videos/generations", headers=headers, json=body)
    assert duplicate.json()["request_id"] == identity and submitted == [body]
    conflict = await client.post(
        "/v1/videos/generations",
        headers={**headers, "X-Client-Request-Id": "different-client-request-id"},
        json=body,
    )
    assert conflict.status_code == 409 and conflict.json()["detail"] == "idempotency_conflict"
    await db_session.refresh(generation)
    await db_session.refresh(partner)
    assert generation.actual_charge_rub == Decimal("80")
    assert generation.actual_provider_cost_usdt == Decimal(".312")
    assert partner.balance_rub == Decimal("999920")
    status = await client.get(f"/v1/videos/{identity}", headers=headers)
    assert status.json()["status"] == "done" and "private-reference-job" not in status.text
    assert status.json()["client_request_id"] == client_request_id
    durable = await client.get(f"/api/v1/generations/{identity}", headers=headers)
    assert durable.status_code == 200 and durable.json()["client_request_id"] == client_request_id
    by_client_id = await client.get(f"/api/v1/generations/by-client-request-id/{client_request_id}", headers=headers)
    assert by_client_id.status_code == 200 and by_client_id.json()["id"] == identity
    video = status.json()["video"]
    assert video["authenticated_url"] == f"http://localhost:8000/v1/videos/{identity}/content"
    assert f"/api/v1/media/results/{identity}/" in video["url"]
    shared = await client.get(urlsplit(video["url"]).path, headers={"Range": "bytes=0-1023"})
    assert shared.status_code == 206 and shared.content == b"video-fixture"
    content = await client.get(f"/v1/videos/{identity}/content", headers={**headers, "Range": "bytes=0-1023"})
    assert content.status_code == 206 and content.content == b"video-fixture"
    await upstream.aclose()


def test_token_usage_rejects_negative_and_inconsistent_cache():
    with pytest.raises(ValueError):
        token_usage("responses", {"input_tokens": 1, "output_tokens": -1})
    with pytest.raises(ValueError):
        token_usage("responses", {"input_tokens": 1, "output_tokens": 1, "input_tokens_details": {"cached_tokens": 2}})


def test_one_hour_cache_is_not_billed_as_five_minute_cache():
    units = token_usage(
        "messages",
        {
            "input_tokens": 2,
            "output_tokens": 5,
            "cache_read_input_tokens": 3,
            "cache_creation_input_tokens": 100,
            "cache_creation": {"ephemeral_1h_input_tokens": 40, "ephemeral_5m_input_tokens": 60},
        },
    )
    assert units == {
        "input_tokens": 2,
        "output_tokens": 5,
        "cached_input_tokens": 3,
        "cache_write_tokens": 60,
        "cache_write_1h_tokens": 40,
    }


async def test_attached_video_can_later_settle_missing_usage_without_replaying_job(
    client, db_session, monkeypatch, admin_headers
):
    from app.providers.models import ProviderAttempt

    rates = [("default", "480p", "second", Decimal("20"), Decimal(".078"))]
    _, headers, upstream = await setup(
        db_session, monkeypatch, lambda r: None, model="seedance-2.5", category="video", rates=rates
    )
    response = await client.post(
        "/v1/videos/generations",
        headers=headers,
        json={"model": "seedance-2.5", "prompt": "test", "duration": 4, "resolution": "480p"},
    )
    generation = await db_session.get(Generation, response.json()["request_id"])
    generation.status = "reconciliation_required"
    attempt = ProviderAttempt(generation_id=generation.id, provider="argolink", status="reconciliation_required")
    db_session.add(attempt)
    await db_session.commit()
    url = f"/api/v1/providers/reconciliation/{generation.id}"
    attached = {
        "outcome": "attach_video",
        "provider_task_id": "confirmed-job",
        "reason": "Verified provider task identity",
    }
    assert (await client.post(url, headers=admin_headers, json=attached)).status_code == 200
    generation.status = attempt.status = "reconciliation_required"
    await db_session.commit()
    settled = {"outcome": "completed", "units": {"seconds": 4}, "reason": "Actual billable duration verified"}
    assert (await client.post(url, headers=admin_headers, json=settled)).status_code == 200
    assert (await client.post(url, headers=admin_headers, json=settled)).status_code == 200
    assert (await client.post(url, headers=admin_headers, json=attached)).json()["status"] == "completed"
    assert generation.actual_charge_rub == Decimal("80")
    assert len(generation.request_payload["reconciliation_history"]) == 2
    assert attempt.provider_task_id == "confirmed-job"
    await upstream.aclose()


@pytest.mark.parametrize("disable", [False, True])
async def test_queued_video_cancel_returns_reserves_and_never_submits(
    client, db_session, monkeypatch, admin_headers, disable
):
    rates = [("default", "480p", "second", Decimal("20"), Decimal(".078"))]

    def forbidden(request):
        raise AssertionError("Cancelled work must not reach the provider")

    owner, headers, upstream = await setup(
        db_session, monkeypatch, forbidden, model="seedance-2.5", category="video", rates=rates
    )
    original = owner.balance_rub
    response = await client.post(
        "/v1/videos/generations",
        headers=headers,
        json={"model": "seedance-2.5", "prompt": "test", "duration": 4, "resolution": "480p"},
    )
    generation_id = response.json()["request_id"]
    if disable:
        owner.status = "disabled"
        await db_session.commit()
        result = await client.post(f"/api/v1/generations/{generation_id}/dispatch", headers=admin_headers)
    else:
        url = f"/api/v1/generations/{generation_id}/cancel"
        result = await client.post(url, headers=headers)
        assert (await client.post(url, headers=headers)).status_code == 200
    assert result.status_code == 200 and result.json()["status"] == "cancelled"
    await db_session.refresh(owner)
    assert owner.balance_rub == original
    await upstream.aclose()


async def test_native_model_discovery_is_public_but_hides_drafts(client, db_session):
    db_session.add_all(
        [
            Model(slug="gpt-6-astra", name="Enabled", modality="llm", status="production"),
            Model(slug="gpt-5.6-sol", name="Draft", modality="llm", status="draft"),
        ]
    )
    await db_session.commit()
    result = await client.get("/v1/models")
    assert result.status_code == 200
    assert [m["id"] for m in result.json()["data"]] == ["gpt-6-astra"]
    assert all(m["owned_by"] == "neironych" for m in result.json()["data"])


async def test_agent_gateway_preserves_explicit_idempotency_and_strict_native_contract(client, db_session, monkeypatch):
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "private-provider-id",
                "output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}],
                "usage": {"input_tokens": 10, "output_tokens": 20},
            },
        )

    partner, headers, upstream = await setup(db_session, monkeypatch, handler)
    body = {"model": "gpt-5.4", "input": "Hello", "max_output_tokens": 128}
    auth_only = {"Authorization": headers["Authorization"]}
    assert (await client.post("/v1/responses", json=body, headers=auth_only)).status_code == 422
    assert (await client.post("/agents/v1/responses", json=body)).status_code == 401
    assert (await client.post(
        "/agents/v1/responses", json=body, headers={**auth_only, "Idempotency-Key": "bad"},
    )).status_code == 422
    assert (await client.post(
        "/agents/v1/responses", json=body, headers={**auth_only, "x-stainless-retry-count": "1"},
    )).status_code == 409
    assert calls == []
    first = await client.post("/agents/v1/responses", json=body, headers=auth_only)
    second = await client.post("/agents/v1/responses", json=body, headers=auth_only)
    assert first.status_code == second.status_code == 200
    assert first.json()["id"] != second.json()["id"]
    explicit = await client.post("/agents/v1/responses", json=body, headers=headers)
    replay = await client.post("/agents/v1/responses", json=body, headers=headers)
    assert explicit.status_code == replay.status_code == 200
    assert explicit.json()["id"] == replay.json()["id"]
    assert calls == [body, body, body]
    await db_session.refresh(partner)
    assert partner.balance_rub == Decimal("999999.91")
    assert (await client.get("/agents/v1/models")).json()["data"] == [
        {"id": "gpt-5.4", "object": "model", "owned_by": "neironych"},
    ]
    assert (await client.post("/agents/v1/images/generations", json=body, headers=auth_only)).status_code == 404
    await upstream.aclose()
