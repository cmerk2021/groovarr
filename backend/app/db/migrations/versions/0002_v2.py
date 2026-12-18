"""v2: app_meta, user_flags, recommendation cache, dismissals, MusicBrainz id cache (additive only)

Revision ID: 0002_v2
Revises: 0001_initial
Create Date: 2026-12-17 12:00:00
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_v2"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Additive only: nothing here drops, renames or alters an existing table, so v1.1 can still read the DB.
    op.create_table(
        "app_meta",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Text(), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_table(
        "user_flags",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "key"),
    )
    op.create_table(
        "rec_candidates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("spotify_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=512), nullable=False),
        sa.Column("subtitle", sa.String(length=512), nullable=True),
        sa.Column("image_url", sa.String(length=1024), nullable=True),
        sa.Column("spotify_artist_id", sa.String(length=64), nullable=True),
        sa.Column("reason", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("reason_artist", sa.String(length=512), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="listenbrainz"),
        sa.Column("score", sa.Float(), nullable=False, server_default="0"),
        sa.Column("run_id", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "spotify_id", name="uq_rec_kind_spotify"),
    )
    op.create_table(
        "rec_dismissals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("spotify_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "spotify_id", name="uq_dismiss_kind_spotify"),
    )
    op.create_table(
        "mb_artist_cache",
        sa.Column("name_key", sa.String(length=255), nullable=False),
        sa.Column("mbid", sa.String(length=40), nullable=True),
        sa.Column("checked_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
        sa.PrimaryKeyConstraint("name_key"),
    )


def downgrade() -> None:
    # Intentionally unsupported: rollback is "pin the old image tag and restore the pre-v2 backup file".
    raise NotImplementedError("downgrades are done by restoring the pre-v2 backup")
