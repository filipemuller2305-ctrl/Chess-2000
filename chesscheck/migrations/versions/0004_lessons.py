"""Lições temáticas: conjunto de prática e conclusão por lição.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

from chesscheck.db import UTCDateTime

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lesson_progress",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("lesson_id", sa.String(32), primary_key=True),
        sa.Column("puzzle_ids", sa.JSON, nullable=False),
        sa.Column("started_at", UTCDateTime, nullable=False),
        sa.Column("completed_at", UTCDateTime, nullable=True),
    )


def downgrade() -> None:
    op.drop_table("lesson_progress")
