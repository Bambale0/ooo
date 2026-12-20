from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.infrastructure.database import Base
from app.infrastructure.types import utc_created_at, uuid_pk


class PartnerApplication(Base):
    __tablename__ = "partner_applications"
    __table_args__ = (
        CheckConstraint(
            "((telegram_id IS NOT NULL) AND yandex_subject IS NULL AND github_subject IS NULL) OR "
            "((yandex_subject IS NOT NULL) AND telegram_id IS NULL AND github_subject IS NULL) OR "
            "((github_subject IS NOT NULL) AND telegram_id IS NULL AND yandex_subject IS NULL)",
            name="application_login_identity"
        ),
    )

    id: Mapped[str] = uuid_pk()
    telegram_id: Mapped[str | None] = mapped_column(String(64), index=True)
    yandex_subject: Mapped[str | None] = mapped_column(String(128), unique=True)
    github_subject: Mapped[str | None] = mapped_column(String(128), unique=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    project_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    terms_version: Mapped[str] = mapped_column(String(40), nullable=False, default="2026-09-19")
    privacy_policy_version: Mapped[str] = mapped_column(String(40), nullable=False, default="2026-09-19")
    created_at: Mapped[object] = utc_created_at()

    @property
    def registration_identity(self) -> str:
        if self.telegram_id is not None:
            return self.telegram_id
        if self.yandex_subject is not None:
            return "yandex:" + self.yandex_subject
        if self.github_subject is not None:
            return "github:" + self.github_subject
        raise ValueError("application_identity_required")


class RegistrationInvite(Base):
    __tablename__ = "registration_invites"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'used', 'revoked')", name="registration_invite_status"),
        UniqueConstraint("used_application_id", name="uq_registration_invite_used_application"),
    )

    id: Mapped[str] = uuid_pk()
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)
    bound_telegram_id: Mapped[str | None] = mapped_column(String(64), index=True)
    used_application_id: Mapped[str | None] = mapped_column(ForeignKey("partner_applications.id"), index=True)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    revoked_by: Mapped[str | None] = mapped_column(String(80))
    used_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[object] = utc_created_at()


class Partner(Base):
    __tablename__ = "partners"
    __table_args__ = (
        CheckConstraint("credit_limit_rub >= 0", name="partner_credit_limit_nonnegative"),
        CheckConstraint("minimum_gross_margin >= 0 AND minimum_gross_margin < 1", name="partner_margin_range"),
    )

    id: Mapped[str] = uuid_pk()
    application_id: Mapped[str | None] = mapped_column(ForeignKey("partner_applications.id"))
    telegram_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    project_name: Mapped[str] = mapped_column(String(255), nullable=False)
    payment_email: Mapped[str | None] = mapped_column(String(320))
    lava_top_surcharge_exempt: Mapped[bool] = mapped_column(
        default=False, nullable=False, server_default="false"
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)
    balance_rub: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("0.00"))
    credit_limit_rub: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, default=Decimal("0.00"), server_default="0.00"
    )
    cost_coverage_rub: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("0.00"))
    minimum_gross_margin: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, default=Decimal("0"), server_default="0"
    )
    is_admin: Mapped[bool] = mapped_column(default=False, nullable=False)
    requires_dedicated_argolink_credential: Mapped[bool] = mapped_column(
        default=False, nullable=False, server_default="false"
    )
    created_at: Mapped[object] = utc_created_at()

    api_keys: Mapped[list["ApiKey"]] = relationship(back_populates="partner")

    @property
    def available_balance_rub(self) -> Decimal:
        return Decimal(self.balance_rub) + Decimal(self.credit_limit_rub or 0)


class PartnerIdentity(Base):
    """Additional verified login identity; the existing Partner owns all money."""

    __tablename__ = "partner_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="uq_partner_identity_subject"),
        UniqueConstraint("partner_id", "provider", name="uq_partner_identity_provider"),
        CheckConstraint("provider IN ('yandex', 'github')", name="partner_identity_provider"),
    )

    id: Mapped[str] = uuid_pk()
    partner_id: Mapped[str] = mapped_column(ForeignKey("partners.id"), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[object] = utc_created_at()


class PartnerCreditLimitHistory(Base):
    __tablename__ = "partner_credit_limit_history"
    __table_args__ = (
        CheckConstraint("old_limit_rub >= 0 AND new_limit_rub >= 0", name="credit_limit_history_nonnegative"),
    )

    id: Mapped[str] = uuid_pk()
    partner_id: Mapped[str] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    old_limit_rub: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    new_limit_rub: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[object] = utc_created_at()


class PartnerLavaTopSurchargeHistory(Base):
    """Immutable audit of changes to a partner Lava checkout exception."""

    __tablename__ = "partner_lava_top_surcharge_history"

    id: Mapped[str] = uuid_pk()
    partner_id: Mapped[str] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    old_exempt: Mapped[bool] = mapped_column(Boolean, nullable=False)
    new_exempt: Mapped[bool] = mapped_column(Boolean, nullable=False)
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[object] = utc_created_at()


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[str] = uuid_pk()
    partner_id: Mapped[str] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    key_prefix: Mapped[str] = mapped_column(String(12), nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    webhook_url: Mapped[str | None] = mapped_column(Text)
    webhook_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[object] = utc_created_at()

    partner: Mapped[Partner] = relationship(back_populates="api_keys")


class ConsentAcceptance(Base):
    __tablename__ = "consent_acceptances"

    id: Mapped[str] = uuid_pk()
    telegram_id: Mapped[str | None] = mapped_column(String(64), index=True)
    partner_application_id: Mapped[str | None] = mapped_column(ForeignKey("partner_applications.id"))
    partner_id: Mapped[str | None] = mapped_column(ForeignKey("partners.id"))
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    document_version: Mapped[str] = mapped_column(String(40), nullable=False)
    accepted: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_at: Mapped[object] = utc_created_at()


class PartnerAccountStateHistory(Base):
    __tablename__ = "partner_account_state_history"

    id: Mapped[str] = uuid_pk()
    partner_id: Mapped[str] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[object] = utc_created_at()


class ProfitWithdrawal(Base):
    __tablename__ = "profit_withdrawals"

    id: Mapped[str] = uuid_pk()
    partner_id: Mapped[str] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    amount_usdt: Mapped[Decimal] = mapped_column(Numeric(36, 18), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(160), unique=True)
    override_reason: Mapped[str | None] = mapped_column(Text)
    correction_for_id: Mapped[str | None] = mapped_column(ForeignKey("profit_withdrawals.id"))
    created_at: Mapped[object] = utc_created_at()
