import base64
import io
from decimal import Decimal

import httpx
import pytest
from PIL import Image
from sqlalchemy import select
from test_native_inference import setup

from app.generations.models import Generation


@pytest.mark.parametrize("resolution", ["1k", "2k", "4k"])
@pytest.mark.parametrize("requested,returned", [(1, 1), (4, 2)])
async def test_new_model_settlement_and_replay(client, db_session, monkeypatch, resolution, requested, returned):
    calls = []
    buf = io.BytesIO()
    Image.new("RGB", (1024, 1024), "blue").save(buf, format="JPEG")
    result = {"b64_json": base64.b64encode(buf.getvalue()).decode()}

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"data": [result] * returned})

    prices = {"1K": Decimal("2.42"), "2K": Decimal("2.42"), "4K": Decimal("3.02")}
    costs = {"1K": Decimal(".02"), "2K": Decimal(".02"), "4K": Decimal(".025")}
    rates = [("default", tier, "generation", prices[tier], costs[tier]) for tier in prices]
    partner, headers, upstream = await setup(
        db_session, monkeypatch, handler, model="nano-banana-3", category="image", rates=rates
    )
    headers = {**headers, "Idempotency-Key": "nb3-settlement"}
    body = {
        "model": "nano-banana-3",
        "prompt": "Cup",
        "resolution": resolution,
        "n": requested,
        "response_format": "b64_json",
    }
    try:
        response = await client.post("/v1/images/generations", headers=headers, json=body)
        assert response.status_code == 200, response.text
        replay = await client.post("/v1/images/generations", headers=headers, json=body)
        assert replay.status_code == 200, replay.text
        assert replay.json() == response.json()
        generation = (await db_session.execute(select(Generation))).scalar_one()
        assert generation.status == "completed"
        assert generation.actual_charge_rub == prices[resolution.upper()] * returned
        assert generation.actual_provider_cost_usdt == costs[resolution.upper()] * returned
        assert generation.usage_snapshot == {resolution.upper(): returned}
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("1000000") - prices[resolution.upper()] * returned
        assert len(calls) == 1
    finally:
        await upstream.aclose()
