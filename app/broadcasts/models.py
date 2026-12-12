"""Persistent campaigns, recipient snapshots and attachment metadata."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base
from app.infrastructure.types import utc_created_at, uuid_pk


class Broadcast(Base):
    __tablename__ = "broadcasts"
    __table_args__ = (UniqueConstraint("test_of", "test_fingerprint", name="uq_broadcast_test_snapshot"),)
    id: Mapped[str] = uuid_pk()
    created_by: Mapped[str] = mapped_column(ForeignKey("partners.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    button_label: Mapped[str | None] = mapped_column(String(64))
    button_url: Mapped[str | None] = mapped_column(String(2048))
    created_at: Mapped[object] = utc_created_at()
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    show_on_dashboard: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    test_of: Mapped[str | None] = mapped_column(ForeignKey("broadcasts.id"))
    test_fingerprint: Mapped[str | None] = mapped_column(String(64))


class Attachment(Base):
    __tablename__ = "broadcast_attachments"
    id: Mapped[str] = uuid_pk()
    broadcast_id: Mapped[str] = mapped_column(ForeignKey("broadcasts.id"), nullable=False, index=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(80), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    object_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[object] = utc_created_at()


class Recipient(Base):
    __tablename__ = "broadcast_recipients"
    __table_args__ = (UniqueConstraint("broadcast_id", "partner_id", name="uq_broadcast_recipient"),)
    id: Mapped[str] = uuid_pk()
    broadcast_id: Mapped[str] = mapped_column(ForeignKey("broadcasts.id"), nullable=False)
    partner_id: Mapped[str] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    telegram_id: Mapped[str | None] = mapped_column(String(64))
    telegram_status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    next_part: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[object] = utc_created_at()
