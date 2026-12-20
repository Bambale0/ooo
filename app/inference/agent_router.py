"""Agent-only convenience entry points; the strict SDK API is unchanged."""

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.dependencies import DbSession, PartnerAuth, get_partner_auth
from app.contracts.registry import MODELS, TEXT_PROTOCOLS
from app.inference.router import inference, models

router = APIRouter()


@router.get("/models", include_in_schema=False)
async def agent_models(db: DbSession):
    catalog = await models(db)
    return {
        "object": "list",
        "data": [
            item for item in catalog["data"]
            if MODELS[item["id"]]["category"] == "chat"
            and (
                not MODELS[item["id"]].get("allowed_protocols")
                or TEXT_PROTOCOLS.intersection(MODELS[item["id"]]["allowed_protocols"])
            )
        ],
    }


def agent_endpoint(protocol: str):
    async def endpoint(request: Request, db: DbSession, auth: PartnerAuth = Depends(get_partner_auth)):
        # Clients unable to set a per-operation key opt in via this separate URL.
        # Never hash the body: two intentionally identical prompts are distinct operations.
        if "idempotency-key" not in request.headers:
            # The OpenAI/Anthropic SDKs identify their retries with this header.
            # Do not silently charge a second operation when the previous outcome is unknown.
            if request.headers.get("x-stainless-retry-count", "0") != "0":
                raise HTTPException(409, "agent_retry_requires_idempotency_key")
            scope = dict(request.scope)
            scope["headers"] = [
                *request.scope["headers"], (b"idempotency-key", str(uuid4()).encode("ascii")),
            ]
            request = Request(scope, request.receive)
        return await inference(protocol, request, db, auth)

    return endpoint


for protocol in sorted(TEXT_PROTOCOLS):
    router.add_api_route(
        "/" + protocol,
        agent_endpoint(protocol),
        methods=["POST"],
        name="agent_" + protocol.replace("/", "_"),
        include_in_schema=False,
    )
