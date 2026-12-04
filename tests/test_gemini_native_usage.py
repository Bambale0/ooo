from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.api.model_integration import model_document
from app.billing.models import LedgerEntry
from app.catalog.sync import variants
from app.contracts.registry import MODELS, validate_request
from app.generations.models import Generation
from app.inference.accounting import MILLION, charges, token_usage
from tests.test_native_inference import setup

PROTOCOL = "gemini/generateContent"
OBSERVATIONS = [
    ("gemini-4-argon", 9141, 5649, 8, 0, "0.00457734"),
    ("gemini-4-carbon", 4970, 4448, 1, 0, "0.00089928"),
    ("gemini-4-hydrogen", 5244, 3195, 2, 10, "0.0010209375"),
    ("gemini-4-neon", 14691, 12634, 2, 18, "0.00250983"),
]


@pytest.mark.parametrize("slug,prompt,cached,output,thoughts,actual", OBSERVATIONS)
def test_live_gemini_usage_reconciles_exactly(slug, prompt, cached, output, thoughts, actual):
    usage = {"promptTokenCount": prompt, "cachedContentTokenCount": cached,
             "candidatesTokenCount": output, "thoughtsTokenCount": thoughts,
             "totalTokenCount": prompt + output + thoughts}
    units = token_usage(PROTOCOL, usage)
    assert units == {"input_tokens": prompt - cached, "cached_input_tokens": cached,
                     "cache_write_tokens": 0, "output_tokens": output + thoughts}
    rates = {mode: {"retail": str(cost * 200), "cost": str(cost)}
             for mode, _, _, cost in variants(MODELS[slug])}
    assert charges(rates, units, divisor=MILLION)[1] == Decimal(actual)
    assert model_document(slug, slug, "https://example.test").examples[0][0] == PROTOCOL
    with pytest.raises(ValueError, match="model_protocol_mismatch"):
        validate_request("chat/completions", {"model": slug, "messages": []})


@pytest.mark.parametrize("overrides", [
    {"totalTokenCount": 17}, {"cachedContentTokenCount": 11},
    {"thoughtsTokenCount": True}, {"promptTokenCount": -1},
    {"toolUsePromptTokenCount": 1}, {"totalTokenCount": None},
])
def test_gemini_inconsistent_usage_fails_closed(overrides):
    with pytest.raises(ValueError):
        token_usage(PROTOCOL, {"promptTokenCount": 10, "cachedContentTokenCount": 5,
                               "candidatesTokenCount": 2, "thoughtsTokenCount": 3,
                               "totalTokenCount": 15, **overrides})


async def test_gemini_gateway_settlement_and_replay(client, db_session, monkeypatch):
    import json

    model = "gemini-4-hydrogen"
    body = {"model": model, "contents": [{"role": "user", "parts": [{"text": "OK"}]}],
            "generationConfig": {"maxOutputTokens": 128}}
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.path == f"/v1beta/models/{model}:generateContent"
        assert json.loads(request.content) == {k: v for k, v in body.items() if k != "model"}
        return httpx.Response(200, json={
            "responseId": "private-upstream-id", "candidates": [{"content": {"parts": [{"text": "OK"}]}}],
            "usageMetadata": {"promptTokenCount": 5244, "cachedContentTokenCount": 3195,
                              "candidatesTokenCount": 2, "thoughtsTokenCount": 10, "totalTokenCount": 5256,
                              "actual_cost": "private"},
        })

    rates = [(mode, res, unit, cost * Decimal("200"), cost)
             for mode, res, unit, cost in variants(MODELS[model])]
    partner, headers, upstream = await setup(db_session, monkeypatch, handler, model=model, rates=rates)
    try:
        response = await client.post(f"/v1/{PROTOCOL}", json=body, headers=headers)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["responseId"] != "private-upstream-id"
        assert "actual_cost" not in result["usageMetadata"]
        g = await db_session.scalar(select(Generation))
        assert g.status == "completed"
        assert g.usage_snapshot["cached_input_tokens"] == 3195
        assert abs(g.actual_provider_cost_usdt - Decimal("0.0010209375")) <= Decimal(".00000001")
        replay = await client.post(f"/v1/{PROTOCOL}", json=body, headers=headers)
        assert replay.status_code == 200 and replay.json() == result
        assert len(requests) == 1
        assert len((await db_session.scalars(select(LedgerEntry))).all()) == 1
        await db_session.refresh(partner)
        assert partner.balance_rub == Decimal("1000000") - g.actual_charge_rub
    finally:
        await upstream.aclose()
