import pytest
from fastapi import HTTPException

from app.catalog.models import Model
from app.catalog.router import create_model, enable_model, enable_restricted_model, ensure_model_can_be_enabled
from app.catalog.schemas import ModelCreate
from app.contracts.registry import MODELS, OPERATOR_BLOCKLIST

EXPECTED = {
    "gemini-3.8-flash",
    "gpt-5.5",
    "gpt-6-sol",
    "gpt-6.1-sol",
    "gpt-6.1-terra",
    "gpt-image-2.5-flare-azure",
    "gpt-image-2.5-sunburst-azure",
    "gpt-image-2.6-flare-token",
    "gpt-image-2.6-sunburst-token",
    "grok-4.6",
    "grok-imagine-image-2.0",
    "kling-3.0",
    "kling-4.0-flash",
    "magi-2",
    "seedance-2.0-fast",
    "seedance-2.0-mini",
    "seedance-2.6",
}
GEMINI = {"gemini-4-argon", "gemini-4-carbon", "gemini-4-hydrogen", "gemini-4-neon"}


def test_operator_blocklist_matches_decision_without_blocking_gemini():
    assert OPERATOR_BLOCKLIST == EXPECTED
    assert EXPECTED <= MODELS.keys()
    assert not GEMINI & OPERATOR_BLOCKLIST


@pytest.mark.parametrize("slug", sorted(EXPECTED))
async def test_even_green_enable_gates_cannot_override_operator_blocklist(slug):
    payload = ModelCreate(
        slug=slug, name=slug,
        modality={"chat": "llm", "image": "image", "video": "video"}[MODELS[slug]["category"]],
        has_provider_integration=True, has_public_docs=True, has_successful_smoke=True,
    )
    with pytest.raises(HTTPException) as exc:
        await ensure_model_can_be_enabled(None, payload)
    assert exc.value.status_code == 409
    assert exc.value.detail == "operator_model_blocked"


async def test_create_and_both_enable_routes_respect_operator_blocklist(db_session):
    slug = "gpt-5.5"
    payload = ModelCreate(slug=slug, name=slug, modality="llm", status="restricted")
    with pytest.raises(HTTPException) as exc:
        await create_model(payload, db_session)
    assert exc.value.detail == "operator_model_blocked"
    model = Model(slug=slug, name=slug, modality="llm", status="disabled",
                  has_provider_integration=True, has_public_docs=True, has_successful_smoke=True)
    db_session.add(model)
    await db_session.flush()
    for enable in (enable_model, enable_restricted_model):
        with pytest.raises(HTTPException) as exc:
            await enable(slug, db_session)
        assert exc.value.status_code == 409
        assert exc.value.detail == "operator_model_blocked"
        assert model.status == "disabled"
