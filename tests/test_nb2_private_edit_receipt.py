"""Synthetic NB2 multipart original bytes and exact authenticated receipt."""

import base64
import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from test_video_input_postgres import media_postgres_sessions  # noqa:F401

from app.accounts.models import ApiKey, Partner
from app.generations.models import Generation, NativeResponse
from app.infrastructure.config import get_settings
from app.infrastructure.security import hash_secret
from app.media.models import MediaAsset
from tests.test_native_inference import setup


def png(color):
    out = io.BytesIO()
    Image.new("RGB", (8, 6), color).save(out, format="PNG")
    return out.getvalue()


def multipart():
    a, b = png("red"), png("blue")
    files = [
        ("image[]", ("ref-01.png", a, "image/png")),
        ("image[]", ("ref-02.png", b, "image/png")),
        ("image[]", ("ref-03.png", a, "image/png")),
    ]
    body = {
        "model": "nano-banana-2",
        "prompt": "synthetic private edit",
        "n": 1,
        "quality_unused": None,
        "resolution": "1k",
        "aspect_ratio": "1:1",
        "response_format": "b64_json",
    }
    body.pop("quality_unused")
    return body, files


def request_hash(body, files):
    digest = hashlib.sha256()
    for name, (filename, data, mime) in files:
        descriptor = json.dumps([name, filename, mime, len(data), hashlib.sha256(data).hexdigest()]).encode()
        digest.update(len(descriptor).to_bytes(8, "big") + descriptor)
    wire = (
        "images/edits\n"
        + json.dumps(body, sort_keys=True, separators=(",", ":"))
        + digest.hexdigest()
        + "\nprivate-edit-receipt:v1"
    )
    return hashlib.sha256(wire.encode()).hexdigest()


async def test_private_edit_receipt_exact_original_no_share_no_repost(client, db_session, monkeypatch, tmp_path):
    settings = get_settings()
    monkeypatch.setattr(settings, "media_storage_backend", "local")
    monkeypatch.setattr(settings, "media_local_storage_dir", str(tmp_path))
    content = png("green")
    encoded = base64.b64encode(content).decode()
    calls = []

    def handler(request):
        calls.append(request.content)
        assert "x-private-edit-receipt" not in request.headers
        return httpx.Response(200, json={"data": [{"b64_json": encoded, "url": "https://supplier.invalid/private"}]})

    rates = [("default", tier, "generation", Decimal("2"), Decimal(".015")) for tier in ("1K", "2K", "4K")]
    partner, headers, upstream = await setup(
        db_session, monkeypatch, handler, model="nano-banana-2", category="image", rates=rates
    )
    rid = str(uuid4())
    headers = {**headers, "Idempotency-Key": rid, "X-Client-Request-Id": rid, "X-Private-Edit-Receipt": "v1"}
    path = "/api/v1/generations/by-client-request-id/" + rid + "/private-edit-receipt"
    body, files = multipart()
    assert (await client.post("/v1/images/edits", headers=headers, data=body, files=files)).status_code == 503
    assert not calls
    monkeypatch.setattr(settings, "private_edit_receipt_enabled", True)
    response = await client.post("/v1/images/edits", headers=headers, data=body, files=files)
    assert response.status_code == 200, response.text
    assert response.json()["data"][0]["b64_json"] == encoded
    assert "supplier.invalid" not in response.text
    assert len(calls) == 1 and calls[0].index(b"ref-01.png") < calls[0].index(b"ref-02.png") < calls[0].index(
        b"ref-03.png"
    )
    receipt = await client.get(path, headers=headers)
    assert receipt.status_code == 200, receipt.text
    meta = receipt.json()
    assert meta["request_fingerprint"] == request_hash(body, files)
    assert meta["status"] == "completed" and meta["model"] == "nano-banana-2" and meta["protocol"] == "images/edits"
    assert meta["result"]["sha256"] == hashlib.sha256(content).hexdigest()
    result = await client.get(meta["result"]["content_path"], headers=headers)
    assert (
        result.status_code == 200
        and result.content == content
        and result.headers["cache-control"] == "private, no-store"
    )
    gen = (await db_session.execute(select(Generation))).scalar_one()
    asset = (await db_session.execute(select(MediaAsset))).scalar_one()
    asset_path = tmp_path / asset.storage_key
    generation_id, partner_id = gen.id, partner.id
    assert asset_path.read_bytes() == content and asset.partner_id == partner_id
    native = (await db_session.execute(select(NativeResponse))).scalar_one()
    native.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    assert (await client.get(path, headers=headers)).json() == meta
    assert (await client.get(meta["result"]["content_path"], headers=headers)).content == content
    assert (await client.post("/v1/images/edits", headers=headers, data=body, files=files)).status_code == 409
    assert (
        await client.post(
            "/v1/images/edits",
            headers={k: v for k, v in headers.items() if k != "X-Private-Edit-Receipt"},
            data=body,
            files=files,
        )
    ).status_code == 409
    assert (
        await client.post("/v1/images/edits", headers=headers, data=body, files=list(reversed(files)))
    ).status_code == 409
    assert len(calls) == 1
    generic = (await client.get("/api/v1/generations/by-client-request-id/" + rid, headers=headers)).json()
    assert generic["result_url"] == generic["authenticated_result_url"] and generic["result_url_expires_at"] is None
    assert "/media/results/" not in generic["result_url"]
    assert (await client.get(f"/v1/videos/{generation_id}", headers=headers)).status_code == 404
    from app.inference.replay import replay_response

    await db_session.refresh(gen)
    assert (await replay_response(db_session, gen)).status_code == 409
    from app.media.service import result_download_signature

    expires = int(datetime.now(UTC).timestamp()) + 300
    token = result_download_signature(generation_id, partner_id, expires)
    assert (await client.get(f"/api/v1/media/results/{generation_id}/{expires}/{token}")).status_code == 404
    from app.webhooks.service import _build_terminal_payload

    await db_session.refresh(gen)
    webhook = _build_terminal_payload(gen)
    assert "/media/results/" not in json.dumps(webhook) and "synthetic private edit" not in json.dumps(webhook)
    foreign = Partner(
        telegram_id="private-edit-foreign", company_name="Fixture", project_name="Fixture", balance_rub=Decimal(0)
    )
    db_session.add(foreign)
    await db_session.flush()
    db_session.add(
        ApiKey(partner_id=foreign.id, name="foreign", key_hash=hash_secret("foreign-key"), key_prefix="foreign")
    )
    db_session.add(
        ApiKey(partner_id=partner_id, name="other-key", key_hash=hash_secret("other-key"), key_prefix="other")
    )
    await db_session.commit()
    for key in ("foreign-key", "other-key"):
        assert (await client.get(path, headers={"Authorization": "Bearer " + key})).status_code == 404
    assert (
        await client.get(meta["result"]["content_path"], headers={"Authorization": "Bearer foreign-key"})
    ).status_code == 404
    # Same-size local corruption must not serve bytes even to the owner.
    asset_path.write_bytes(b"x" * len(content))
    assert (await client.get(meta["result"]["content_path"], headers=headers)).status_code == 503
    await upstream.aclose()


