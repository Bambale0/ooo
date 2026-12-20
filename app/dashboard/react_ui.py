"""Serve the immutable Next.js export without a second auth or Node runtime."""

from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from starlette.staticfiles import StaticFiles

from app.api.dependencies import DbSession
from app.dashboard.studio_auth import router as studio_auth_router

router = APIRouter(include_in_schema=False)
router.include_router(studio_auth_router)
_BUILD_ROOT = Path("/app/cabinet-ui")
TELEGRAM_STUDIO_PATH = "/cabinet-ui/telegram/"
REACT_WORKSPACE_SECTIONS = frozenset({
    "overview", "activity", "logs", "ledger", "models", "keys", "settings", "credits", "invoices",
    "referrals", "notifications", "playground",
})
_QUERY_FIELDS = ("days", "page", "status", "model", "generation", "type", "q", "notice", "generation_id")


def available() -> bool:
    return (_BUILD_ROOT / "index.html").is_file() and (_BUILD_ROOT / "_next" / "static").is_dir()


def classic_href(model: str, *, section: str = "integration", request: Request | None = None) -> str:
    params = {"section": section, "ui": "classic"}
    if model:
        params["model"] = model
    if request is not None:
        from app.dashboard.account_locale import account_locale

        if account_locale(request) == "en":
            params["lang"] = "en"
    if request is not None and section in REACT_WORKSPACE_SECTIONS:
        params.update({key: request.query_params[key][:80] for key in _QUERY_FIELDS if key in request.query_params})
    return "/cabinet?" + urlencode(params)


@router.get("/cabinet-ui/")
async def dashboard(request: Request, db: DbSession):
    from app.dashboard.web import _HEADERS, _partner_from_cookie

    model = request.query_params.get("model", "")[:80]
    section = request.query_params.get("section", "integration")
    if section not in REACT_WORKSPACE_SECTIONS:
        section = "integration"
    partner, session_id = await _partner_from_cookie(request, db)
    if partner is None or session_id is None or not available():
        return RedirectResponse(
            classic_href(model, section=section, request=request), status_code=303, headers=_HEADERS,
        )
    from app.dashboard.account_locale import account_locale

    if account_locale(request) == "en" and request.query_params.get("lang") != "en":
        params = dict(request.query_params)
        params["lang"] = "en"
        return RedirectResponse("/cabinet-ui/?" + urlencode(params), status_code=303, headers=_HEADERS)
    return FileResponse(
        _BUILD_ROOT / "index.html", media_type="text/html",
        headers={**_HEADERS, "Vary": "Cookie", "Referrer-Policy": "same-origin"},
    )


@router.get(TELEGRAM_STUDIO_PATH)
async def telegram_studio():
    from app.dashboard.web import _HEADERS

    # This static opening shell contains no account data. The session endpoint
    # verifies Telegram data before the frontend mounts private workspace calls.
    index = _BUILD_ROOT / "telegram" / "index.html"
    if not available() or not index.is_file():
        raise HTTPException(503, "telegram_studio_unavailable", headers=_HEADERS)
    return FileResponse(index, media_type="text/html", headers={**_HEADERS, "Referrer-Policy": "same-origin"})


@router.get(TELEGRAM_STUDIO_PATH + "login/")
async def telegram_studio_sign_in():
    from app.dashboard.web import telegram_studio_login

    return telegram_studio_login()


@router.get("/cabinet-ui/_next/static/{asset:path}")
async def static_asset(request: Request, asset: str):
    directory = _BUILD_ROOT / "_next" / "static"
    if not directory.is_dir():
        raise HTTPException(404)
    # StaticFiles validates path containment; only the compiled public asset tree
    # is reachable. No source, configuration, HTML or account data is served here.
    response = await StaticFiles(directory=directory).get_response(asset, request.scope)
    response.headers["Cache-Control"] = "public, max-age=3600"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
