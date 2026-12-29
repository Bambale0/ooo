from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update

from app.accounts.models import (
    ApiKey,
    ConsentAcceptance,
    Partner,
    PartnerAccountStateHistory,
    PartnerApplication,
    PartnerIdentity,
    PartnerLavaTopSurchargeHistory,
)
from app.accounts.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyRead,
    ApiKeyWebhookUpdate,
    DeletePartnerCreate,
    PartnerApplicationCreate,
    PartnerApplicationRead,
    PartnerLavaTopSurchargeExemptionRead,
    PartnerLavaTopSurchargeExemptionUpdate,
    PartnerRead,
    PartnerStatusUpdate,
    RejectApplicationCreate,
    TransferTelegramCreate,
)
from app.api.dependencies import DbSession, require_admin
from app.infrastructure.config import get_settings
from app.infrastructure.security import create_api_key, encrypt_secret, hash_secret
from app.providers.models import PartnerProviderCredentialBinding, ProviderCredential
from app.webhooks.security import validate_public_webhook_url

router = APIRouter()


def _application_partner(application: PartnerApplication):
    # NULL Telegram IDs must never match another independent Yandex account.
    return (
        Partner.telegram_id == application.telegram_id if application.telegram_id is not None
        else Partner.application_id == application.id
    )


@router.post(
    "/applications",
    response_model=PartnerApplicationRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin)],
)
async def submit_application(payload: PartnerApplicationCreate, db: DbSession) -> PartnerApplication:
    from app.telegram.service import lock_dialog

    await lock_dialog(db, payload.telegram_id)
    if not payload.accepted_terms or not payload.accepted_privacy_policy:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="consent_required")

    existing = await db.execute(
        select(PartnerApplication).where(
            PartnerApplication.telegram_id == payload.telegram_id,
            PartnerApplication.status == "pending",
        )
    )
    pending = existing.scalar_one_or_none()
    if pending is not None:
        return pending

    application_data = payload.model_dump(exclude={"accepted_terms", "accepted_privacy_policy"})
    application = PartnerApplication(**application_data)
    db.add(application)
    await db.flush()
    db.add_all(
        [
            ConsentAcceptance(
                telegram_id=application.telegram_id,
                partner_application_id=application.id,
                document_type="terms",
                document_version=application.terms_version,
            ),
            ConsentAcceptance(
                telegram_id=application.telegram_id,
                partner_application_id=application.id,
                document_type="privacy_policy",
                document_version=application.privacy_policy_version,
            ),
        ]
    )
    await db.refresh(application)
    return application


@router.get(
    "/applications",
    response_model=list[PartnerApplicationRead],
    dependencies=[Depends(require_admin)],
)
async def list_applications(db: DbSession) -> list[PartnerApplication]:
    result = await db.execute(select(PartnerApplication).order_by(PartnerApplication.created_at.desc()))
    return list(result.scalars().all())


@router.post(
    "/applications/{application_id}/approve",
    response_model=PartnerRead,
    dependencies=[Depends(require_admin)],
)
async def approve_application(application_id: str, db: DbSession) -> Partner:
    return await _activate_application(
        application_id,
        db,
        require_provider_credential=True,
        require_dedicated_argolink_credential=True,
        reason="application_approved",
    )


