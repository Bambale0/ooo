from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
from sqlalchemy import select
from test_native_inference import setup

from app.generations.models import Generation
from app.providers.circuit import admit, observe, recovery_tick
from app.providers.models import ProviderAttempt, ProviderCircuit

QWEN_SCOPE = "argolink:native-text:qwen4-max"
GPT_SCOPE = "argolink:native-text:gpt-6.2-sol"
QWEN_BODY = {"model": "qwen4-max", "messages": [{"role": "user", "content": "Describe"}],
             "max_tokens": 512, "enable_thinking": False}


async def test_three_upstream_qwen_502s_fence_fourth_without_new_reserve(client, db_session, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(502, json={"error": {"message": "upstream"}})

    partner, headers, upstream = await setup(db_session, monkeypatch, handler, model="qwen4-max")
    first = None
    for i in range(3):
        response = await client.post("/v1/chat/completions", json=QWEN_BODY,
                                     headers={**headers, "Idempotency-Key": f"failure-{i}"})
        assert response.status_code == 503
        if i == 0:
            first = response.json()
    row = await db_session.get(ProviderCircuit, QWEN_SCOPE)
    assert row is not None and row.state == "open"
    response = await client.post("/v1/chat/completions", json=QWEN_BODY,
                                 headers={**headers, "Idempotency-Key": "fourth-distinct"})
    assert response.status_code == 503
    assert len(calls) == 3
    assert len(list((await db_session.scalars(select(Generation))).all())) == 3
    attempts = list((await db_session.scalars(select(ProviderAttempt))).all())
    assert len(attempts) == 3 and all(a.cost_status == "unknown" and a.cost_reserve_usdt > 0 for a in attempts)
    await db_session.refresh(partner)
    assert partner.balance_rub == Decimal("1000000")
    # Idempotent replay of existing finality remains available even when fenced.
    duplicate = await client.post("/v1/chat/completions", json=QWEN_BODY,
                                  headers={**headers, "Idempotency-Key": "failure-0"})
    assert duplicate.json() == first and len(calls) == 3
    assert await admit(db_session, str(uuid4()), provider=GPT_SCOPE)
    assert await admit(db_session, str(uuid4()), provider="argolink")
    await upstream.aclose()


async def test_client_rejections_do_not_open_native_text_circuit(client, db_session, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(400 if len(calls) <= 3 else 502, json={"error": {"message": "rejected"}})

    _, headers, upstream = await setup(db_session, monkeypatch, handler, model="qwen4-max")
    for i in range(4):
        response = await client.post("/v1/chat/completions", json=QWEN_BODY,
                                     headers={**headers, "Idempotency-Key": f"reject-{i}"})
        assert response.status_code == (422 if i < 3 else 503)
    row = await db_session.get(ProviderCircuit, QWEN_SCOPE)
    assert row is not None and row.state == "closed"
    assert len(calls) == 4
    await upstream.aclose()


async def test_text_scope_recovers_using_free_shared_provider_health_and_one_organic_probe(db_session, monkeypatch):
    row = ProviderCircuit(provider=QWEN_SCOPE, state="open", episode=1, healthy_checks=0, real_successes=0)
    db_session.add(row)
    await db_session.commit()
    clock = [datetime.now(UTC)]
    monkeypatch.setattr("app.providers.circuit.utc_now", lambda: clock[0])
    health = AsyncMock(return_value=True)
    queried = []

    def get_adapter(provider):
        queried.append(provider)
        return SimpleNamespace(health_check=health)

    monkeypatch.setattr("app.providers.registry.get_provider_adapter", get_adapter)
    for i in range(3):
        clock[0] += timedelta(seconds=60)
        await recovery_tick(db_session, QWEN_SCOPE)
        assert row.state == ("recovering" if i == 2 else "open")
    assert queried == ["argolink"] * 3 and health.await_count == 3
    for _i in range(3):
        generation = SimpleNamespace(id=str(uuid4()), status="completed", public_error_code=None)
        assert await admit(db_session, generation.id, provider=QWEN_SCOPE)
        assert not await admit(db_session, str(uuid4()), provider=QWEN_SCOPE)
        await observe(db_session, generation, outcome="success", provider=QWEN_SCOPE)
        await observe(db_session, generation, outcome="success", provider=QWEN_SCOPE)
    assert row.state == "closed"


async def test_worker_recovers_only_active_text_scopes(db_session):
    from app.providers.circuit import active_native_text_circuits

    for provider, state in [
        (QWEN_SCOPE, "open"), (GPT_SCOPE, "recovering"),
        ("argolink:native-text:qwen3.8-max", "closed"), ("argolink", "open"),
    ]:
        db_session.add(ProviderCircuit(provider=provider, state=state, episode=1,
                                       healthy_checks=0, real_successes=0))
    await db_session.commit()
    assert await active_native_text_circuits(db_session) == sorted([GPT_SCOPE, QWEN_SCOPE])


async def test_success_interrupts_native_text_error_streak(db_session):
    for outcome in ("error", "error", "success", "error", "error"):
        generation = SimpleNamespace(id=str(uuid4()), status="failed", public_error_code=None)
        await observe(db_session, generation, outcome=outcome, provider=QWEN_SCOPE)
    assert (await db_session.get(ProviderCircuit, QWEN_SCOPE)).state == "closed"
    await observe(db_session, SimpleNamespace(id=str(uuid4()), status="failed", public_error_code=None),
                  outcome="error", provider=QWEN_SCOPE)
    assert (await db_session.get(ProviderCircuit, QWEN_SCOPE)).state == "open"
