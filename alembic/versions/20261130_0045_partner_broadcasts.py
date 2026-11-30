"""Durable partner broadcast campaigns, media and recipient inbox."""

import sqlalchemy as sa

from alembic import op

revision = "20261130_0045"
down_revision = "20261127_0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "broadcasts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("partners.id"), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("button_label", sa.String(64)),
        sa.Column("button_url", sa.String(2048)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("test_of", sa.String(36), sa.ForeignKey("broadcasts.id")),
        sa.Column("test_fingerprint", sa.String(64)),
        sa.UniqueConstraint("test_of", "test_fingerprint", name="uq_broadcast_test_snapshot"),
    )
    op.create_table(
        "broadcast_attachments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("broadcast_id", sa.String(36), sa.ForeignKey("broadcasts.id"), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(80), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("object_id", sa.String(36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_broadcast_attachments_broadcast_id", "broadcast_attachments", ["broadcast_id"])
    op.create_table(
        "broadcast_recipients",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("broadcast_id", sa.String(36), sa.ForeignKey("broadcasts.id"), nullable=False),
        sa.Column("partner_id", sa.String(36), sa.ForeignKey("partners.id"), nullable=False),
        sa.Column("telegram_id", sa.String(64)),
        sa.Column("telegram_status", sa.String(20), nullable=False),
        sa.Column("next_part", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("broadcast_id", "partner_id", name="uq_broadcast_recipient"),
    )
    op.create_index("ix_broadcast_recipients_partner_id", "broadcast_recipients", ["partner_id"])
    op.create_index("ix_broadcast_recipients_telegram_status", "broadcast_recipients", ["telegram_status"])


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM broadcasts)")):
        raise RuntimeError("Retain broadcast data and roll back application code only")
    op.drop_table("broadcast_recipients")
    op.drop_table("broadcast_attachments")
    op.drop_table("broadcasts")