async def auto_activate_application(
    application_id: str, db: DbSession, *, acquisition: dict | None = None,
) -> Partner:
    """Activate a self-service application without an administrator gate."""
    from app.providers.key_pool import lock_key_hashes, provision_application_key, provision_shared_registration_key
    from app.providers.service import get_active_provider_credential

    application = await db.get(PartnerApplication, application_id, with_for_update=True)
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="application_not_found")
    await lock_key_hashes(db, [hash_secret(f"partner-registration:{application.registration_identity}")])
    existing_partner = await db.scalar(
        select(Partner)
        .where(_application_partner(application), Partner.status != "deleted")
        .with_for_update()
    )
    if existing_partner is not None:
        existing_credential = await get_active_provider_credential(db, existing_partner.id, "argolink")
        if existing_credential is None:
            # Pool keys are only for genuinely new registrations. Existing
            # legacy partners require an explicit admin credential workflow.
            raise HTTPException(409, "existing_partner_requires_manual_provider_credential")
    async def finalize(partner: Partner) -> Partner:
        if existing_partner is None and acquisition is not None:
            from app.acquisition.context import bind_new_partner

            await bind_new_partner(db, partner, acquisition, channel="telegram" if application.telegram_id else "web")
        return partner

    if get_settings().argolink_registration_shared_pool_item_id:
        # Existing partners keep their current route; only a genuinely new account
        # receives the shared binding. A repeated application cannot drain a pool.
        credential = await provision_shared_registration_key(db) if existing_partner is None else None
        partner = await _activate_application(
            application_id,
            db,
            require_provider_credential=False,
            require_dedicated_argolink_credential=(
                True if existing_partner is None else existing_partner.requires_dedicated_argolink_credential
            ),
            reason="application_auto_approved",
        )
        if credential is not None:
            db.add(PartnerProviderCredentialBinding(partner_id=partner.id, credential_id=credential.id))
            await db.flush()
        return await finalize(partner)
    await provision_application_key(db, application_id)
    partner = await _activate_application(
        application_id,
        db,
        require_provider_credential=True,
        require_dedicated_argolink_credential=True,
        reason="application_auto_approved",
    )
    return await finalize(partner)


async def _activate_application(
    application_id: str,
    db: DbSession,
    *,
    require_provider_credential: bool,
    require_dedicated_argolink_credential: bool,
    reason: str,
) -> Partner:
    application = await db.get(PartnerApplication, application_id, with_for_update=True)
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="application_not_found")
    if application.status != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="application_already_decided")

    if require_provider_credential:
        provider_key_result = await db.execute(
            select(ProviderCredential).where(
                ProviderCredential.provider == "argolink",
                ProviderCredential.partner_application_id == application.id,
                ProviderCredential.is_active.is_(True),
                ProviderCredential.encrypted_api_key.is_not(None),
            )
        )
        if provider_key_result.scalar_one_or_none() is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="required_provider_key_missing")

    existing = await db.execute(
        select(Partner).where(_application_partner(application), Partner.status != "deleted")
    )
    partner = existing.scalar_one_or_none()
    if partner is None:
        partner = Partner(
            application_id=application.id,
            telegram_id=application.telegram_id,
            company_name=application.company_name,
            project_name=application.project_name,
            requires_dedicated_argolink_credential=require_dedicated_argolink_credential,
            minimum_gross_margin=get_settings().new_partner_min_gross_margin,
        )
        db.add(partner)
        await db.flush()
        db.add(
            PartnerAccountStateHistory(
                partner_id=partner.id,
                from_status=None,
                to_status="active",
                reason=reason,
            )
        )
    elif require_dedicated_argolink_credential:
        partner.requires_dedicated_argolink_credential = True
    for provider, subject in (("yandex", application.yandex_subject), ("github", application.github_subject)):
        if subject is None:
            continue
        identity = await db.scalar(select(PartnerIdentity).where(
            PartnerIdentity.provider == provider, PartnerIdentity.subject == subject,
        ))
        if identity is None:
            db.add(PartnerIdentity(partner_id=partner.id, provider=provider, subject=subject))
        elif identity.partner_id != partner.id:
            raise HTTPException(409, "identity_already_linked")
    from app.referrals.service import claim_partner_attribution

    await claim_partner_attribution(db, partner)
    from app.catalog.pricing import snapshot_partner_prices

    await snapshot_partner_prices(db, partner.id)
    application.status = "approved"
    await db.execute(
        update(ConsentAcceptance)
        .where(ConsentAcceptance.partner_application_id == application.id)
        .values(partner_id=partner.id)
    )
    await db.execute(
        update(ProviderCredential)
        .where(
            ProviderCredential.partner_application_id == application.id,
            ProviderCredential.is_active.is_(True),
        )
        .values(partner_id=partner.id)
    )
    if require_dedicated_argolink_credential:
        from app.providers.key_pool import bind_claimed_key_to_partner

        await bind_claimed_key_to_partner(db, application.id, partner.id)
    await db.flush()
    await db.refresh(partner)
    return partner