async def test_private_edit_legacy_key_cannot_gain_receipt_or_reach_other_contract(
    client, db_session, monkeypatch, tmp_path
):
    settings = get_settings()
    monkeypatch.setattr(settings, "private_edit_receipt_enabled", True)
    monkeypatch.setattr(settings, "media_storage_backend", "local")
    monkeypatch.setattr(settings, "media_local_storage_dir", str(tmp_path))
    encoded = base64.b64encode(png("green")).decode()
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    rates = [("default", tier, "generation", Decimal(2), Decimal(".015")) for tier in ("1K", "2K", "4K")]
    _, headers, upstream = await setup(
        db_session, monkeypatch, handler, model="nano-banana-2", category="image", rates=rates
    )
    rid = str(uuid4())
    headers = {**headers, "Idempotency-Key": rid, "X-Client-Request-Id": rid}
    body, files = multipart()
    opt = {**headers, "X-Private-Edit-Receipt": "v1"}
    for wrong, parts in (
        ({**body, "n": 2}, files),
        (body, [("mask", files[0][1])]),
        ({**body, "aspect_ratio": "9:16"}, files),
    ):
        assert (await client.post("/v1/images/edits", headers=opt, data=wrong, files=parts)).status_code == 422
    assert (await client.post("/v1/images/edits", headers=opt, json=body)).status_code == 422
    monkeypatch.setattr(settings, "media_storage_backend", "s3")
    assert (await client.post("/v1/images/edits", headers=opt, data=body, files=files)).status_code == 503
    monkeypatch.setattr(settings, "media_storage_backend", "local")
    assert not calls and not (await db_session.scalars(select(Generation))).all()
    legacy = await client.post("/v1/images/edits", headers=headers, data=body, files=files)
    assert legacy.status_code == 200
    assert (await client.post("/v1/images/edits", headers=opt, data=body, files=files)).status_code == 409
    assert (
        await client.get(f"/api/v1/generations/by-client-request-id/{rid}/private-edit-receipt", headers=headers)
    ).status_code == 404
    assert len(calls) == 1 and not (await db_session.scalars(select(MediaAsset))).all()
    await upstream.aclose()


