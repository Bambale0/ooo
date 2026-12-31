"""Reserve before submission; synchronous requests are never blindly replayed."""

import hashlib
import json
import logging
from datetime import UTC, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import select

from app.api.dependencies import PartnerAuth
from app.billing.service import (
    apply_cost_coverage_change,
    lock_partner_for_update,
    require_sufficient_balance,
)
from app.catalog.happywan_pricing import MODEL as HAPPYWAN_MODEL
from app.catalog.happywan_pricing import happywan_smoke_allowed
from app.catalog.models import Model
from app.catalog.pricing import effective_partner_prices
from app.catalog.procurement import supports_free_rate
from app.catalog.seedance_26_pricing import USAGE_POLICY as SEEDANCE_26_USAGE_POLICY
from app.catalog.video_edit_pricing import edit_markup, retail_rate, video_input_cost, video_pricing_mode
from app.contracts.registry import (
    GEMINI_PROTOCOL,
    KLING_PREVIEW,
    MODELS,
    OBSERVATIONS,
    OPERATOR_BLOCKLIST,
    SEEDANCE_26_FAMILY,
    TEXT_BILLING_PROTOCOLS,
    image_tier,
    normalized_video,
    video_default_resolution,
    video_duration_limits,
    video_reserve_seconds,
)
from app.generations.models import Generation
from app.inference.accounting import MILLION, TOKEN_MODES, charges
from app.infrastructure.config import get_settings
from app.media.video_inputs import eligible_video_input, prepare_video_inputs, snapshot_is_fresh
from app.providers.base import ProviderGenerationRequest
from app.providers.models import ProviderAttempt, ProviderCredential
from app.providers.service import (
    get_active_provider_credential,
    has_provider_runtime_credential,
    partner_credential_scope,
)

logger = logging.getLogger(__name__)


class InferenceAdmissionError(HTTPException):
    def __init__(self, status_code: int, detail: str, *, failure_stage: str):
        super().__init__(status_code=status_code, detail=detail)
        self.failure_stage = failure_stage


def _admission_error(exc: HTTPException, stage: str) -> InferenceAdmissionError:
    return InferenceAdmissionError(exc.status_code, str(exc.detail), failure_stage=stage)


def fingerprint(
    protocol: str, body: dict, files_digest: str = "", *, private_receipt_version: str | None = None,
) -> str:
    canonical = protocol + "\n" + json.dumps(body, sort_keys=True, separators=(",", ":")) + files_digest
    if private_receipt_version is not None:
        from app.inference.private_edit_receipt import VERSION

        if private_receipt_version != VERSION:
            raise ValueError("Invalid private receipt version")
        canonical += "\nprivate-edit-receipt:" + private_receipt_version
    return hashlib.sha256(canonical.encode()).hexdigest()


def has_opaque_input(value) -> bool:
    """Inspect request structure, not words in prompts or local function schemas."""
    if isinstance(value, list):
        return any(has_opaque_input(item) for item in value)
    if not isinstance(value, dict):
        return False
    if any(
        key in value
        for key in ("image_url", "input_image", "input_audio", "file_id", "previous_response_id", "container",
                    "inlineData", "inline_data", "fileData", "file_data")
    ):
        return True
    kind = value.get("type", "")
    if isinstance(kind, str) and (
        kind in {"image", "document", "input_file", "audio", "file"}
        or kind.startswith(("web_search", "computer", "mcp", "file_search", "code_interpreter"))
    ):
        return True
    for key, child in value.items():
        if key == "tools" and isinstance(child, list):
            # These tools execute in the caller, not inside the provider context.
            if any(
                not (
                    isinstance(tool, dict)
                    and (tool.get("type") == "function" or ("input_schema" in tool and "type" not in tool))
                )
                for tool in child
            ):
                return True
            continue
        if has_opaque_input(child):
            return True
    return False


