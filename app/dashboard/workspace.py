"""Session-only React cabinet read models. No provider data or API secrets."""

from decimal import Decimal

from fastapi import HTTPException, Request
from sqlalchemy import func, select

from app.accounts.models import ApiKey, Partner
from app.api.dependencies import DbSession
from app.billing.models import LedgerEntry
from app.dashboard.portal import _int_value, _page_items, _period, _usage
from app.generations.models import Generation

SECTIONS = frozenset({"overview", "activity", "logs", "ledger"})
_STATUSES = frozenset({"queued", "submitting", "processing", "completed", "failed", "cancelled"})
_LEDGER_TYPES = frozenset({"generation_charge", "payment_credit", "manual_adjustment", "payment_refund_adjustment"})


def money(value: Decimal | None) -> str:
    return format(value if value is not None else Decimal(0), ".2f")


def generation(row: Generation) -> dict:
    return {
        "id": row.id, "model": row.model_slug, "status": row.status,
        "charged": money(row.actual_charge_rub) if row.actual_charge_rub is not None else None,
        "createdAt": row.created_at.isoformat(),
    }


def usage_projection(usage: dict) -> dict:
    return {
        **{key: usage[key] for key in ("days", "requests", "completed", "failed")},
        "spent": money(usage["spent"]),
        "daily": [{"date": date, "requests": count, "spent": money(spent)}
                  for date, count, spent in usage["daily"]],
        "models": [{"model": model, "requests": count, "spent": money(spent)}
                   for model, count, spent in usage["models"]],
    }


async def workspace_data(request: Request, db: DbSession, partner: Partner) -> dict:
    section = request.query_params.get("section", "overview")
    if section not in SECTIONS:
        raise HTTPException(422, "unknown_workspace_section")
    data = {"section": section, "balance": money(partner.balance_rub)}
    if section in {"overview", "activity"}:
        data["usage"] = usage_projection(await _usage(db, partner.id, 30 if section == "overview" else _period(request)))
        if section == "activity":
            return data
        recent = (await db.execute(
            select(Generation).where(Generation.partner_id == partner.id)
            .order_by(Generation.created_at.desc(), Generation.id.desc()).limit(7)
        )).scalars()
        data["recent"] = [generation(row) for row in recent]
        data["availableBalance"] = money(partner.available_balance_rub)
        data["activeKeys"] = (await db.execute(
            select(func.count()).select_from(ApiKey)
            .where(ApiKey.partner_id == partner.id, ApiKey.is_active.is_(True))
        )).scalar_one()
        return data

    page = _int_value(request.query_params.get("page"), default=1, minimum=1, maximum=100000)
    if section == "logs":
        status = request.query_params.get("status", "")
        model = request.query_params.get("model", "")[:80]
        query = select(Generation).where(Generation.partner_id == partner.id)
        if status in _STATUSES:
            query = query.where(Generation.status == status)
        else:
            status = ""
        if model:
            query = query.where(Generation.model_slug == model)
        rows, total = await _page_items(db, query.order_by(Generation.created_at.desc(), Generation.id.desc()), page)
        return {**data, "page": page, "total": total, "status": status, "model": model,
                "rows": [generation(row) for row in rows]}

    kind = request.query_params.get("type", "")
    query = select(LedgerEntry).where(LedgerEntry.partner_id == partner.id)
    if kind in _LEDGER_TYPES:
        query = query.where(LedgerEntry.operation_type == kind)
    else:
        kind = ""
    rows, total = await _page_items(db, query.order_by(LedgerEntry.created_at.desc(), LedgerEntry.id.desc()), page)
    return {**data, "page": page, "total": total, "type": kind, "rows": [
        {"id": row.id, "type": row.operation_type, "amount": money(row.amount_rub),
         "balanceAfter": money(row.balance_after_rub), "createdAt": row.created_at.isoformat()}
        for row in rows
    ]}
