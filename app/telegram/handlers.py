"""Cabinet navigation and conversational input. No raw SQL/user markup."""

from uuid import UUID

from aiogram.types import FSInputFile
from fastapi import HTTPException
from sqlalchemy import delete, select

from app.accounts.models import ApiKey, PartnerApplication
from app.accounts.router import (
    auto_activate_application,
    create_partner_api_key,
    submit_application,
    update_partner_api_key_webhook,
)
from app.accounts.schemas import ApiKeyCreate, ApiKeyWebhookUpdate, PartnerApplicationCreate
from app.billing.history import final_generation_charge, partner_transactions
from app.billing.safe_to_withdraw import calculate_safe_to_withdraw
from app.generations.models import Generation
from app.infrastructure.config import get_settings
from app.infrastructure.urls import docs_url
from app.payments.crypto_pay import get_crypto_pay_client
from app.payments.models import PaymentInvoice
from app.payments.schemas import normalize_buyer_email
from app.payments.service import get_partner_payment, refresh_configured_invoice
from app.support.models import SupportAttachment, SupportTicket
from app.support.service import append_message, attachment_for, get_ticket, ticket_messages
from app.telegram.actions import confirm_action
from app.telegram.i18n import current_locale, t
from app.telegram.models import BotNotification
from app.telegram.service import is_admin, new_action, notify, partner_for
from app.telegram.ui import format_msk, home_keyboard, keyboard, show, status_label, transaction_label


def actor(event) -> str:
    return str(event.from_user.id)


def reset(dialog) -> None:
    dialog.state, dialog.data = "menu", {}


async def ask_confirmation(event, db, kind: str, payload: dict, label: str) -> None:
    action = await new_action(db, actor(event), kind, payload)
    await db.commit()
    await show(event, label, keyboard((t('button.confirm'), f"confirm:{action.id}")))


async def registration_documents(event, dialog) -> None:
    settings = get_settings()
    reset(dialog)
    buttons = [(t('button.development_icon'), "dev:start")]
    if is_admin(actor(event)):
        buttons.append(("Администратор", "admin_menu"))
    if not settings.terms_url or not settings.privacy_policy_url:
        await show(
            event,
            t('onboarding.wait'),
            keyboard(*buttons, back=None),
        )
        return
    dialog.state, dialog.data = "consent", {"legal_version": settings.legal_document_version}
    await show(
        event,
        t('onboarding.docs' , settings.legal_document_version),
        keyboard(
            (t('button.terms'), settings.terms_url),
            (t('button.privacy'), settings.privacy_policy_url),
            (t('button.consent'), "accept_legal"),
            *buttons, back=None,
        ),
    )


async def activate_application_and_issue_key(db, application: PartnerApplication):
    # Savepoint rollback expires ORM attributes; keep a scalar for safe alerts.
    application_id = application.id
    try:
        # Pool assignment, partner activation, and internal key creation are
        # one savepoint. A handled provisioning failure must roll the pool row
        # back to available before the durable admin notification is written.
        async with db.begin_nested():
            from app.acquisition.context import load_context

            attribution = await load_context(telegram_id=application.telegram_id) if application.telegram_id else None
            partner = await auto_activate_application(
                application_id, db, **({"acquisition": attribution} if attribution else {}),
            )
            api_key = await create_partner_api_key(
                partner.id,
                ApiKeyCreate(name="Автоматический ключ"),
                db,
            )
    except HTTPException as exc:
        if str(exc.detail) not in {
            "provider_key_pool_empty",
            "provider_key_pool_unavailable",
            "provider_key_pool_configuration_invalid",
            "provider_key_pool_duplicate",
            "provider_credentials_encryption_not_configured",
            "provider_key_invalid",
            "provider_key_mode_unsupported",
            "provider_key_registration_budget_exhausted",
            "existing_partner_requires_manual_provider_credential",
        }:
            raise
        existing_partner = str(exc.detail) == "existing_partner_requires_manual_provider_credential"
        budget_exhausted = str(exc.detail) == "provider_key_registration_budget_exhausted"
        blocker_keys = {
            f"argolink-key-pool-depleted:{application_id}",
            f"argolink-key-registration-budget:{application_id}",
            f"registration-invite-required:{application_id}",
            f"existing-partner-key-blocked:{application_id}",
        }
        current_blocker = (
            f"existing-partner-key-blocked:{application_id}"
            if existing_partner
            else (
                f"argolink-key-registration-budget:{application_id}"
                if budget_exhausted
                else f"argolink-key-pool-depleted:{application_id}"
            )
        )
        await db.execute(
            delete(BotNotification).where(
                BotNotification.dedupe_key.in_(blocker_keys - {current_blocker}),
                BotNotification.sent_at.is_(None),
            )
        )
        await notify(
            db,
            get_settings().admin_telegram_id,
            (
                f"Заявка {application_id} относится к существующему партнёру; автоматическая выдача ключа запрещена."
                if existing_partner
                else (
                    f"Новая заявка {application_id} ожидает: достигнут глобальный лимит автоматических регистраций."
                    if budget_exhausted
                    else f"Новая заявка {application_id} ожидает: настроенный маршрут регистрации недоступен."
                )
            ),
            current_blocker,
        )
        return "existing_partner" if existing_partner else "budget" if budget_exhausted else None
    await db.execute(
        delete(BotNotification).where(
            BotNotification.dedupe_key.in_(
                (
                    f"argolink-key-pool-depleted:{application_id}",
                    f"argolink-key-registration-budget:{application_id}",
                    f"registration-invite-required:{application_id}",
                    f"existing-partner-key-blocked:{application_id}",
                )
            ),
            BotNotification.sent_at.is_(None),
        )
    )
    await notify(
        db,
        get_settings().admin_telegram_id,
        f"Новый партнёр подключён автоматически: {partner.id}, заявка {application_id}.",
        f"application-auto-approved:{application_id}",
    )
    return partner, api_key


