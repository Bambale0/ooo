"""The optional, per-Partner onboarding choice; not an account or event store."""

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database import Base


class OnboardingProgress(Base):
    __tablename__ = "partner_onboarding_progress"
    __table_args__ = (
        CheckConstraint("definition_version = 1", name="onboarding_definition_v1"),
        CheckConstraint("revision > 0", name="onboarding_revision_positive"),
        CheckConstraint("status IN ('not_started', 'active', 'skipped')", name="onboarding_status_v1"),
        CheckConstraint(
            "intent IS NULL OR intent IN ('existing_project', 'migration', 'new_service', "
            "'partnership', 'development')",
            name="onboarding_intent_v1",
        ),
        CheckConstraint(
            "(status = 'active' AND intent IS NOT NULL) OR status = 'skipped' "
            "OR (status = 'not_started' AND intent IS NULL)",
            name="onboarding_status_intent_consistent",
        ),
    )
    partner_id: Mapped[str] = mapped_column(ForeignKey("partners.id", ondelete="CASCADE"), primary_key=True)
    definition_version: Mapped[int] = mapped_column(Integer, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    intent: Mapped[str | None] = mapped_column(String(24))