async def test_private_edit_storage_failure_and_rejection_fence_never_fake_completed(
    client, db_session, monkeypatch, tmp_path
):
    from unittest.mock import AsyncMock

    from app.billing.models import LedgerEntry
    from app.media.storage import LocalMediaStorage
    from app.providers.argolink import ArgoLinkAdapter
    from app.providers.models import ProviderAttempt

    settings = get_settings()
    monkeypatch.setattr(settings, "private_edit_receipt_enabled", True)
    monkeypatch.setattr(settings, "media_storage_backend", "local")
    monkeypatch.setattr(settings, "media_local_storage_dir", str(tmp_path))
    encoded = base64.b64encode(png("green")).decode()
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    rates = [("default", tier, "generation", Decimal(2), Decimal(".015")) for tier in ("1K", "2K", "4K")]
    partner, headers, upstream = await setup(
        db_session, monkeypatch, handler, model="nano-banana-2", category="image", rates=rates
    )
    body, files = multipart()
    rid = str(uuid4())
    opt = {
        **headers,
        "Idempotency-Key": rid,
        "X-Client-Request-Id": rid,
        "X-Private-Edit-Receipt": "v1",
        "X-Submission-Receipt": "v1",
    }
    monkeypatch.setattr(ArgoLinkAdapter, "prepaid_balance_usdt", AsyncMock(return_value=Decimal(0)))
    rejected = await client.post("/v1/images/edits", headers=opt, data=body, files=files)
    assert rejected.status_code == 503 and rejected.headers.get("X-Submission-State") == "not-accepted-v1"
    receipt = await client.get(f"/api/v1/generations/by-client-request-id/{rid}/private-edit-receipt", headers=opt)
    assert receipt.status_code == 200 and receipt.json()["status"] == "failed" and receipt.json()["result"] is None
    assert receipt.json()["request_fingerprint"] == request_hash(body, files)
    monkeypatch.setattr(ArgoLinkAdapter, "prepaid_balance_usdt", AsyncMock(return_value=Decimal("1000000")))
    assert (await client.post("/v1/images/edits", headers=opt, data=body, files=files)).status_code == 503
    assert (
        await client.post(
            "/v1/images/edits",
            headers={k: v for k, v in opt.items() if k != "X-Private-Edit-Receipt"},
            data=body,
            files=files,
        )
    ).status_code == 409
    assert not calls and not (await db_session.scalars(select(ProviderAttempt))).all()

    async def broken(self, **kwargs):
        raise OSError("fixture disk full")

    monkeypatch.setattr(LocalMediaStorage, "put", broken)
    rid2 = str(uuid4())
    opt = {**opt, "Idempotency-Key": rid2, "X-Client-Request-Id": rid2}
    response = await client.post("/v1/images/edits", headers=opt, data=body, files=files)
    assert response.status_code == 503 and "b64_json" not in response.text
    receipt = await client.get(f"/api/v1/generations/by-client-request-id/{rid2}/private-edit-receipt", headers=opt)
    assert receipt.status_code == 200 and receipt.json()["status"] == "failed" and receipt.json()["result"] is None
    assert (await client.post("/v1/images/edits", headers=opt, data=body, files=files)).status_code == 409
    assert len(calls) == 1 and not (await db_session.scalars(select(MediaAsset))).all()
    assert not (await db_session.scalars(select(LedgerEntry))).all()
    await db_session.refresh(partner)
    assert partner.balance_rub == Decimal(1000000)
    await upstream.aclose()


@pytest.mark.integration
async def test_private_edit_concurrent_same_key_single_supplier_and_receipt(
    media_postgres_sessions,  # noqa:F811
    monkeypatch,
    tmp_path,
):
    import asyncio

    from app.infrastructure.database import get_db_session
    from app.main import app

    sessions = media_postgres_sessions
    settings = get_settings()
    monkeypatch.setattr(settings, "private_edit_receipt_enabled", True)
    monkeypatch.setattr(settings, "media_storage_backend", "local")
    monkeypatch.setattr(settings, "media_local_storage_dir", str(tmp_path))
    content = png("green")
    encoded = base64.b64encode(content).decode()
    calls = []

    async def handler(request):
        calls.append(request)
        await asyncio.sleep(0.2)
        return httpx.Response(200, json={"data": [{"b64_json": encoded}]})

    rates = [("default", tier, "generation", Decimal(2), Decimal(".015")) for tier in ("1K", "2K", "4K")]
    async with sessions() as s:
        _, headers, upstream = await setup(
            s, monkeypatch, handler, model="nano-banana-2", category="image", rates=rates
        )
    rid = str(uuid4())
    opt = {**headers, "Idempotency-Key": rid, "X-Client-Request-Id": rid, "X-Private-Edit-Receipt": "v1"}
    body, files = multipart()

    async def override():
        async with sessions() as s:
            try:
                yield s
                await s.commit()
            except BaseException:
                await s.rollback()
                raise

    app.dependency_overrides[get_db_session] = override
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://fixture.invalid"
        ) as client:
            results = await asyncio.gather(
                *[client.post("/v1/images/edits", headers=opt, data=body, files=files) for _ in range(3)]
            )
            assert sorted(r.status_code for r in results) == [200, 409, 409]
            receipt = await client.get(
                f"/api/v1/generations/by-client-request-id/{rid}/private-edit-receipt", headers=opt
            )
            assert receipt.status_code == 200 and receipt.json()["status"] == "completed"
            assert (await client.get(receipt.json()["result"]["content_path"], headers=opt)).content == content
        async with sessions() as s:
            assert len((await s.scalars(select(Generation))).all()) == 1
            assert len((await s.scalars(select(MediaAsset))).all()) == 1 and len(calls) == 1
    finally:
        app.dependency_overrides.clear()
        await upstream.aclose()
