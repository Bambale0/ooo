import hashlib
import json

import pytest
from test_seedance_26_registration import CATALOG, FX

from app.catalog import seedance_26_activation as activation
from app.catalog.seedance_26_registration import register_disabled_seedance_26
from app.contracts.registry import MODELS, SEEDANCE_26
from app.infrastructure.config import get_settings


def manifest(*, input_exact="7", with_charge=False):
    default = {"mode": "default", "resolution": "720p", "requested_duration": 4, "status": "done",
               "request_id": "11111111-2222-4333-8444-555555555555", "cost_evidence": "catalog_inferred",
               "usage": {"output_seconds": 4, "reference_video_seconds": 0, "billed_seconds": 4}}
    referenced = {"mode": "video_input", "resolution": "720p", "requested_duration": 4, "status": "done",
                  "request_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee", "cost_evidence": "catalog_inferred",
                  "usage": {"output_seconds": 4, "reference_video_seconds": 2, "billed_seconds": 6,
                            "billed_seconds_exact": input_exact}}
    if with_charge:
        referenced.update(cost_evidence="account_receipt", settled_provider_cost_usd="0.903")
    return json.dumps({"model": SEEDANCE_26, "source": "authenticated_provider_usage",
                       "receipts": [default, referenced]}).encode()


def reviewed_runtime(monkeypatch, evidence):
    monkeypatch.setattr(activation, "OPERATOR_BLOCKLIST", frozenset())
    monkeypatch.setattr("app.catalog.router.OPERATOR_BLOCKLIST", frozenset())
    digest = list(hashlib.sha256(evidence).digest())
    monkeypatch.setitem(MODELS[SEEDANCE_26], "activation_evidence_sha256_bytes", digest)


def test_unreviewed_manifest_cannot_open_model(monkeypatch):
    monkeypatch.delitem(MODELS[SEEDANCE_26], "activation_evidence_sha256_bytes")
    with pytest.raises(ValueError, match="activation_not_reviewed"):
        activation.checked_release_evidence(manifest())


@pytest.mark.parametrize("with_charge", [False, True])
def test_reviewed_evidence_requires_exact_mode_usage_and_digest(monkeypatch, with_charge):
    evidence = manifest(with_charge=with_charge)
    reviewed_runtime(monkeypatch, evidence)
    activation.checked_release_evidence(evidence)
    with pytest.raises(ValueError, match="evidence_digest_mismatch"):
        activation.checked_release_evidence(evidence + b"\n")
    bad = manifest(input_exact="6.99")
    monkeypatch.setitem(MODELS[SEEDANCE_26], "activation_evidence_sha256_bytes", list(hashlib.sha256(bad).digest()))
    with pytest.raises(ValueError, match="invalid_seedance_26_usage"):
        activation.checked_release_evidence(bad)


async def test_activation_rechecks_routes_and_pricing_and_is_idempotent(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "rub_per_usdt", FX)
    await register_disabled_seedance_26(db_session, fx=FX, live=CATALOG)
    evidence = manifest()
    reviewed_runtime(monkeypatch, evidence)
    with pytest.raises(ValueError, match="price_below_reviewed_floor"):
        await activation.activate_seedance_26(db_session, fx=FX + 1, live=CATALOG, evidence=evidence)
    result = await activation.activate_seedance_26(db_session, fx=FX, live=CATALOG, evidence=evidence)
    assert result == {"model": SEEDANCE_26, "status": "production", "active_routes": 6, "prices": 6}
    assert await activation.activate_seedance_26(db_session, fx=FX, live=CATALOG, evidence=evidence) == result