async def registration_consent_is_current(event, dialog) -> bool:
    settings = get_settings()
    if (dialog.data.get("legal_version") != settings.legal_document_version
            or not settings.terms_url or not settings.privacy_policy_url):
        await registration_documents(event, dialog)
        return False
    return True


async def finish_registration(event, db, dialog, *, company: str, project: str) -> None:
    app = await submit_application(
        PartnerApplicationCreate(
            telegram_id=actor(event),
            company_name=company,
            project_name=project,
            accepted_terms=True,
            accepted_privacy_policy=True,
            terms_version=dialog.data["legal_version"],
            privacy_policy_version=dialog.data["legal_version"],
        ),
        db,
    )
    result = await activate_application_and_issue_key(db, app)
    reset(dialog)
    if result == "existing_partner":
        await db.commit()
        await show(
            event,
            t('onboarding.existing'),
            keyboard(back=None),
        )
        return
    if result == "budget":
        await db.commit()
        await show(
            event,
            t('onboarding.limit'),
            keyboard(back=None),
        )
        return
    if result is None:
        await db.commit()
        await show(
            event,
            t('onboarding.waiting'),
            keyboard(back=None),
        )
        return
    _, api_key = result
    await db.commit()
    await show(
        event,
        t('onboarding.ready' , api_key.api_key),
        keyboard((t('button.cabinet'), "main_menu"), back=None),
    )


async def home(event, db, dialog) -> None:
    if dialog.state == "admin_application_key":
        from app.telegram.admin_applications import cancel_approvals

        await cancel_approvals(db, actor(event), dialog.data["application_id"])
    reset(dialog)
    partner = await partner_for(db, actor(event))
    if partner:
        await show(
            event,
            t('home.welcome' , partner.balance_rub),
            home_keyboard(admin=is_admin(actor(event))),
            parse_mode="HTML",
        )
    else:
        pending = (
            (
                await db.execute(
                    select(PartnerApplication).where(
                        PartnerApplication.telegram_id == actor(event), PartnerApplication.status == "pending"
                    )
                )
            )
            .scalars()
            .first()
        )
        if not pending:
            await registration_documents(event, dialog)
            return
        result = await activate_application_and_issue_key(db, pending)
        if result == "existing_partner":
            await db.commit()
            await show(
                event,
                t('onboarding.existing'),
                keyboard(back=None),
            )
            return
        if result == "budget":
            await db.commit()
            await show(
                event,
                t('onboarding.limit'),
                keyboard(back=None),
            )
            return
        if result is None:
            await db.commit()
            await show(
                event,
                t('onboarding.waiting'),
                keyboard(back=None),
            )
            return
        _, api_key = result
        await db.commit()
        await show(
            event,
            t('onboarding.recovered' , api_key.api_key),
            keyboard((t('button.cabinet'), "main_menu"), back=None),
        )


