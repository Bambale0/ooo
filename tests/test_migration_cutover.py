"""One isolated async migration drill. No policy or client library is installed."""

from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import func, select

from app.billing.models import LedgerEntry
from app.generations.models import Generation
from app.generations.service import dispatch_generation_to_provider, poll_generation_provider
from app.main import app
from app.providers.argolink import ArgoLinkAdapter
from tests.test_native_inference import setup


async def test_video_canary_rollback_preserves_accepted_operation(client, db_session, monkeypatch):
    upstream_methods = []
    original_submissions = []

    def fixture_video(request):
        upstream_methods.append(request.method)
        if request.method == "POST":
            return httpx.Response(202, json={"request_id": "fixture-source-job"})
        return httpx.Response(200, json={
            "status": "done", "video": {"url": "https://example.test/video"},
            "usage": {"billed_seconds": 4},
        })

    def fixture_original(request):
        assert request.method == "POST"
        original_submissions.append(request.headers["Idempotency-Key"])
        return httpx.Response(202)

    class LoseCanaryResponse(httpx.ASGITransport):
        async def handle_async_request(self, request):
            response = await super().handle_async_request(request)
            assert response.status_code == 202
            await response.aclose()
            raise httpx.ReadTimeout("fixture lost accepted response", request=request)

    partner, headers, upstream = await setup(
        db_session, monkeypatch, fixture_video, model="seedance-2.5", category="video",
        rates=[("default", "720p", "second", Decimal("30"), Decimal(".196"))],
    )
    get_adapter = AsyncMock(return_value=ArgoLinkAdapter(api_key="fixture", client=upstream))
    monkeypatch.setattr("app.generations.service.get_partner_provider_adapter", get_adapter)
    body = {"model": "seedance-2.5", "prompt": "Sunrise", "duration": 4, "resolution": "720p"}
    video_path = "/v1/videos/generations"
    canary_headers = {**headers, "Idempotency-Key": "cutover-canary"}
    async with (
        upstream,
        httpx.AsyncClient(base_url="https://target.test", transport=LoseCanaryResponse(app=app)) as lost,
        httpx.AsyncClient(
            base_url="https://original.test", transport=httpx.MockTransport(fixture_original),
        ) as original,
    ):
        # The switch controls new submissions only, never recovery of an existing operation.
        current_route = lost
        with pytest.raises(httpx.ReadTimeout):
            await current_route.post(video_path, headers=canary_headers, json=body)
        assert not original_submissions
        assert upstream_methods == []

        current_route = original
        fresh = await current_route.post("/videos", headers={"Idempotency-Key": "cutover-fresh"}, json=body)
        assert fresh.status_code == 202
        assert original_submissions == ["cutover-fresh"]

        # Explicit recovery at the target, with the original operation and exact payload.
        # The status GET takes the generation UUID, not the idempotency key.
        replay = await client.post(video_path, headers=canary_headers, json=body)
        assert replay.status_code == 202
        generation_id = replay.json()["request_id"]
        status_path = f"/v1/videos/{generation_id}"
        status = await client.get(status_path, headers=headers)
        assert status.status_code == 200 and status.json()["status"] == "pending"
        assert await db_session.scalar(select(func.count()).select_from(Generation)) == 1

        generation = await db_session.get(Generation, generation_id)
        attempt = await dispatch_generation_to_provider(db_session, generation)
        attempt.next_poll_at = None
        await db_session.commit()
        await poll_generation_provider(db_session, generation)

        done = await client.get(status_path, headers=headers)
        assert done.status_code == 200 and done.json()["status"] == "done"
        assert done.json()["request_id"] == generation_id
        assert done.json()["video"]["authenticated_url"].endswith(status_path + "/content")
        assert upstream_methods == ["POST", "GET"]
        assert original_submissions == ["cutover-fresh"]
        assert await db_session.scalar(select(func.count()).select_from(LedgerEntry)) == 1
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("999880.00")