async def reserve(
    db,
    auth: PartnerAuth,
    protocol: str,
    body: dict,
    idempotency_key: str,
    *,
    files_digest="",
    reference_count: int | None = None,
    trial_telegram_id=None,
    client_request_id: str | None = None,
    private_receipt_version: str | None = None,
):
    request_hash = fingerprint(protocol, body, files_digest, private_receipt_version=private_receipt_version)
    prepared = None
    if protocol == "videos/generations" and eligible_video_input(body):
        # No financial row lock during bounded network/probe work. Completed
        # idempotent admissions do not download or upload the media again.
        existing = await _existing_generation(db, auth.partner.id, idempotency_key, request_hash, client_request_id)
        if existing is not None:
            return existing, None
        from app.catalog.access import RESTRICTED_STATUS, has_model_grant

        available = await db.scalar(
            select(Model).where(Model.slug == body["model"], Model.status.in_(["production", RESTRICTED_STATUS]))
        )
        if (
            auth.partner.status == "active"
            and available is not None
            and available.slug not in OPERATOR_BLOCKLIST
            and (available.status != RESTRICTED_STATUS or await has_model_grant(db, available.id, auth.partner.id))
            and await has_provider_runtime_credential(db, auth.partner.id, "argolink", for_update=False)
        ):
            prepared = await prepare_video_inputs(db, auth.partner.id, body)
            if prepared is not None and not snapshot_is_fresh(prepared):
                prepared = None
    partner = await lock_partner_for_update(db, auth.partner.id)
    if partner.status != "active":
        raise InferenceAdmissionError(403, "partner_not_active", failure_stage="partner_status")
    existing = await _existing_generation(db, partner.id, idempotency_key, request_hash, client_request_id)
    if existing is not None:
        return existing, None
    from app.catalog.access import RESTRICTED_STATUS, has_model_grant

    allowed_statuses = ["production", RESTRICTED_STATUS]
    if (
        protocol == "videos/generations" and body["model"] == HAPPYWAN_MODEL and trial_telegram_id is None
        and happywan_smoke_allowed(partner, get_settings())
    ):
        # A reviewed paid canary can use the normal scoped partner API key.
        # No model inventory visibility or access for any other partner.
        allowed_statuses.append("draft")
    model = (
        await db.execute(
            select(Model).where(
                Model.slug == body["model"],
                Model.status.in_(allowed_statuses),
            )
        )
    ).scalar_one_or_none()
    if model is None or model.slug in OPERATOR_BLOCKLIST or (
        model.slug in SEEDANCE_26_FAMILY and not (
            model.status == "production" and model.has_successful_smoke
            and model.has_public_docs and model.has_provider_integration
            and not MODELS[model.slug].get("publication_blocker")
        )
    ):
        raise InferenceAdmissionError(404, "model_not_available", failure_stage="model_access")
    if model.status == RESTRICTED_STATUS and not await has_model_grant(db, model.id, partner.id):
        raise HTTPException(404, "model_not_available")
    if (
        protocol == "videos/generations" and model.slug == KLING_PREVIEW and "draft_task" in body
        and not get_settings().kling_45_draft_conversion_enabled
    ):
        raise InferenceAdmissionError(422, "unsupported_generation_control", failure_stage="request_context")
    draft_context = (
        await _resolve_draft_completion(db, partner.id, body)
        if protocol == "videos/generations" and "draft_task" in body
        else None
    )
    if draft_context is not None and isinstance(draft_context["credential_id"], str):
        credential = await db.scalar(
            select(ProviderCredential).where(
                ProviderCredential.id == draft_context["credential_id"],
                partner_credential_scope(partner.id, "argolink"),
                ProviderCredential.provider == "argolink",
                ProviderCredential.is_active.is_(True),
                ProviderCredential.encrypted_api_key.is_not(None),
            )
        )
        if credential is None:
            raise InferenceAdmissionError(422, "invalid_draft_source", failure_stage="request_context")
    elif draft_context is not None:
        credential = None
        settings = get_settings()
        if not settings.argolink_shared_fallback_enabled or not settings.argolink_api_key:
            raise InferenceAdmissionError(422, "invalid_draft_source", failure_stage="request_context")
    else:
        credential = await get_active_provider_credential(db, partner.id, "argolink")
    kling_draft = model.slug == KLING_PREVIEW and body.get("draft") is True
    if kling_draft and credential is None:
        raise InferenceAdmissionError(503, "provider_temporarily_unavailable", failure_stage="provider_credential")
    if credential is None and not await has_provider_runtime_credential(db, partner.id, "argolink"):
        raise InferenceAdmissionError(503, "provider_temporarily_unavailable", failure_stage="provider_credential")
    from app.billing.fx import current_fx
    from app.billing.fx import snapshot as fx_snapshot

    try:
        fx_data = await current_fx(db)
    except HTTPException as exc:
        raise _admission_error(exc, "fx_rate") from exc
    prices = await effective_partner_prices(db, partner_id=partner.id, model_id=model.id, fx=fx_data["rate"])
    if trial_telegram_id is not None:
        from app.telegram.trials import claim_trial

        if protocol != "videos/generations" or partner.telegram_id != trial_telegram_id:
            raise InferenceAdmissionError(403, "trial_not_available", failure_stage="trial")
        try:
            await claim_trial(db, trial_telegram_id)
        except HTTPException as exc:
            raise _admission_error(exc, "trial") from exc
    try:
        rates, units, resolution = quote(
            protocol,
            body,
            prices,
            fx=fx_data["rate"],
            trial=trial_telegram_id is not None,
            reference_count=reference_count,
            video_seconds=(
                prepared["billable_seconds"]
                if prepared
                else draft_context["duration_seconds"]
                if draft_context is not None
                else None
            ),
        )
    except HTTPException as exc:
        raise _admission_error(exc, "pricing") from exc
    if trial_telegram_id is not None:
        rates = {key: {**value, "retail": "0"} for key, value in rates.items()}
    from app.generations.service import fallback_cost_ceiling_for_request, has_provider_capability

    token_billing = protocol in TEXT_BILLING_PROTOCOLS or MODELS[model.slug].get("token_image") is True
    for key in rates:
        if key == "input_reserve":
            continue
        mode = key if token_billing else "reference_image" if key == "reference_images" else "default"
        tier = (
            "default"
            if token_billing or key == "reference_images"
            else key
            if protocol.startswith("images/")
            else resolution
        )
        if not await has_provider_capability(db, model.id, mode, tier):
            raise InferenceAdmissionError(409, "capability_mismatch", failure_stage="capability")
    divisor = MILLION if token_billing else Decimal(1)
    long_context = MODELS[model.slug].get("long_context") if protocol in TEXT_BILLING_PROTOCOLS else None
    if long_context is not None:
        # JSON snapshots must retain exact, serialization-safe multiplier values.
        long_context = {key: int(value) if key == "threshold" else str(value) for key, value in long_context.items()}
    if model.slug == HAPPYWAN_MODEL:
        round_charge_up = trial_telegram_id is None
    else:
        round_charge_up = bool(partner.minimum_gross_margin) and trial_telegram_id is None
    charge, cost = charges(
        rates, units, divisor=divisor, long_context=long_context, reserve=True, round_charge_up=round_charge_up,
    )
    fx = fx_data["rate"]
    provider_cost_reserve_usdt = cost
    if protocol == "videos/generations" and model.slug != KLING_PREVIEW:
        effective_body = (
            prepared["body"]
            if prepared
            else draft_context["effective_body"]
            if draft_context is not None
            else body
        )
        video_body = normalized_video(effective_body)

        def media_url(value) -> str | None:
            if isinstance(value, str):
                return value
            if isinstance(value, dict) and isinstance(value.get("url"), str):
                return value["url"]
            return None

        references = video_body.get("reference_images", [])
        reference_videos = video_body.get("reference_videos", [])
        reference_audios = video_body.get("reference_audios", [])
        fallback_request = ProviderGenerationRequest(
            generation_id="reserve",
            native_body=effective_body,
            model_slug=model.slug,
            mode=protocol,
            resolution=resolution,
            prompt=str(video_body.get("prompt", "")),
            duration_seconds=(int(video_body.get("duration", 5)) if prepared else int(units.get("seconds", 1))),
            aspect_ratio=video_body.get("aspect_ratio"),
            reference_images=tuple(url for item in references if (url := media_url(item)) is not None),
            reference_videos=tuple(url for item in reference_videos if (url := media_url(item)) is not None),
            reference_audios=tuple(url for item in reference_audios if (url := media_url(item)) is not None),
            start_image=media_url(video_body.get("start_image")),
            end_image=media_url(video_body.get("end_image")),
        )
        fallback = await fallback_cost_ceiling_for_request(
            db,
            partner_id=partner.id,
            model_id=model.id,
            request=fallback_request,
        )
        if fallback is not None and fallback[1] * fx <= charge:
            provider_cost_reserve_usdt += fallback[1]
    coverage = (provider_cost_reserve_usdt * fx).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    if trial_telegram_id is None and charge < cost * fx:
        raise InferenceAdmissionError(503, "provider_temporarily_unavailable", failure_stage="pricing")
    # A worst-case token / video quote is not an upfront partner debit.
    # Require positive available balance (cash + approved credit); settle actual usage afterward.
    if trial_telegram_id is None:
        try:
            await require_sufficient_balance(partner, Decimal("0.01"))
        except HTTPException as exc:
            raise _admission_error(exc, "balance") from exc
    from app.billing.capital import require_provider_capital

    try:
        await require_provider_capital(db, provider_cost_reserve_usdt, partner_id=partner.id)
    except HTTPException as exc:
        raise _admission_error(exc, "provider_capital") from exc
    # Native video requests are durable queue work. Sync inference has a durable
    # submission intent; workers must not turn a disconnected call into a second job.
    video = protocol == "videos/generations"
    snapshot = {
        "fx": fx_snapshot(fx_data),
        "protocol": protocol,
        "request_hash": request_hash,
        "rates": rates,
        "reserved_units": units,
        "partner_billing_policy": "actual_only",
        "native_finality_policy": "v1",
        "native_deadline_seconds": get_settings().native_request_timeout_seconds,
        "native_usage_reconciliation_seconds": get_settings().native_usage_reconciliation_seconds,
        "api_key_id": auth.api_key.id,
        "growth_origin": "trial" if trial_telegram_id is not None else auth.request_origin,
    }
    if MODELS[model.slug].get("token_image") is True:
        snapshot["token_image_billing"] = True
    if model.slug == HAPPYWAN_MODEL:
        snapshot["happywan_usage_policy"] = "output-plus-video-reference-v1"
        snapshot["happywan_video_input"] = bool(normalized_video(body).get("reference_videos"))
    if model.slug in SEEDANCE_26_FAMILY:
        video_spec = normalized_video(body)
        snapshot["seedance_26_usage_policy"] = SEEDANCE_26_USAGE_POLICY
        snapshot["seedance_26_output_seconds"] = video_spec.get("duration", 5)
        snapshot["seedance_26_video_input"] = bool(video_spec.get("reference_videos"))
    if round_charge_up:
        snapshot["round_partner_charge_up"] = True
        snapshot["minimum_gross_margin"] = str(
            Decimal("0.20") if model.slug == HAPPYWAN_MODEL else partner.minimum_gross_margin
        )
    if long_context is not None:
        snapshot["long_context"] = long_context
    if client_request_id is not None:
        snapshot["client_request_id"] = client_request_id
    if private_receipt_version is not None:
        from app.inference.private_edit_receipt import MARKER

        snapshot[MARKER] = {"version": private_receipt_version}
    if video:
        snapshot["native_body"] = body
        if kling_draft:
            snapshot["pinned_video_credential_id"] = credential.id
        if prepared:
            snapshot["effective_native_body"] = prepared["body"]
            snapshot["video_inputs"] = {key: value for key, value in prepared.items() if key != "body"}
        if draft_context is not None:
            snapshot["effective_native_body"] = draft_context["effective_body"]
            snapshot["draft_source_generation_id"] = draft_context["generation_id"]
            if isinstance(draft_context["credential_id"], str):
                snapshot["draft_source_credential_id"] = draft_context["credential_id"]
            else:
                snapshot["draft_source_runtime_credential"] = True
        if video_pricing_mode(body) == "edit":
            snapshot["pricing_policy"] = {
                "mode": "edit",
                "type": "cost_plus",
                "markup_rub_per_second": str(edit_markup(model.slug)),
            }
    if trial_telegram_id is not None:
        snapshot["trial_telegram_id"] = trial_telegram_id
    generation = Generation(
        partner_id=partner.id,
        model_id=model.id,
        model_slug=model.slug,
        mode=protocol,
        resolution=resolution,
        duration_seconds=units.get("seconds", 1),
        status="queued" if video else "submitting",
        idempotency_key=idempotency_key,
        partner_price_rub=charge,
        provider_cost_usdt_snapshot=cost,
        provider_cost_reserve_usdt=provider_cost_reserve_usdt,
        rub_per_usdt_snapshot=fx,
        provider_cost_reserve_rub=coverage,
        prompt="",
        request_payload=snapshot,
        webhook_url_snapshot=auth.api_key.webhook_url,
        webhook_secret_encrypted_snapshot=auth.api_key.webhook_secret_encrypted,
    )
    db.add(generation)
    await db.flush()
    from app.providers.circuit import native_image_circuit_provider, native_text_circuit_provider, require_admission

    try:
        await require_admission(db, generation.id, claim=not video)
    except HTTPException as exc:
        raise _admission_error(exc, "provider_circuit") from exc
    # The image circuit must not disable unrelated Argolink products.
    image_provider = native_image_circuit_provider(model.slug) if not video else None
    if image_provider:
        try:
            await require_admission(db, generation.id, provider=image_provider)
        except HTTPException as exc:
            # Before any paid POST: APIX may safely refund and must not fall back.
            raise InferenceAdmissionError(
                503, "provider_circuit_open", failure_stage="provider_circuit",
            ) from exc
    text_provider = native_text_circuit_provider(model.slug, protocol)
    if text_provider is not None:
        try:
            await require_admission(db, generation.id, provider=text_provider)
        except HTTPException as exc:
            raise _admission_error(exc, "provider_circuit") from exc
    await apply_cost_coverage_change(
        db,
        partner,
        -coverage,
        "provider_cost_reserve",
        f"provider-cost-reserve:{generation.id}",
        generation.id,
        "Native inference procurement reserve",
        allow_negative=True,
    )
    attempt = None
    if not video:
        attempt = ProviderAttempt(
            generation_id=generation.id,
            provider="argolink",
            credential_id=credential.id if credential is not None else None,
            status="submitting",
        )
        db.add(attempt)
    await db.commit()
    logger.info(
        "generation_admitted",
        extra={
            "trace_id": generation.id,
            "generation_id": generation.id,
            "partner_id": auth.partner.id,
            "api_key_id": auth.api_key.id,
            "model_id": generation.model_id,
            "attempt_id": attempt.id if attempt else None,
        },
    )
    return generation, attempt


