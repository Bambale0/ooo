from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "neironych"
    app_env: str = "test"
    api_prefix: str = "/api/v1"
    database_url: str = "sqlite+aiosqlite:///./neironych.db"
    database_pool_size: int = Field(default=10, ge=1)
    database_max_overflow: int = Field(default=10, ge=0)
    database_pool_timeout_seconds: float = Field(default=10.0, gt=0)
    database_pool_recycle_seconds: int = Field(default=1800, ge=1)
    redis_url: str = "redis://localhost:6379/0"
    admin_api_token: str = Field(default="change-me", min_length=1)
    admin_telegram_id: str | None = None
    telegram_bot_token: str | None = None
    telegram_bot_username: str | None = None
    telegram_english_enabled: bool = False
    telegram_director_public_enabled: bool = False
    telegram_director_allowed_ids: str = ""  # Comma-separated Telegram user IDs, not administrators.
    telegram_director_audio_pad_enabled: bool = False
    telegram_director_trim_enabled: bool = False
    yandex_client_id: str | None = None
    yandex_client_secret: SecretStr | None = None
    yandex_callback_url: str | None = None
    founder_sales_enabled: bool = True
    sales_inactive_days: int = Field(default=14, ge=1, le=365)
    github_oauth_enabled: bool = False
    github_client_id: str | None = None
    github_client_secret: SecretStr | None = None
    github_callback_url: str | None = None
    terms_url: str | None = None
    privacy_policy_url: str | None = None
    legal_document_version: str = "2026-09-19"
    support_storage_dir: str = "./var/support"
    broadcast_storage_dir: str = "./var/broadcasts"
    broadcast_storage_backend: Literal["local", "s3"] = "local"
    broadcast_s3_bucket: str | None = None
    broadcast_attachment_max_bytes: int = Field(default=49_000_000, ge=1024, le=49_000_000)
    broadcast_max_attachments: int = Field(default=10, ge=1, le=20)
    log_level: str = "INFO"
    rub_per_usdt: Decimal = Field(default=Decimal("100.00"), gt=0)
    new_partner_min_gross_margin: Decimal = Field(
        default=Decimal("0.30"), ge=0, lt=1, max_digits=5, decimal_places=4, allow_inf_nan=False
    )
    internal_min_rub_per_usdt: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    kling_45_draft_conversion_enabled: bool = False
    seedance_25_edit_markup_rub_per_second: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    happywan_only_tm_partner_id: str | None = None
    happywan_smoke_admin_partner_id: str | None = None
    argolink_base_url: str = "https://argolink.io"
    price_kie_enabled: bool = False
    price_openrouter_enabled: bool = False
    price_kie_url: Literal["https://kie.ai/pricing"] = "https://kie.ai/pricing"
    price_openrouter_url: Literal["https://openrouter.ai/api/v1/models"] = "https://openrouter.ai/api/v1/models"
    price_source_max_bytes: int = Field(default=8_388_608, ge=1024, le=16_777_216)
    price_source_timeout_seconds: int = Field(default=12, ge=1, le=30)
    price_source_cooldown_seconds: int = Field(default=3600, ge=60, le=86400)
    argolink_api_key: str | None = None
    argolink_shared_fallback_enabled: bool = True
    argolink_registration_key_pool_json: SecretStr | None = None
    argolink_registration_shared_pool_item_id: str | None = None
    argolink_registration_claim_budget: int = Field(default=2, ge=1, le=1000)
    argolink_registration_claim_window_seconds: int = Field(default=86400, ge=60, le=604800)
    provider_notification_webhook_secret: SecretStr | None = None
    infai_system_token: SecretStr | None = None
    infai_user_id: int | None = Field(default=None, gt=0)
    provider_credentials_master_key: str | None = Field(default=None, min_length=32)
    opening_working_capital_usdt: Decimal = Field(default=Decimal("0"), ge=0)
    required_provider_float_usdt: Decimal = Field(default=Decimal("0"), ge=0)
    wallet_refresh_seconds: int = Field(default=60, ge=1)
    native_request_timeout_seconds: float = Field(default=600, gt=0)
    # Guard only the affected native image models; video/text continue normally.
    argolink_native_image_circuit_min_samples: int = Field(default=6, ge=3, le=100)
    argolink_native_image_circuit_failure_ratio: Decimal = Field(
        default=Decimal("0.5"), gt=0, le=1,
    )
    argolink_native_image_circuit_window_seconds: int = Field(default=600, ge=60, le=3600)
    # Confirmed synchronous upstream failures are isolated by model.
    argolink_native_text_circuit_consecutive_failures: int = Field(default=3, ge=3, le=20)
    argolink_native_text_circuit_window_seconds: int = Field(default=300, ge=60, le=600)
    native_response_max_bytes: int = Field(default=32 * 1024 * 1024, ge=1024, le=128 * 1024 * 1024)
    native_token_image_output_reserve_tokens: int = Field(default=8192, ge=824, le=100_000)
    native_response_replay_ttl_seconds: int = Field(default=86400, ge=60, le=604800)
    private_edit_receipt_enabled: bool = False
    native_rejection_receipts_max_per_partner: int = Field(default=10000, ge=0, le=100000)
    native_usage_reconciliation_seconds: int = Field(default=1800, ge=60, le=86400)
    native_abandonment_grace_seconds: int = Field(default=30, ge=0, le=300)
    argolink_timeout_seconds: float = 30.0
    argolink_http_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    argolink_http_read_timeout_seconds: float = Field(default=30.0, gt=0)
    argolink_http_write_timeout_seconds: float = Field(default=30.0, gt=0)
    argolink_http_pool_timeout_seconds: float = Field(default=5.0, gt=0)
    argolink_http_max_connections: int = Field(default=100, ge=1)
    argolink_http_max_keepalive_connections: int = Field(default=50, ge=1)
    argolink_http_keepalive_expiry_seconds: float = Field(default=30.0, gt=0)
    argolink_submit_rps: float = Field(default=10.0, ge=0)
    argolink_poll_rps: float = Field(default=50.0, ge=0)
    asale_base_url: str = "https://gw.asale.ai"
    asale_api_key: str | None = None
    asale_timeout_seconds: float = Field(default=30.0, gt=0)
    asale_http_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    asale_http_read_timeout_seconds: float = Field(default=30.0, gt=0)
    asale_http_write_timeout_seconds: float = Field(default=30.0, gt=0)
    asale_http_pool_timeout_seconds: float = Field(default=5.0, gt=0)
    asale_http_max_connections: int = Field(default=50, ge=1)
    asale_http_max_keepalive_connections: int = Field(default=25, ge=1)
    asale_http_keepalive_expiry_seconds: float = Field(default=30.0, gt=0)
    asale_submit_rps: float = Field(default=5.0, ge=0)
    asale_poll_rps: float = Field(default=20.0, ge=0)
    crypto_pay_api_token: str | None = None
    crypto_pay_base_url: str = "https://pay.crypt.bot"
    crypto_pay_timeout_seconds: float = Field(default=10.0, gt=0)
    payment_provider: Literal["crypto_pay", "lava_top"] = "crypto_pay"
    lava_top_api_key: SecretStr | None = None
    lava_top_webhook_secret: SecretStr | None = Field(default=None, max_length=80)
    lava_top_offer_id: str | None = None
    lava_top_base_url: str = "https://gate.lava.top"
    lava_top_timeout_seconds: float = Field(default=10.0, gt=0)
    cbr_fx_timeout_seconds: float = Field(default=12.0, gt=0, le=30)
    lava_top_card_enabled: bool = False
    lava_top_visa_enabled: bool = False
    lava_top_paypal_enabled: bool = False
    lava_top_surcharge_rate: Decimal = Field(default=Decimal("0"), ge=0, le=1, allow_inf_nan=False)
    lava_top_successful_return_url: str | None = None
    lava_top_failure_return_url: str | None = None
    lava_top_cancel_return_url: str | None = None
    payment_reconciliation_interval_seconds: float = Field(default=60.0, ge=5)
    payment_reconciliation_batch_size: int = Field(default=20, ge=1, le=100)
    # Stop scheduled reads only for provider-confirmed expiry; late paid webhooks remain valid.
    payment_expired_recheck_seconds: int = Field(default=3 * 86400, ge=3600, le=30 * 86400)
    lava_top_recovery_max_pages: int = Field(default=5, ge=1, le=100)
    public_api_base_url: str = "http://localhost:8000"
    public_docs_url: str = ""  # Optional public reference URL on a separate website.
    public_integrations_repository_url: str = "https://github.com/neuronych/api-integrations"
    public_media_base_url: str | None = None
    media_storage_backend: str = "local"
    # Absent checker or resource pressure keeps the established maximum reserve.
    media_probe_socket: str | None = None
    media_local_storage_dir: str = "./var/media"
    media_image_max_bytes: int = Field(default=32 * 1024 * 1024, gt=0, le=128 * 1024 * 1024)
    media_image_max_pixels: int = Field(default=48_000_000, gt=0)
    media_retention_hours: int = 24
    media_share_link_ttl_seconds: int = Field(default=7 * 24 * 60 * 60, ge=300, le=30 * 24 * 60 * 60)
    media_max_download_bytes: int = 500 * 1024 * 1024
    s3_endpoint_url: str | None = None
    s3_region_name: str = "auto"
    s3_bucket: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    worker_poll_interval_seconds: float = 5.0
    worker_batch_size: int = 20
    worker_submit_concurrency: int = Field(default=10, ge=1)
    worker_poll_concurrency: int = Field(default=10, ge=1)
    worker_initial_poll_delay_seconds: float = Field(default=5.0, gt=0)
    worker_poll_backoff_base_seconds: float = Field(default=5.0, gt=0)
    worker_poll_backoff_max_seconds: float = Field(default=30.0, gt=0)
    worker_max_retries: int = 3
    worker_generation_max_retries: int = Field(default=2, ge=0, le=2)
    worker_retry_base_seconds: float = 5.0
    worker_retry_max_seconds: float = 300.0
    worker_provider_processing_timeout_seconds: float = 30 * 60
    worker_happywan_processing_timeout_seconds: float = Field(default=2 * 60 * 60, gt=0)
    worker_shutdown_grace_seconds: float = 25.0
    webhook_timeout_seconds: float = Field(default=10.0, gt=0)
    webhook_retry_interval_seconds: float = Field(default=15 * 60, gt=0)
    webhook_retry_window_seconds: float = Field(default=24 * 60 * 60, gt=0)
    webhook_claim_lease_seconds: float = Field(default=60.0, gt=0)
    webhook_worker_batch_size: int = Field(default=50, ge=1)
    webhook_worker_concurrency: int = Field(default=10, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
