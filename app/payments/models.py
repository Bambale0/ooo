from decimal import Decimal, InvalidOperation

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base
from app.infrastructure.types import utc_created_at, uuid_pk


class PaymentInvoice(Base):
    __tablename__ = "payment_invoices"
    __table_args__ = (
        UniqueConstraint("partner_id", "idempotency_key", name="uq_payment_invoice_partner_idempotency"),
        UniqueConstraint("provider_invoice_id", name="uq_payment_invoice_provider_invoice"),
        UniqueConstraint("provider_reference", name="uq_payment_invoices_provider_reference"),
    )

    id: Mapped[str] = uuid_pk()
    partner_id: Mapped[str] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="crypto_pay")
    provider_invoice_id: Mapped[int | None] = mapped_column(BigInteger)
    provider_reference: Mapped[str | None] = mapped_column(String(80), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="creating", index=True)
    requested_rub: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    provider_amount_rub: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    accepted_assets: Mapped[str] = mapped_column(String(120), nullable=False, default="USDT,TON")
    buyer_email: Mapped[str | None] = mapped_column(String(320))
    invoice_url: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), index=True)
    creation_claimed_until: Mapped[object | None] = mapped_column(DateTime(timezone=True), index=True)
    paid_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    paid_asset: Mapped[str | None] = mapped_column(String(20))
    paid_amount: Mapped[Decimal | None] = mapped_column(Numeric(36, 18))
    paid_fiat_rate: Mapped[Decimal | None] = mapped_column(Numeric(36, 18))
    paid_usd_rate: Mapped[Decimal | None] = mapped_column(Numeric(36, 18))
    was_expired_when_paid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    credited_at: Mapped[object | None] = mapped_column(DateTime(timezone=True))
    fx_snapshot: Mapped[dict | None] = mapped_column(JSON)
    coverage_snapshot: Mapped[dict | None] = mapped_column(JSON)
    reconciliation_snapshot: Mapped[dict | None] = mapped_column(JSON)
    refunded_rub: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal("0.00"))
    created_at: Mapped[object] = utc_created_at()

    @property
    def amount_due_rub(self) -> Decimal:
        """Gross checkout amount; legacy invoices had no separate provider amount."""
        return Decimal(self.provider_amount_rub if self.provider_amount_rub is not None else self.requested_rub)


    @property
    def checkout_currency(self) -> str:
        return "USD" if self.provider == "lava_top" and self.accepted_assets in {"USD:CARD", "USD:PAYPAL"} else "RUB"

    @property
    def checkout_amount(self) -> Decimal:
        if self.checkout_currency == "RUB":
            return self.amount_due_rub
        # A foreign checkout must have a persisted amount. Never fall back to RUB.
        value = (self.fx_snapshot or {}).get("lava_checkout_amount")
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError("invalid_lava_checkout_snapshot") from exc
        if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
            raise ValueError("invalid_lava_checkout_snapshot")
        return amount


class CryptoPayWebhookEvent(Base):
    __tablename__ = "crypto_pay_webhook_events"
    __table_args__ = (UniqueConstraint("update_id", name="uq_crypto_pay_webhook_events_update_id"),)

    id: Mapped[str] = uuid_pk()
    update_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    update_type: Mapped[str] = mapped_column(String(80), nullable=False)
    provider_invoice_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    created_at: Mapped[object] = utc_created_at()


class LavaTopWebhookEvent(Base):
    __tablename__ = "lava_top_webhook_events"
    __table_args__ = (UniqueConstraint("event_key", name="uq_lava_top_webhook_events_event_key"),)

    id: Mapped[str] = uuid_pk()
    event_key: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    provider_reference: Mapped[str | None] = mapped_column(String(80), index=True)
    created_at: Mapped[object] = utc_created_at()


class PaymentRefund(Base):
    __tablename__ = "payment_refunds"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_payment_refund_idempotency"),)

    id: Mapped[str] = uuid_pk()
    payment_invoice_id: Mapped[str] = mapped_column(
        ForeignKey("payment_invoices.id"),
        nullable=False,
        index=True,
    )
    amount_rub: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[object] = utc_created_at()