async def _resolve_draft_completion(db, partner_id: str, body: dict) -> dict[str, object]:
    """Translate our public draft ID to the private task ID without exposing it."""
    source_id = body["draft_task"]["id"]
    source = await db.get(Generation, source_id)
    model = body["model"]
    if (
        model not in {"seedance-2.5", KLING_PREVIEW}
        or source is None or source.partner_id != partner_id or source.model_slug != model
    ):
        raise InferenceAdmissionError(422, "invalid_draft_source", failure_stage="request_context")
    source_body = (source.request_payload or {}).get("native_body")
    created_at = source.created_at
    if getattr(created_at, "tzinfo", None) is None:
        created_at = created_at.replace(tzinfo=UTC)
    from app.infrastructure.retry import utc_now

    if (
        source.status != "completed"
        or not isinstance(source_body, dict)
        or source_body.get("draft") is not True
        or utc_now() - created_at > timedelta(days=7)
    ):
        raise InferenceAdmissionError(422, "invalid_draft_source", failure_stage="request_context")
    attempt = await db.scalar(
        select(ProviderAttempt)
        .where(
            ProviderAttempt.generation_id == source.id,
            ProviderAttempt.provider == "argolink",
            ProviderAttempt.status == "completed",
            ProviderAttempt.provider_task_id.is_not(None),
        )
        .order_by(ProviderAttempt.created_at.desc(), ProviderAttempt.id.desc())
        .limit(1)
    )
    duration = (normalized_video(source_body) if model == KLING_PREVIEW else source_body).get("duration", 5)
    lower, upper = video_duration_limits(model)
    if attempt is None or isinstance(duration, bool) or not isinstance(duration, int) or not lower <= duration <= upper:
        raise InferenceAdmissionError(422, "invalid_draft_source", failure_stage="request_context")
    if model == KLING_PREVIEW:
        # A runtime key can rotate without retaining an immutable credential ID.
        if attempt.credential_id is None:
            raise InferenceAdmissionError(422, "invalid_draft_source", failure_stage="request_context")
        # reserve() holds the tenant's row lock across this check and snapshot commit.
        # Every admitted attempt, including unknown submissions, consumes the slot.
        prior = await db.scalar(
            select(Generation.id).where(
                Generation.partner_id == partner_id,
                Generation.model_slug == model,
                Generation.request_payload["draft_source_generation_id"].as_string() == source.id,
            ).limit(1)
        )
        if prior is not None:
            raise InferenceAdmissionError(409, "draft_already_used", failure_stage="request_context")
    return {
        "generation_id": source.id,
        "credential_id": attempt.credential_id,
        "duration_seconds": duration,
        "effective_body": {
            "model": model,
            "draft_task": {"id": attempt.provider_task_id},
        },
    }