@router.post(
    "/applications/{application_id}/reject",
    response_model=PartnerApplicationRead,
    dependencies=[Depends(require_admin)],
)
async def reject_application(
    application_id: str,
    payload: RejectApplicationCreate,
    db: DbSession,
) -> PartnerApplication:
    application = await db.get(PartnerApplication, application_id, with_for_update=True)
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="application_not_found")
    if application.status != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="application_already_decided")
    application.status = "rejected"
    application.rejection_reason = payload.reason
    await db.flush()
    await db.refresh(application)
    return application


@router.post(
    "/partners/{partner_id}/api-keys",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin)],
)
async def create_partner_api_key(partner_id: str, payload: ApiKeyCreate, db: DbSession) -> ApiKeyCreated:
    partner = await db.get(Partner, partner_id, with_for_update=True)
    if partner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="partner_not_found")
    if partner.status != "active":
        raise HTTPException(409, "partner_not_active")
    token, token_hash = create_api_key()
    api_key = ApiKey(
        partner_id=partner.id,
        name=payload.name,
        key_hash=token_hash,
        key_prefix=token[:8],
    )
    db.add(api_key)
    await db.flush()
    await db.refresh(api_key)
    return ApiKeyCreated(id=api_key.id, name=api_key.name, key_prefix=api_key.key_prefix, api_key=token)


@router.get(
    "/partners/{partner_id}/api-keys",
    response_model=list[ApiKeyRead],
    dependencies=[Depends(require_admin)],
)
async def list_partner_api_keys(partner_id: str, db: DbSession) -> list[ApiKey]:
    result = await db.execute(select(ApiKey).where(ApiKey.partner_id == partner_id))
    return list(result.scalars().all())


@router.post(
    "/partners/{partner_id}/api-keys/{api_key_id}/revoke",
    response_model=ApiKeyRead,
    dependencies=[Depends(require_admin)],
)
async def revoke_partner_api_key(partner_id: str, api_key_id: str, db: DbSession) -> ApiKey:
    api_key = await db.get(ApiKey, api_key_id)
    if api_key is None or api_key.partner_id != partner_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="api_key_not_found")
    api_key.is_active = False
    await db.flush()
    await db.refresh(api_key)
    return api_key


@router.put(
    "/partners/{partner_id}/api-keys/{api_key_id}/webhook",
    response_model=ApiKeyRead,
    dependencies=[Depends(require_admin)],
)
async def update_partner_api_key_webhook(
    partner_id: str,
    api_key_id: str,
    payload: ApiKeyWebhookUpdate,
    db: DbSession,
) -> ApiKey:
    api_key = await db.get(ApiKey, api_key_id)
    if api_key is None or api_key.partner_id != partner_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="api_key_not_found")

    if payload.webhook_url is None:
        api_key.webhook_url = None
        api_key.webhook_secret_encrypted = None
    else:
        await validate_public_webhook_url(payload.webhook_url)
        api_key.webhook_url = payload.webhook_url
        if payload.webhook_secret:
            master_key = get_settings().provider_credentials_master_key
            if not master_key:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="webhook_secret_encryption_not_configured",
                )
            api_key.webhook_secret_encrypted = encrypt_secret(payload.webhook_secret, master_key)
        elif payload.webhook_secret is not None:
            api_key.webhook_secret_encrypted = None

    await db.flush()
    await db.refresh(api_key)
    return api_key


