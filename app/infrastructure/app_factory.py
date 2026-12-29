import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request, Response, status
from fastapi.responses import JSONResponse

from app.api.dependencies import DbSession
from app.api.router import api_router
from app.broadcasts import models as broadcast_models  # noqa: F401
from app.infrastructure import state as infrastructure_state
from app.infrastructure.config import get_settings
from app.infrastructure.database import engine
from app.infrastructure.logging import configure_logging
from app.infrastructure.metrics import metrics_payload, monotonic_seconds, observe_http_request, refresh_db_pool_metrics
from app.infrastructure.production_check import require_production_config
from app.payments.crypto_pay import close_crypto_pay_client
from app.payments.lava_top import close_lava_top_client
from app.providers.http_client import close_provider_http_clients


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    infrastructure_state.APP_REVISION = infrastructure_state._load_revision()
    require_production_config()
    configure_logging()
    # The API process owns the existing generated-image volume and isolated
    # media-probe socket. Director submissions reuse native inference here,
    # not Telegram polling and not a second media/storage/accounting stack.
    director_bot = None
    director_task = None
    if get_settings().telegram_bot_token:
        from app.telegram.app import create_bot
        from app.telegram.director_worker import director_loop

        try:
            director_bot = create_bot()
        except Exception as exc:
            logging.getLogger(__name__).warning("director_bot_unavailable", extra={"error_type": type(exc).__name__})
        if director_bot:
            director_task = asyncio.create_task(director_loop(director_bot))
    try:
        yield
    finally:
        if director_task:
            director_task.cancel()
            with suppress(asyncio.CancelledError):
                await director_task
        if director_bot:
            await director_bot.session.close()
        await close_crypto_pay_client()
        await close_lava_top_client()
        await close_provider_http_clients()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.include_router(api_router, prefix=settings.api_prefix)
    from app.api.guide import router as guide_router

    app.include_router(guide_router)
    from app.dashboard.web import router as web_cabinet_router

    app.include_router(web_cabinet_router)
    from app.referrals.web_context import router as referral_context_router

    app.include_router(referral_context_router)
    from app.acquisition.web import router as acquisition_router

    app.include_router(acquisition_router)
    from app.referrals.web_admin import router as referral_admin_router
    from app.reporting.sales_web import router as sales_web_router

    app.include_router(referral_admin_router)
    app.include_router(sales_web_router)
    from app.dashboard.react_ui import router as react_cabinet_router

    app.include_router(react_cabinet_router)
    from app.providers.notifications import router as provider_notifications_router

    app.include_router(provider_notifications_router)
    from app.inference.router import router as inference_router

    app.include_router(inference_router, prefix="/v1", tags=["Native inference"])
    from app.inference.agent_router import router as agent_router

    app.include_router(agent_router, prefix="/agents/v1", tags=["Agent inference"])
    from app.billing.router import partner_balance_router

    app.include_router(partner_balance_router, prefix="/v1", tags=["Partner balance"])
    from app.inference.admin import router as reconciliation_router

    app.include_router(reconciliation_router, prefix=settings.api_prefix + "/providers", tags=["Reconciliation"])

    @app.middleware("http")
    async def search_index_policy(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        is_public_html = (
            response.status_code == 200
            and response.headers.get("content-type", "").startswith("text/html")
            and (
                path in {"/", "/docs", "/guide", "/price", "/prices", "/models", "/partners"}
                or path.startswith("/models/")
            )
        )
        if (
            not is_public_html
            and path not in {"/robots.txt", "/sitemap.xml", "/docs/sitemap.xml"}
            and not path.startswith("/ui/")
        ):
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response

    @app.middleware("http")
    async def prometheus_http_metrics(request: Request, call_next):
        started_at = monotonic_seconds()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            route = _bounded_route_label(app, request)
            if route != "/internal/metrics":
                observe_http_request(
                    method=request.method,
                    route=route,
                    status_code=status_code,
                    duration_seconds=monotonic_seconds() - started_at,
                )

    @app.get("/internal/metrics", include_in_schema=False)
    async def internal_metrics(db: DbSession) -> Response:
        from sqlalchemy import func, select

        from app.generations.models import Generation
        from app.infrastructure.metrics import update_generation_queue_metrics
        from app.infrastructure.retry import utc_now

        rows = (
            await db.execute(
                select(Generation.status, func.count(), func.min(Generation.created_at)).group_by(Generation.status)
            )
        ).all()
        update_generation_queue_metrics({state: (count, oldest) for state, count, oldest in rows}, now=utc_now())
        from app.accounts.models import Partner
        from app.billing.capital import capital_state
        from app.infrastructure.metrics import (
            PARTNER_BALANCE_TOTAL,
            PARTNER_COST_COVERAGE_TOTAL,
            PAYMENTS_PENDING_CREDIT,
            SAFE_TO_WITHDRAW_USDT,
        )
        from app.payments.models import PaymentInvoice

        balance, coverage = (
            await db.execute(
                select(
                    func.coalesce(func.sum(Partner.balance_rub), 0),
                    func.coalesce(func.sum(Partner.cost_coverage_rub), 0),
                )
            )
        ).one()
        PARTNER_BALANCE_TOTAL.set(balance)
        PARTNER_COST_COVERAGE_TOTAL.set(coverage)
        pending = (
            await db.execute(
                select(func.count()).select_from(PaymentInvoice).where(PaymentInvoice.status == "paid_waiting_credit")
            )
        ).scalar()
        PAYMENTS_PENDING_CREDIT.set(pending)
        capital = await capital_state(db, refresh_wallet=False)
        SAFE_TO_WITHDRAW_USDT.set(capital["safe"] if capital["safe"] is not None else "NaN")
        refresh_db_pool_metrics(engine.sync_engine.pool)
        payload, content_type = metrics_payload()
        return Response(content=payload, media_type=content_type)

    @app.api_route("/api/v0/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def expired_api_version(path: str, request: Request) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_410_GONE,
            content={"detail": "api_version_expired", "current_version": settings.api_prefix},
        )

    return app


def _bounded_route_label(app: FastAPI, request: Request) -> str:
    from starlette.routing import NoMatchFound

    route = request.scope.get("route")
    if route is None:
        return "/{unmatched}"
    try:
        return str(app.url_path_for(route.name, **{key: "{" + key + "}" for key in request.path_params}))
    except (NoMatchFound, ValueError, TypeError):
        return "/{unmatched}"