async def handle_callback(event, db, dialog) -> None:
    data = event.data or ""
    user = actor(event)
    if data.startswith("admin_") and not is_admin(user):
        raise HTTPException(403, "admin_required")
    if dialog.state == "admin_application_key" and not data.startswith("confirm:"):
        from app.telegram.admin_applications import cancel_approvals

        await cancel_approvals(db, user, dialog.data["application_id"])
        reset(dialog)
    if data == "main_menu":
        await home(event, db, dialog)
        return
    if data.startswith("dev:"):
        from app.telegram.development import handle_callback as development_callback

        await development_callback(event, db, dialog, data)
        return
    if data.startswith("confirm:"):
        reset(dialog)
        await confirm_action(event, db, user, str(UUID(data.split(":", 1)[1])))
        return
    if data == "register":
        await home(event, db, dialog)
        return
    if data == "registration_skip":
        if dialog.state not in {"register_company", "register_project"}:
            # Stale/repeated taps must not edit a screen that just revealed a key.
            return
        if not await registration_consent_is_current(event, dialog):
            return
        company = dialog.data["company"] if dialog.state == "register_project" else "Не указано"
        await finish_registration(event, db, dialog, company=company, project="Не указано")
        return
    if data == "accept_legal":
        if dialog.state != "consent" or dialog.data.get("legal_version") != get_settings().legal_document_version:
            raise HTTPException(409, "consent_required")
        dialog.state = "register_company"
        await show(
            event,
            t('onboarding.company'),
            keyboard((t('button.skip'), "registration_skip")),
        )
        return
    if data.startswith("admin_"):
        await admin_callback(event, db, dialog, data)
        return
    partner = await partner_for(db, user)
    if not partner:
        raise HTTPException(403, "account_unavailable")
    if data.startswith("onb:"):
        from app.telegram.onboarding import handle_callback as onboarding_callback

        await onboarding_callback(event, db, data)
        return
    if data == "more_menu":
        from app.onboarding.navigation import label as onboarding_label
        from app.onboarding.service import can_access_onboarding

        extra = [(onboarding_label("title", current_locale()), "onb:open")] if (
            await can_access_onboarding(db, partner.id)
        ) else []
        await show(
            event,
            t('menu.more'),
            keyboard(
                (t('button.my_requests'), "dev:my"),
                (t('button.legal'), "legal_documents"),
                (t('button.settings'), "settings"),
                (t('button.docs_icon'), "docs"),
                *extra,
            ),
        )
        return
    if data == "referrals":
        from app.referrals.telegram import show_program

        await show_program(event, db, partner)
        return
    if data in {"legal_documents", "legal_accept_current"}:
        from app.telegram.legal import accept_current

        settings = get_settings()
        if not settings.terms_url or not settings.privacy_policy_url:
            raise HTTPException(503, "legal_not_configured")
        if data == "legal_accept_current":
            if dialog.state != "legal_review" or dialog.data.get("version") != settings.legal_document_version:
                raise HTTPException(409, "consent_required")
            await accept_current(db, partner)
            reset(dialog)
            await show(event, t('legal.saved'))
        else:
            dialog.state, dialog.data = "legal_review", {"version": settings.legal_document_version}
            await show(
                event,
                t('legal.review' , settings.legal_document_version),
                keyboard(
                    (t('button.terms_short'), settings.terms_url),
                    (t('button.privacy'), settings.privacy_policy_url),
                    (t('button.consent'), "legal_accept_current"),
                ),
            )
    elif data == "trials":
        from app.catalog.models import Model
        from app.telegram.models import TrialEntitlement

        used = await db.get(TrialEntitlement, user)
        remaining = 2 - used.used if used else 2
        models = (
            await db.execute(
                select(Model).where(Model.modality == "video", Model.status == "production").order_by(Model.slug)
            )
        ).scalars()
        buttons = [(m.name, f"trial_model:{m.id}") for m in models] if remaining else []
        await show(
            event,
            t('trial.choose' , remaining),
            keyboard(*buttons),
        )
    elif data.startswith("trial_model:"):
        from app.catalog.models import Model

        model = await db.get(Model, str(UUID(data.split(":")[1])))
        if not model or model.modality != "video" or model.status != "production":
            raise HTTPException(404, "model_not_available")
        dialog.state, dialog.data = "trial_prompt", {"model": model.slug}
        await show(
            event,
            t('trial.prompt' , model.name),
        )
    elif data == "balance":
        reset(dialog)
        lava_top_enabled = get_settings().payment_provider == "lava_top"
        payment_method = t('balance.sbp') if lava_top_enabled else t('balance.crypto')
        balance_buttons = [(t('button.topup'), "topup"), (t('button.invoices'), "payments:0")]
        if lava_top_enabled:
            balance_buttons.append((t('button.change_email'), "payment_email"))
        lava_fee_text = ""
        if lava_top_enabled and get_settings().lava_top_surcharge_rate > 0:
            lava_fee_text = (
                t('balance.surcharge_exempt')
                if partner.lava_top_surcharge_exempt
                else (
                    t('balance.surcharge', get_settings().lava_top_surcharge_rate * 100)
                )
            )
        await show(
            event,
            t('balance.cash', partner.balance_rub)
            + (
                t('balance.credit_and_floor', partner.credit_limit_rub)
                if partner.credit_limit_rub else ""
            )
            + t('balance.available', partner.available_balance_rub)
            + (
                t('balance.email', partner.payment_email)
                if lava_top_enabled and partner.payment_email
                else ""
            )
            + t('balance.minimum')
            + t('balance.invoice', payment_method)
            + lava_fee_text
            + t('balance.auto')
            + t('balance.history')
            + t('balance.refresh'),
            keyboard(*balance_buttons),
        )
    elif data == "topup":
        if get_settings().payment_provider == "lava_top":
            if partner.payment_email:
                dialog.state, dialog.data = "topup", {"buyer_email": partner.payment_email}
                await show(
                    event,
                    t('topup.saved_email' , partner.payment_email),
                    keyboard((t('button.change_email'), "payment_email")),
                )
            else:
                dialog.state, dialog.data = "topup_email", {}
                await show(
                    event,
                    t('topup.ask_email'),
                )
        else:
            dialog.state, dialog.data = "topup", {}
            await show(
                event, t('topup.amount'),
            )
    elif data == "payment_email":
        dialog.state, dialog.data = "payment_email", {}
        await show(
            event,
            t('topup.change_email'),
        )
    elif data.startswith("payments:"):
        page = page_number(data)
        rows = (
            (
                await db.execute(
                    select(PaymentInvoice)
                    .where(PaymentInvoice.partner_id == partner.id)
                    .order_by(PaymentInvoice.created_at.desc())
                    .offset(page * 4)
                    .limit(5)
                )
            )
            .scalars()
            .all()
        )
        buttons = [(f"{r.requested_rub:.2f} ₽ · {status_label(r.status)}", f"payment:{r.id}") for r in rows[:4]]
        navigation(buttons, "payments", page, len(rows) > 4)
        await show(
            event,
            t('payment.list')
            if rows else t('payment.empty'),
            keyboard(*buttons),
        )
    elif data.startswith("payment:"):
        payment = await get_partner_payment(db, payment_id=str(UUID(data.split(":")[1])), partner_id=partner.id)
        payment = await refresh_configured_invoice(
            db,
            payment_id=payment.id,
            partner=partner,
            crypto_client=get_crypto_pay_client() if payment.provider == "crypto_pay" else None,
        )
        buttons = [(t('button.refresh'), f"payment:{payment.id}")]
        if payment.status == "active":
            if payment.invoice_url:
                buttons.append((t('button.pay'), payment.invoice_url))
            if payment.provider == "crypto_pay":
                buttons.append((t('button.cancel_invoice'), f"payment_cancel:{payment.id}"))
        from app.payments.methods import checkout_label, invoice_method
        from app.telegram.payment_methods import method_label

        destination = method_label(invoice_method(payment))
        await show(
            event,
            t(
                "payment.details", payment.id, payment.requested_rub, checkout_label(payment),
                status_label(payment.status), destination,
            ),
            keyboard(*buttons),
        )
    elif data.startswith("payment_cancel:"):
        payment = await get_partner_payment(db, payment_id=str(UUID(data.split(":")[1])), partner_id=partner.id)
        await ask_confirmation(
            event,
            db,
            "invoice_cancel",
            {"partner_id": partner.id, "payment_id": payment.id},
            t('payment.cancel_confirm' , payment.requested_rub),
        )
    elif data.startswith("history:"):
        page = page_number(data)
        rows = await partner_transactions(db, partner.id, page=page)
        lines = []
        for row in rows[:8]:
            model = f" · {row.model_slug}" if row.model_slug else ""
            identifier = (
                f"Generation UUID: {row.generation_id}" if row.generation_id else t('history.transaction_id', row.id)
            )
            lines.append(
                f"{format_msk(row.created_at, '%d.%m %H:%M')} · {transaction_label(row.operation_type)}{model} · "
                f"{row.amount_rub:+.2f} ₽\n{identifier}"
            )
        buttons = [(t('button.uuid'), "search_prompt")]
        navigation(buttons, "history", page, len(rows) > 8)
        await show(
            event, t('history.view')
            + ("\n".join(lines) or t('history.empty')),
            keyboard(*buttons),
        )
    elif data == "search_prompt":
        dialog.state, dialog.data = "search", {}
        await show(event, t('history.search'))
    elif data.startswith("api_keys:"):
        reset(dialog)
        page = page_number(data)
        rows = (
            (
                await db.execute(
                    select(ApiKey)
                    .where(ApiKey.partner_id == partner.id, ApiKey.is_active.is_(True))
                    .order_by(ApiKey.created_at.desc())
                    .offset(page * 4)
                    .limit(5)
                )
            )
            .scalars()
            .all()
        )
        buttons = [(f"{r.name[:40]} · {r.key_prefix}…", f"key:{r.id}") for r in rows[:4]]
        buttons.append((t('button.create_key'), "key_create"))
        navigation(buttons, "api_keys", page, len(rows) > 4)
        await show(
            event,
            (t('key.active') if rows else t('key.empty'))
            + t('key.help'),
            keyboard(*buttons),
        )
    elif data == "key_create":
        dialog.state, dialog.data = "key_name", {}
        await show(event, t('key.name'))
    elif data.startswith(("key:", "key_revoke:", "key_webhook:")):
        key = await db.get(ApiKey, str(UUID(data.split(":")[1])))
        if not key or key.partner_id != partner.id or not key.is_active:
            raise HTTPException(404, "api_key_not_found")
        if data.startswith("key_revoke:"):
            await ask_confirmation(
                event,
                db,
                "key_revoke",
                {"partner_id": partner.id, "key_id": key.id},
                t('key.revoke' , key.name),
            )
        elif data.startswith("key_webhook:"):
            dialog.state, dialog.data = "webhook", {"key_id": key.id}
            await show(
                event,
                t('key.webhook'),
            )
        else:
            await show(
                event,
                f"{key.name}\n{key.key_prefix}…\nWebhook: {key.webhook_url or 'не задан'}",
                keyboard(
                    ("Webhook", f"key_webhook:{key.id}"),
                    (t("button.revoke"), f"key_revoke:{key.id}"), back="api_keys:0",
                ),
            )
    elif data == "settings":
        await show(event, t('settings.home'),
                   keyboard((t('button.docs'), "docs"), (t('button.delete'), "delete")))
    elif data == "docs":
        url = docs_url("?lang=en" if current_locale() == "en" else "", legacy_path="/guide")
        await show(event, t('docs.home')
                   + url,
                   keyboard((t("button.select_model"), "docs_models:0"),
                            (t("button.open_web_docs"), url),
                            (t("button.migration_guide"), f"{url}#migration")))
    elif data.startswith(("docs_models:", "docs_model:", "docs_pdf:", "docs_agent:")):
        from app.telegram.model_docs import model_docs_callback

        await model_docs_callback(event, db, data, partner.id)
    elif data == "delete":
        await ask_confirmation(
            event,
            db,
            "delete",
            {"partner_id": partner.id},
            t('settings.delete_confirm' , partner.balance_rub),
        )
    elif data.startswith(("support", "ticket:", "attachment:")):
        await support_callback(event, db, dialog, data, partner)
    else:
        await home(event, db, dialog)


