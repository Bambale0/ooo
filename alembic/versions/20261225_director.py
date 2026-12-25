"""Private director studio library, scene drafts and confirmed runs."""

import sqlalchemy as sa

from alembic import op

revision = "20261225_director"
down_revision = "20261220_telegram_locale"
branch_labels = None
depends_on = None


def owner_columns():
    return [
        sa.Column("partner_id", sa.String(36), sa.ForeignKey("partners.id", ondelete="CASCADE"), nullable=False),
        sa.Column("telegram_id", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade():
    op.create_table(
        "director_assets",
        sa.Column("id", sa.String(16), primary_key=True),
        *owner_columns(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("file_id", sa.Text(), nullable=False),
        sa.Column("telegram_media", sa.String(10), nullable=False),
        sa.Column("byte_size", sa.Integer()),
        sa.Column("source_generation_id", sa.String(36), unique=True),
    )
    op.create_table(
        "director_scenes",
        sa.Column("id", sa.String(16), primary_key=True),
        *owner_columns(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("refs", sa.JSON(), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
    )
    op.create_table(
        "director_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        *owner_columns(),
        sa.Column("scene_id", sa.String(16), sa.ForeignKey("director_scenes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("api_key_id", sa.String(36), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("estimate_rub", sa.Numeric(18, 2), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("generation_id", sa.String(36), unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
    )
    for table in ("director_assets", "director_scenes", "director_runs"):
        for col in ("partner_id", "telegram_id"):
            op.create_index(f"ix_{table}_{col}", table, [col])
    for col in ("scene_id", "status"):
        op.create_index(f"ix_director_runs_{col}", "director_runs", [col])


def downgrade():
    for table in ("director_runs", "director_scenes", "director_assets"):
        op.drop_table(table)
