"""add calendar providers

Revision ID: c51f0e7a9b34
Revises: 4741e17741c7
Create Date: 2026-12-27 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c51f0e7a9b34"
down_revision: str | None = "4741e17741c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.rename_table("googlecalendarsync", "calendarsync")
    with op.batch_alter_table("calendarsync", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("provider", sa.String(), nullable=False, server_default="google")
        )
        batch_op.add_column(sa.Column("feed_token_hash", sa.String(), nullable=True))
        batch_op.add_column(
            sa.Column("needs_sync", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.create_unique_constraint("calendarsync_feed_token_hash_key", ["feed_token_hash"])
    with op.batch_alter_table("calendarsync", schema=None) as batch_op:
        batch_op.alter_column("provider", server_default=None)
        batch_op.alter_column("needs_sync", server_default=None)

    op.create_table(
        "calendarsetupsession",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("calendar_type", sa.String(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_table(
        "caldavuser",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("calendar_home_url", sa.String(), nullable=False),
        sa.Column("username", sa.String(), nullable=False),
        sa.Column("encrypted_password", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    with op.batch_alter_table("birthday", schema=None) as batch_op:
        batch_op.add_column(sa.Column("display_name", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("birthday", schema=None) as batch_op:
        batch_op.drop_column("display_name")
    op.drop_table("caldavuser")
    op.drop_table("calendarsetupsession")

    op.execute("DELETE FROM calendarsync WHERE provider != 'google'")
    with op.batch_alter_table("calendarsync", schema=None) as batch_op:
        batch_op.drop_constraint("calendarsync_feed_token_hash_key", type_="unique")
        batch_op.drop_column("needs_sync")
        batch_op.drop_column("feed_token_hash")
        batch_op.drop_column("provider")
    op.rename_table("calendarsync", "googlecalendarsync")