def page_number(data: str) -> int:
    value = data.rsplit(":", 1)[1]
    if not value.isascii() or not value.isdigit() or len(value) > 6:
        raise ValueError("invalid page")
    return int(value)


def navigation(buttons: list, prefix: str, page: int, more: bool) -> None:
    if page:
        buttons.append((t('button.previous'), f"{prefix}:{page - 1}"))
    if more:
        buttons.append((t('button.next'), f"{prefix}:{page + 1}"))


async def support_callback(event, db, dialog, data: str, partner=None) -> None:
    admin = is_admin(actor(event)) and data.startswith("admin_")
    if data in {"support", "admin_support"} or data.startswith(("support_page:", "admin_support_page:")):
        page = page_number(data) if ":" in data else 0
        query = select(SupportTicket)
        if not admin:
            query = query.where(SupportTicket.partner_id == partner.id)
        rows = (
            (await db.execute(query.order_by(SupportTicket.created_at.desc()).offset(page * 4).limit(5)))
            .scalars()
            .all()
        )
        buttons = [
            (f"{status_label(t.status)} · {t.subject[:38]}", f"{'admin_' if admin else ''}ticket:{t.id}:0")
            for t in rows[:4]
        ]
        if not admin:
            buttons.append((t('button.new_ticket'), "support_new"))
        navigation(buttons, "admin_support_page" if admin else "support_page", page, len(rows) > 4)
        reset(dialog)
        await show(event, (t('support.list') if rows else t('support.empty'))
                   + t('support.list_help'), keyboard(*buttons))
    elif data == "support_new":
        dialog.state, dialog.data = "support_subject", {}
        await show(
            event,
            t('support.subject'),
        )
    elif data.startswith(("ticket:", "admin_ticket:")):
        _, ticket_id, page_value = data.split(":")
        ticket = await get_ticket(db, str(UUID(ticket_id)), actor(event))
        page = page_number("page:" + page_value)
        rows = await ticket_messages(db, ticket.id, page * 4)
        lines = [t('support.ticket', ticket.id, ticket.subject, status_label(ticket.status))]
        buttons = []
        for row in reversed(rows[:4]):
            lines.append(f"{t('button.support') if row.sender_type == 'admin' else t("support.you")}: {row.text[:650]}")
            attachments = (
                (await db.execute(select(SupportAttachment).where(SupportAttachment.message_id == row.id)))
                .scalars()
                .all()
            )
            buttons.extend(
                (
                    t("support.file", item.file_name[:35]),
                    f"{'admin_' if is_admin(actor(event)) else ''}attachment:{item.id}",
                )
                for item in attachments
            )
        prefix = "admin_ticket" if is_admin(actor(event)) else "ticket"
        if page:
            buttons.append((t('support.newer'), f"{prefix}:{ticket.id}:{page - 1}"))
        if len(rows) > 4:
            buttons.append((t('support.older'), f"{prefix}:{ticket.id}:{page + 1}"))
        if ticket.status != "closed":
            dialog.state, dialog.data = (
                "admin_support_reply" if is_admin(actor(event)) else "support_reply",
                {"ticket_id": ticket.id},
            )
            lines.append(t('support.add_reply'))
            if is_admin(actor(event)):
                buttons.append((t('button.close_ticket'), f"admin_ticket_close:{ticket.id}"))
        else:
            reset(dialog)
        await show(
            event, "\n\n".join(lines), keyboard(*buttons, back="admin_support" if is_admin(actor(event)) else "support")
        )
    elif data.startswith(("attachment:", "admin_attachment:")):
        attachment = await attachment_for(db, str(UUID(data.split(":")[1])), actor(event))
        await event.message.answer_document(FSInputFile(attachment.storage_path, filename=attachment.file_name))
    elif data.startswith("admin_ticket_close:"):
        ticket = await get_ticket(db, str(UUID(data.split(":")[1])), actor(event))
        await ask_confirmation(
            event,
            db,
            "admin_ticket_close",
            {"ticket_id": ticket.id},
            t('support.close'),
        )


