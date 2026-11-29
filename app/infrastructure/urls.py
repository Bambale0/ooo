"""Public documentation links are distinct from the inference API origin."""

from app.infrastructure.config import get_settings


def docs_url(suffix: str = "", *, base_url: str | None = None, legacy_path: str = "/docs") -> str:
    settings = get_settings()
    configured = settings.public_docs_url.rstrip("/")
    base = (base_url or settings.public_api_base_url).rstrip("/")
    return (configured or base + legacy_path) + suffix


def docs_href(suffix: str = "", *, legacy_path: str = "/docs") -> str:
    """Keep local/dev navigation compatible without a configured external URL."""
    configured = get_settings().public_docs_url.rstrip("/")
    return (configured or legacy_path) + suffix