@router.post(
    "/partners/{partner_id}/delete",
    response_model=PartnerRead,
    dependencies=[Depends(require_admin)],
)
async def delete_partner(
    partner_id: str,
    payload: DeletePartnerCreate,
    db: DbSession,
) -> Partner:
    partner = await db.get(Partner, partner_id, with_for_update=True)
    if partner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="partner_not_found")
    if partner.status == "deleted":
        return partner
    if Decimal(partner.balance_rub) < Decimal("0.00"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="negative_balance_delete_forbidden")
    previous_status = partner.status
    partner.status = "deleted"
    if partner.telegram_id is not None:
        partner.telegram_id = "deleted:" + partner.id
    partner.company_name = "Удалённый аккаунт"
    partner.project_name = "Удалённый аккаунт"
    partner.payment_email = None
    db.add(
        PartnerAccountStateHistory(
            partner_id=partner.id,
            from_status=previous_status,
            to_status="deleted",
            reason=payload.reason,
        )
    )
    await db.execute(update(ApiKey).where(ApiKey.partner_id == partner.id).values(is_active=False))
    await db.flush()
    await db.refresh(partner)
    return partner


@router.post("/partners/{partner_id}/telegram", response_model=PartnerRead, dependencies=[Depends(require_admin)])
async def transfer_telegram(partner_id: str, payload: TransferTelegramCreate, db: DbSession) -> Partner:
    from app.telegram.service import lock_dialog

    await lock_dialog(db, payload.telegram_id)
    partner = await db.get(Partner, partner_id, with_for_update=True)
    if partner is None or partner.status == "deleted":
        raise HTTPException(404, "partner_not_found")
    if partner.telegram_id == payload.telegram_id:
        return partner
    occupied = (
        await db.execute(select(Partner.id).where(Partner.telegram_id == payload.telegram_id))
    ).scalar_one_or_none()
    if occupied:
        raise HTTPException(409, "telegram_id_already_assigned")
    old = partner.telegram_id
    partner.telegram_id = payload.telegram_id
    await db.execute(
        update(ProviderCredential)
        .where(ProviderCredential.partner_id == partner.id)
        .values(registration_telegram_id=payload.telegram_id)
    )
    db.add(
        PartnerAccountStateHistory(
            partner_id=partner.id,
            from_status=partner.status,
            to_status=partner.status,
            reason=f"telegram_transfer:{old}->{payload.telegram_id}: {payload.reason}",
        )
    )
    await db.flush()
    return partner


@router.post("/partners/{partner_id}/status", response_model=PartnerRead, dependencies=[Depends(require_admin)])
async def change_partner_status(partner_id: str, payload: PartnerStatusUpdate, db: DbSession) -> Partner:
    partner = await db.get(Partner, partner_id, with_for_update=True)
    if partner is None or partner.status == "deleted":
        raise HTTPException(404, "partner_not_found")
    new_status = "active" if payload.enabled else "disabled"
    if partner.status != new_status:
        db.add(
            PartnerAccountStateHistory(
                partner_id=partner.id, from_status=partner.status, to_status=new_status, reason=payload.reason
            )
        )
        partner.status = new_status
        await db.flush()
    return partner


@router.put(
    "/partners/{partner_id}/lava-top-surcharge-exemption",
    response_model=PartnerLavaTopSurchargeExemptionRead,
    dependencies=[Depends(require_admin)],
)
async def set_partner_lava_top_surcharge_exemption(
    partner_id: str,
    payload: PartnerLavaTopSurchargeExemptionUpdate,
    db: DbSession,
) -> PartnerLavaTopSurchargeExemptionRead:
    """Change only future Lava.top checkout charges for one partner."""
    partner = await db.get(Partner, partner_id, with_for_update=True)
    if partner is None or partner.status == "deleted":
        raise HTTPException(404, "partner_not_found")
    if partner.lava_top_surcharge_exempt != payload.exempt:
        db.add(PartnerLavaTopSurchargeHistory(
            partner_id=partner.id,
            old_exempt=partner.lava_top_surcharge_exempt,
            new_exempt=payload.exempt,
            actor="admin_api",
            reason=payload.reason,
        ))
        partner.lava_top_surcharge_exempt = payload.exempt
        await db.flush()
    return PartnerLavaTopSurchargeExemptionRead(partner_id=partner.id, exempt=partner.lava_top_surcharge_exempt)