async def admin_callback(event, db, dialog, data: str) -> None:
    if data.startswith("admin_dev"):
        from app.telegram.development import admin_callback as development_admin_callback

        await development_admin_callback(event, db, dialog, data)
    elif data == "admin_ops":
        from app.telegram.admin_forms import menu

        reset(dialog)
        await menu(event)
    elif data.startswith("admin_purpose:"):
        from app.telegram.admin_forms import choose_purpose

        await choose_purpose(event, db, dialog, data)
    elif data.startswith("admin_form:"):
        from app.telegram.admin_forms import start

        await start(event, db, dialog, data.split(":", 1)[1])
    elif data.startswith("admin_partner_"):
        from app.telegram.admin_partners import handle_picker_callback

        await handle_picker_callback(event, db, dialog, data)
    elif data.startswith("admin_partners:"):
        from app.telegram.admin_partners import show_admin_partners

        await show_admin_partners(event, db, dialog, page_number(data))
    elif data == "admin_partners_search":
        from app.telegram.admin_partners import prompt_admin_partner_search

        await prompt_admin_partner_search(event, dialog)
    elif data == "admin_partners_all":
        from app.telegram.admin_partners import show_admin_partners

        reset(dialog)
        await show_admin_partners(event, db, dialog, 0, search=None)
    elif data == "admin_catalog_import":
        await ask_confirmation(
            event,
            db,
            "admin_catalog_import",
            {},
            "Сверить live-каталог и импортировать reviewed модели/себестоимость? "
            "Новые модели останутся черновиками. Розничные цены сохраняются.",
        )
    elif data.startswith(("admin_catalog:", "admin_threshold_history:", "admin_reconcile_list", "admin_credentials:")):
        from app.telegram.admin_forms import history

        await history(event, db, data)
    elif data == "admin_menu":
        reset(dialog)
        await show(
            event,
            "Администрирование",
            keyboard(
                ("Заявки", "admin_apps:0"),
                ("🤖 Заявки на разработку", "admin_dev:0"),
                ("Платежи", "admin_payments:0"),
                ("Воронка API", "admin_growth:30"),
                ("Казначейство", "admin_stw"),
                ("Цены, возвраты и сверки", "admin_ops"),
                ("InfAI: модели и цены", "admin_infai"),
                (t('button.support'), "admin_support"),
                ("Партнёры", "admin_partners:0"),
                ("Рассылки", get_settings().public_api_base_url.rstrip("/") + "/cabinet/broadcasts"),
                ("Ключи ArgoLink для регистраций", "admin_argolink_pool"),
                ("Состояние", "admin_health"),
            ),
        )
    elif data in {"admin_growth:7", "admin_growth:30"}:
        from app.telegram.growth import show_growth

        reset(dialog)
        await show_growth(event, db, int(data.split(":")[1]))
    elif data == "admin_argolink_pool":
        from app.telegram.argolink_key_pool import show_pool

        await show_pool(event, db, dialog)
    elif data == "admin_argolink_pool_add":
        from app.telegram.argolink_key_pool import prompt_add

        await prompt_add(event, dialog)
    elif data == "admin_infai":
        from app.telegram.infai import overview

        reset(dialog)
        await overview(event, db)
    elif data.startswith("admin_apps:"):
        page = page_number(data)
        rows = (
            (
                await db.execute(
                    select(PartnerApplication)
                    .where(PartnerApplication.status == "pending")
                    .order_by(PartnerApplication.created_at)
                    .offset(page * 4)
                    .limit(5)
                )
            )
            .scalars()
            .all()
        )
        buttons = [(r.company_name[:45], f"admin_app:{r.id}") for r in rows[:4]]
        navigation(buttons, "admin_apps", page, len(rows) > 4)
        await show(
            event, "Заявки на подключение" if rows else "Новых заявок нет.", keyboard(*buttons, back="admin_menu")
        )
    elif data.startswith(("admin_app:", "admin_approve:", "admin_reject:", "admin_app_key:")):
        from app.telegram.admin_applications import (
            begin_approval,
            cancel_approvals,
            credential_for,
            key_dialog,
            request_key,
        )

        app = await db.get(PartnerApplication, str(UUID(data.split(":")[1])))
        if not app or app.status != "pending":
            raise HTTPException(404, "application_not_found")
        if data.startswith("admin_approve:"):
            await begin_approval(event, db, dialog, app)
        elif data.startswith("admin_app_key:"):
            await request_key(event, db, dialog, app)
        elif data.startswith("admin_reject:"):
            dialog.state, dialog.data = "admin_reject", {"application_id": app.id}
            await show(event, "Введите причину отказа — она будет отправлена заявителю.")
        else:
            await cancel_approvals(db, actor(event), app.id)
            key_dialog(dialog, app.id)
            credential = await credential_for(db, app.id)
            key_status = "Ключ поставщика привязан. Для замены пришлите другой ключ." if credential else (
                "Пришлите ключ поставщика сообщением — он будет проверен для этой заявки."
            )
            buttons = [("Одобрить", f"admin_approve:{app.id}")] if credential else []
            buttons += [
                ("Заменить ключ" if credential else "Добавить ключ", f"admin_app_key:{app.id}"),
                ("Отклонить", f"admin_reject:{app.id}"),
            ]
            await show(
                event,
                f"Заявка {app.id}\n{app.company_name}\n{app.project_name}\n"
                f"Telegram ID: {app.telegram_id}\n\n{key_status}",
                keyboard(*buttons, back="admin_apps:0"),
            )
    elif data.startswith("admin_payments:"):
        page = page_number(data)
        rows = (
            (
                await db.execute(
                    select(PaymentInvoice)
                    .where(PaymentInvoice.status == "paid_waiting_credit")
                    .order_by(PaymentInvoice.created_at)
                    .offset(page * 4)
                    .limit(5)
                )
            )
            .scalars()
            .all()
        )
        buttons = [(f"{r.requested_rub:.2f} ₽ · {r.id}", f"admin_credit:{r.id}") for r in rows[:4]]
        navigation(buttons, "admin_payments", page, len(rows) > 4)
        await show(
            event,
            "Оплаченные счета на зачисление\n\n"
            + "\n\n".join(f"UUID платежа: {r.id}\n{r.requested_rub:.2f} ₽" for r in rows[:4])
            if rows else "Нет счетов на зачисление.",
            keyboard(*buttons, back="admin_menu"),
        )
    elif data.startswith("admin_credit:"):
        payment = await db.get(PaymentInvoice, str(UUID(data.split(":")[1])))
        if not payment:
            raise HTTPException(404, "payment_not_found")
        await ask_confirmation(
            event,
            db,
            "admin_credit",
            {"payment_id": payment.id},
            f"Зачислить {payment.requested_rub:.2f} ₽?\nПартнёр: {payment.partner_id}\n"
            f"Платёж: {payment.id}\n{status_label(payment.status)}",
        )
    elif data == "admin_stw":
        state = await calculate_safe_to_withdraw(db)
        value = state["safe_to_withdraw_usdt"]
        freshness = "актуальные данные" if state["freshness"] == "fresh" else "данные устарели или недоступны"
        amount = format(value, ".2f") + " USDT" if value is not None else "нет подтверждённых данных"
        await show(
            event,
            f"Доступно к выводу: {amount}\n"
            f"Кошелёк: {freshness}\n"
            f"Возраст: {int(state.get('wallet_age_seconds') or 0)} с",
            keyboard(("Курс RUB/USDT", "admin_fx"), ("Заглушить инцидент", "admin_mute"), back="admin_menu"),
        )
    elif data == "admin_fx":
        from app.billing.fx import current_fx, fx_policy

        fx = await current_fx(db)
        policy = await fx_policy(db)
        automatic = policy["automatic_enabled"]
        mode = "автоматический" if automatic else "ручной"
        buttons = [("Ручной режим / задать курс", "admin_fx_manual")]
        if not automatic:
            buttons.insert(0, ("Включить авто", "admin_fx_auto"))
        await show(
            event,
            f"Курс: {fx['rate']} ₽/USDT. Источник: {fx['source']}.\n"
            f"Режим: {mode}.\n\n"
            "Авто запрашивает Crypto Pay только при создании нового счёта. "
            "Все остальные операции используют сохранённый курс.",
            keyboard(*buttons, back="admin_stw"),
        )
    elif data == "admin_fx_auto":
        await ask_confirmation(
            event,
            db,
            "admin_fx",
            {"automatic_enabled": True},
            "Включить автоматический курс? Новый курс будет запрашиваться только при создании нового счёта.",
        )
    elif data == "admin_fx_manual":
        dialog.state, dialog.data = "admin_fx_manual", {}
        await show(event, "Введите ручной курс RUB/USDT, например 95.50.", keyboard(back="admin_fx"))
    elif data == "admin_mute":
        from app.billing.models import FinancialIncident

        incident = await db.get(FinancialIncident, "treasury")
        if not incident:
            await show(event, "Открытых инцидентов нет.")
        else:
            await ask_confirmation(
                event,
                db,
                "admin_mute",
                {"episode": incident.episode},
                "Остановить уведомления по текущему инциденту? При новом дефиците они включатся снова.",
            )
    elif data == "admin_health":
        import json

        from app.health.router import readiness

        result = json.loads((await readiness(db)).body)
        from app.providers.models import ProviderCircuit

        circuits = (await db.execute(select(ProviderCircuit))).scalars()
        details = "\n".join(
            f"{row.provider}: {row.state}, бесплатных проверок {row.healthy_checks}/3, "
            f"реальных проб {row.real_successes}/3"
            for row in circuits
        )
        await show(
            event,
            "Состояние сервиса\n" + "\n".join(f"{k}: {v}" for k, v in result["checks"].items()) + "\n" + details,
            keyboard(back="admin_menu"),
        )
    elif data == "admin_account":
        dialog.state, dialog.data = "admin_account", {}
        await show(event, "Введите UUID партнёра для изменения доступа или переноса Telegram ID.")
    elif data.startswith(("admin_disable:", "admin_enable:", "admin_transfer:")):
        partner_id = str(UUID(data.split(":")[1]))
        dialog.state, dialog.data = (
            "admin_transfer" if data.startswith("admin_transfer:") else "admin_status",
            {"partner_id": partner_id, "enabled": data.startswith("admin_enable:")},
        )
        await show(
            event,
            "Введите новый Telegram ID и причину переноса через пробел. Подтвердите личность владельца до переноса."
            if dialog.state == "admin_transfer"
            else "Введите причину изменения доступа.",
        )
    elif data.startswith(("admin_support", "admin_ticket", "admin_attachment")):
        await support_callback(event, db, dialog, data)


