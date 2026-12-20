"""Incomplete or ambiguous provider snapshots must never be treated as catalog drift."""

import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.catalog.sync import check_catalog_drift
from app.contracts.registry import MODELS

SLUG = "nano-banana-2"


def catalog_row():
    entry = MODELS[SLUG]
    return {
        "id": SLUG,
        "category": entry["category"],
        "endpoint": entry["endpoint"],
        "pricing": {"effective": entry["procurement"]},
    }


def snapshot(items, *, total=None, page=1, page_size=100):
    return {
        "revision": "test-revision",
        "page": page,
        "page_size": page_size,
        "total": len(items) if total is None else total,
        "items": items,
    }


def mock_response(monkeypatch, data, *, status=200):
    response = httpx.Response(
        status,
        text=json.dumps(data, default=str),
        request=httpx.Request("GET", "https://example.test/api/catalog/v1/models"),
    )
    client = AsyncMock()
    client.get.return_value = response
    monkeypatch.setattr("app.catalog.sync.get_provider_http_client", lambda _: client)


@pytest.mark.parametrize(
    "payload",
    [
        snapshot([catalog_row()], total=2),
        snapshot([catalog_row(), catalog_row()]),
        snapshot([catalog_row()], page=2),
        snapshot([catalog_row()], page_size=0),
        snapshot([]),
        snapshot([{**catalog_row(), "pricing": None}]),
        snapshot([{**catalog_row(), "id": ""}]),
        {**snapshot([catalog_row()]), "revision": None},
        {**snapshot([catalog_row()]), "total": True},
    ],
)
async def test_invalid_catalog_snapshot_fails_closed(monkeypatch, payload):
    mock_response(monkeypatch, payload)
    with pytest.raises(HTTPException) as exc:
        await check_catalog_drift()
    assert exc.value.status_code == 503
    assert exc.value.detail == "provider_catalog_unavailable"


async def test_complete_catalog_still_reports_reviewable_drift(monkeypatch):
    mock_response(monkeypatch, snapshot([catalog_row()]))
    result = await check_catalog_drift()
    assert result["revision"] == "test-revision"
    assert result["added"] == []
    assert SLUG not in result["removed"]
    assert "gpt-6-astra" in result["removed"]


async def test_provider_http_failure_does_not_report_removals(monkeypatch):
    mock_response(monkeypatch, {}, status=503)
    with pytest.raises(HTTPException) as exc:
        await check_catalog_drift()
    assert exc.value.status_code == 503
    assert exc.value.detail == "provider_catalog_unavailable"