async def _existing_generation(db, partner_id, idempotency_key, request_hash, client_request_id):
    from app.inference.correlation import generation_client_request_id

    existing = await db.scalar(
        select(Generation).where(Generation.partner_id == partner_id, Generation.idempotency_key == idempotency_key)
    )
    if existing is not None and (
        (existing.request_payload or {}).get("request_hash") != request_hash
        or (client_request_id is not None and generation_client_request_id(existing) != client_request_id)
    ):
        raise InferenceAdmissionError(409, "idempotency_conflict", failure_stage="idempotency")
    return existing


def quote(protocol, body, prices, *, fx=None, trial=False, video_seconds=None, reference_count=None):
    fx = fx if fx is not None else get_settings().rub_per_usdt
    rates = {}

    def add(key, mode, resolution, unit, *, cost_override=None):
        price = next(
            (p for p in prices if p.mode == mode and p.resolution == resolution and p.billing_unit == unit), None
        )
        if price is None:
            raise HTTPException(503, "provider_temporarily_unavailable")
        procurement = price.provider_cost_usdt if cost_override is None else cost_override
        retail = retail_rate(body["model"], price, fx)
        # Check every rate individually; expensive cached/written tokens cannot
        # silently be sold below procurement just because the whole quote is positive.
        free_rate = supports_free_rate(body["model"], mode, resolution, unit)
        if (
            procurement < 0
            or retail < 0
            or (not free_rate and (procurement == 0 or retail == 0))
            or (not trial and retail < procurement * fx)
        ):
            raise HTTPException(503, "provider_temporarily_unavailable")
        observed = OBSERVATIONS["manual_procurement_review"].get(body["model"])
        if (
            protocol == "images/edits"
            and observed
            and price.provider_cost_usdt < Decimal(observed["observed_default_edit_usd"])
        ):
            raise HTTPException(503, "provider_temporarily_unavailable")
        rates[key] = {"retail": str(retail), "cost": str(procurement)}

    if protocol in TEXT_BILLING_PROTOCOLS:

        def uses_hour_cache(value):
            if isinstance(value, dict):
                if isinstance(value.get("cache_control"), dict) and value["cache_control"].get("ttl") == "1h":
                    return True
                return any(uses_hour_cache(v) for v in value.values())
            return isinstance(value, list) and any(uses_hour_cache(v) for v in value)

        if uses_hour_cache(body):
            add("cache_write_1h_tokens", "cache_write_1h_tokens", "default", "million_tokens")
        entry = MODELS[body["model"]]
        for mode in TOKEN_MODES:
            if (
                mode == "cache_write_tokens" and entry.get("explicit_token_rates")
                and "cache_write_per_million" not in entry["procurement"]
            ):
                continue
            add(mode, mode, "default", "million_tokens")
        if body.get("service_tier") in ("priority", "fast"):
            multiplier = Decimal(str(MODELS[body["model"]].get("fast_multiplier", 1)))
            rates = {
                key: {kind: str(Decimal(value) * multiplier) for kind, value in rate.items()}
                for key, rate in rates.items()
            }
        # An omitted output-token limit must not imply an enormous 2M-token
        # procurement hold. 8192 is an admission estimate, NOT an output cap;
        # the provider request remains unchanged and final billing uses usage.
        maximum = max(
            (body[k] for k in ("max_tokens", "max_completion_tokens", "max_output_tokens") if k in body),
            default=8192,
        )
        if protocol == GEMINI_PROTOCOL:
            from app.contracts.gemini import gemini_output_reserve

            maximum = gemini_output_reserve(body)
        serialized = json.dumps(body)
        opaque = has_opaque_input(body)
        input_bound = max(2_097_152, len(serialized.encode())) if opaque else len(serialized.encode()) + 4096
        if opaque:
            from app.inference.vision_reserve import verified_inline_vision_bound

            reviewed_bound = verified_inline_vision_bound(protocol, body)
            if reviewed_bound is not None:
                input_bound = min(input_bound, reviewed_bound)
        input_modes = [key for key in rates if key != "output_tokens"]
        most_expensive = max(input_modes, key=lambda k: Decimal(rates[k]["retail"]))
        max_cost = max(Decimal(rates[k]["cost"]) for k in input_modes)
        rates["input_reserve"] = {"retail": rates[most_expensive]["retail"], "cost": str(max_cost)}
        units = {"input_reserve": input_bound, "output_tokens": maximum}
        return rates, units, "default"
    if protocol.startswith("images/"):
        if MODELS[body["model"]].get("token_image") is True:
            from app.contracts.token_image import TOKEN_IMAGE_PRICE_FIELDS, validate_token_image

            validate_token_image(body)
            for mode in TOKEN_IMAGE_PRICE_FIELDS:
                add(mode, mode, "default", "million_tokens")
            # A reserve estimate, not an asserted provider token limit.
            # Settlement uses actual validated token dimensions.
            units = {
                "input_tokens": len(body["prompt"].encode()) + 4096,
                "image_output_tokens": get_settings().native_token_image_output_reserve_tokens,
            }
            return rates, units, "default"
        tiers = tuple(tier["label"] for tier in MODELS[body["model"]]["procurement"]["tiers"])
        for tier in tiers:
            add(tier, "default", tier, "generation")
        # GPT can choose output dimensions. Equal partner prices still need the
        # highest procurement reserve; actual bytes determine the final tier.
        tier = (
            max(tiers, key=lambda t: (Decimal(rates[t]["retail"]), Decimal(rates[t]["cost"])))
            if body["model"].startswith("gpt-image")
            else image_tier(body)
        )
        units = {tier: body.get("n", 1)}
        if MODELS[body["model"]]["procurement"].get("reference_image_price") is not None:
            count = len(body.get("images", [])) if reference_count is None else reference_count
            if count:
                add("reference_images", "reference_image", "default", "image_reference")
                units["reference_images"] = count
        return rates, units, tier
    video = normalized_video(body)
    resolution = (
        "1080p"
        if "draft_task" in video
        else "480p"
        if video.get("draft") is True
        else video.get("resolution", video_default_resolution(body["model"]))
    )
    video_cost = video_input_cost(body["model"], video, resolution)
    add("seconds", video_pricing_mode(video), resolution, "second", cost_override=video_cost)
    maximum = video_reserve_seconds(body)
    if video_seconds is not None:
        if isinstance(video_seconds, bool) or not isinstance(video_seconds, int) or not 1 <= video_seconds <= maximum:
            raise HTTPException(503, "provider_temporarily_unavailable")
        maximum = video_seconds
    return rates, {"seconds": maximum}, resolution