async def handle_message(event, db, dialog) -> None:
    value = (event.text or "").strip()
    command = value.split(" ", 1)[0].split("@", 1)[0]
    if command == "/start":
        parts = value.split(maxsplit=1)
        parameter = parts[1] if len(parts) == 2 else ""
        if parameter.startswith("onb_"):
            from app.telegram.onboarding import handle_start as onboarding_start

            await onboarding_start(event, db, parameter.removeprefix("onb_"))
            return
        code = parameter[4:] if parameter.startswith("ref_") else None
        from app.acquisition.context import accept_telegram_handoff
        from app.referrals.service import bind_referral

        if parameter.startswith("acq_"):
            await accept_telegram_handoff(parameter[4:], actor(event))
        await bind_referral(db, referred_telegram_id=actor(event), code=code)
        await home(event, db, dialog)
        return
    if command == "/cancel":
        await home(event, db, dialog)
        return
    user = actor(event)
    state = dialog.state
    if state.startswith("admin_") and not is_admin(user):
        reset(dialog)
        raise HTTPException(403, "admin_required")
    if state == "admin_argolink_pool_add":
        from app.telegram.argolink_key_pool import accept_keys

        await accept_keys(event, db, dialog, value)
        return
    if state == "development_intake":
        from app.telegram.development import handle_message as development_message

        await development_message(event, db, dialog, value)
        return
    if state in {"register_company", "register_project"} and not await registration_consent_is_current(event, dialog):
        return
    if state == "register_company":
        if not 2 <= len(value) <= 255:
            raise ValueError("company length")
        dialog.data = {**dialog.data, "company": value}
        dialog.state = "register_project"
        await show(
            event,
            t('onboarding.project'),
            keyboard(("Пропустить описание", "registration_skip")),
        )
        return
    if state == "register_project":
        if not 2 <= len(value) <= 255:
            raise ValueError("project length")
        await finish_registration(event, db, dialog, company=dialog.data["company"], project=value)
        return
    partner = await partner_for(db, user)
    if not partner and not state.startswith("admin_"):
        await home(event, db, dialog)
        return
    if state == "admin_application_key":
        from app.telegram.admin_applications import receive_key

        await receive_key(event, db, dialog, value)
    elif state in {"admin_development_quote_price", "admin_development_quote_email"}:
        from app.telegram.development import admin_quote_message

        await admin_quote_message(event, db, dialog, value)
    elif state == "admin_partner_pick":
        from app.telegram.admin_partners import search_partners

        await search_partners(event, db, dialog, value)
    elif state == "admin_partner_browse_search":
        from app.telegram.admin_partners import search_admin_partners

        await search_admin_partners(event, db, dialog, value)
    elif state == "admin_form_input":
        from app.telegram.admin_forms import input_value

        await input_value(event, db, dialog, value)
    elif state == "trial_prompt":
        import json

        from app.contracts.registry import validate_request

        if event.document:
            from app.support.service import BoundedBuffer

            if (event.document.file_size or 0) > 1024 * 1024:
                raise ValueError("trial_file_too_large")
            output = BoundedBuffer(1024 * 1024)
            await event.bot.download(event.document, destination=output)
            value = output.getvalue().decode("utf-8")
        body = json.loads(value) if value.startswith("{") else {"prompt": value}
        if not isinstance(body, dict):
            raise ValueError("invalid_request")
        if not value:
            raise ValueError("empty_prompt")
        body["model"] = dialog.data["model"]
        body = validate_request("videos/generations", body)
        reset(dialog)
        await ask_confirmation(
            event,
            db,
            "trial",
            {"partner_id": partner.id, "body": body},
            t('trial.confirm' , body['model']),
        )
    elif state == "search":
        identifier = str(UUID(value))
        row = (
            await db.execute(select(Generation).where(Generation.id == identifier, Generation.partner_id == partner.id))
        ).scalar_one_or_none()
        if row:
            from app.telegram.trials import download_link

            charge = await final_generation_charge(db, row)
            charge_text = (
                t('history.charge', charge) if charge is not None
                else t('history.charge_pending')
            )
            result = (
                "\n" + download_link(row)
                if row.status == "completed" and (row.request_payload or {}).get("trial_telegram_id")
                else ""
            )
            await show(
                event,
                t('history.generation', row.id, status_label(row.status), charge_text, result),
            )
        else:
            payment = (
                await db.execute(
                    select(PaymentInvoice).where(
                        PaymentInvoice.id == identifier, PaymentInvoice.partner_id == partner.id
                    )
                )
            ).scalar_one_or_none()
            await show(
                event,
                t('history.payment', payment.id, status_label(payment.status), payment.requested_rub)
                if payment
                else t('history.not_found'),
            )
    elif state in {"topup_email", "payment_email"}:
        payment_email = normalize_buyer_email(value)
        partner.payment_email = payment_email
        if state == "topup_email":
            dialog.state, dialog.data = "topup", {"buyer_email": payment_email}
            await show(
                event,
                t('topup.email_saved'),
            )
        else:
            reset(dialog)
            await show(
                event,
                t('topup.email_changed' , payment_email),
                keyboard((t('button.topup'), "topup"), back="balance"),
            )
    elif state == "topup":
        if not value.isascii() or not value.isdigit() or not 1000 <= int(value) <= 9999999999999999:
            raise ValueError("amount")
        buyer_email = dialog.data.get("buyer_email")
        amount = int(value)
        reset(dialog)
        if get_settings().payment_provider == "lava_top":
            from app.payments.lava_top import lava_top_checkout_amount

            due = lava_top_checkout_amount(amount, surcharge_exempt=partner.lava_top_surcharge_exempt)
            explanation = ""
            if get_settings().lava_top_surcharge_rate > 0:
                explanation = (
                    t('topup.surcharge_exempt')
                    if partner.lava_top_surcharge_exempt
                    else t('topup.surcharge', get_settings().lava_top_surcharge_rate * 100)
                )
            confirmation = (
                t('topup.confirm_retained', due, amount)
                + (f"; {explanation}" if explanation else ".")
            )
        else:
            confirmation = t('topup.confirm_legacy', amount)
        await ask_confirmation(
            event,
            db,
            "invoice_create",
            {"partner_id": partner.id, "amount": value, "buyer_email": buyer_email},
            confirmation
            + (t('payment.method.receipt_tail', buyer_email) if buyer_email else ""),
        )
    elif state == "key_name":
        if not 2 <= len(value) <= 120:
            raise ValueError("name")
        reset(dialog)
        await ask_confirmation(
            event, db, "key_create", {"partner_id": partner.id, "name": value}, t('key.confirm_create' , value)
        )
    elif state == "webhook":
        import secrets

        disable_webhook = value.lower() == "выключить" or (current_locale() == "en" and value.lower() == "off")
        secret = None if disable_webhook else secrets.token_urlsafe(32)
        await update_partner_api_key_webhook(
            partner.id,
            dialog.data["key_id"],
            ApiKeyWebhookUpdate(webhook_url=value if secret else None, webhook_secret=secret),
            db,
        )
        reset(dialog)
        await db.commit()
        await show(event, t('key.webhook_ready', secret) if secret else t('key.webhook_off'))
    elif state == "support_subject":
        if not 2 <= len(value) <= 200:
            raise ValueError("subject")
        ticket = SupportTicket(partner_id=partner.id, subject=value)
        db.add(ticket)
        await db.flush()
        dialog.state, dialog.data = "support_reply", {"ticket_id": ticket.id}
        await notify(
            db, get_settings().admin_telegram_id, f"Новое обращение {ticket.id}: {value}", f"ticket:{ticket.id}"
        )
        await db.commit()
        await show(
            event,
            t('support.created', ticket.id),
            keyboard(back="support"),
        )
    elif state in {"support_reply", "admin_support_reply"}:
        ticket = await get_ticket(db, dialog.data["ticket_id"], user)
        await append_message(db, ticket, event, telegram_id=user)
        await db.commit()
        await show(
            event,
            t('support.reply_saved'),
            keyboard(back="admin_support" if is_admin(user) else "support"),
        )
    elif state in {"admin_fx", "admin_fx_manual"}:
        from decimal import Decimal

        if state == "admin_fx" and value.lower() == "выключить":
            payload = {"automatic_enabled": True}
            prompt = "Оставить автоматический режим без ручного fallback-курса?"
        else:
            rate = Decimal(value.replace(",", "."))
            if not rate.is_finite() or not 0 < rate < Decimal("1000000000000"):
                raise ValueError("invalid rate")
            payload = {"automatic_enabled": False, "rate": str(rate)}
            prompt = f"Включить ручной курс {rate} ₽/USDT? Автоматические запросы курса будут отключены."
        reset(dialog)
        await ask_confirmation(event, db, "admin_fx", payload, prompt)
    elif state == "admin_reject":
        if not 1 <= len(value) <= 2000:
            raise ValueError("reason")
        payload = {**dialog.data, "reason": value}
        reset(dialog)
        await ask_confirmation(event, db, "admin_reject", payload, f"Отклонить заявку? Причина: {value}")
    elif state == "admin_account":
        from app.accounts.models import Partner

        owner = await db.get(Partner, str(UUID(value)))
        if not owner or owner.status == "deleted":
            raise HTTPException(404, "partner_not_found")
        reset(dialog)
        await show(
            event,
            f"{owner.company_name}\n{owner.id}\nTelegram: {owner.telegram_id}\nБаланс: {owner.balance_rub:.2f} ₽",
            keyboard(
                (
                    "Отключить" if owner.status == "active" else "Включить",
                    f"admin_{'disable' if owner.status == 'active' else 'enable'}:{owner.id}",
                ),
                ("Перенести Telegram ID", f"admin_transfer:{owner.id}"),
            ),
        )
    elif state in {"admin_transfer", "admin_status"}:
        payload = dict(dialog.data)
        if state == "admin_transfer":
            from app.accounts.schemas import TransferTelegramCreate

            target, reason = value.split(" ", 1)
            valid = TransferTelegramCreate(telegram_id=target, reason=reason)
            payload.update(valid.model_dump())
        else:
            if not 3 <= len(value) <= 2000:
                raise ValueError("reason")
            payload["reason"] = value
        reset(dialog)
        await ask_confirmation(
            event, db, state, payload, f"Подтвердить изменение аккаунта {payload['partner_id']}?\n{value}"
        )
    else:
        await home(event, db, dialog)
