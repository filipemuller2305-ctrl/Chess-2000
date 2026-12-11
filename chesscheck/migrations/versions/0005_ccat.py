"""Modos de treino CCAT: primeira resposta a cada item.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

from chesscheck.db import UTCDateTime

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ccat_attempts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("ref", sa.String(32), nullable=False),
        sa.Column("correct", sa.Boolean, nullable=False),
        sa.Column("detail", sa.JSON, nullable=False),
        sa.Column("at", UTCDateTime, nullable=False),
        sa.UniqueConstraint("user_id", "mode", "ref", name="uq_ccat_user_mode_ref"),
    )
    op.create_index("ix_ccat_attempts_user_id", "ccat_attempts", ["user_id"])
    op.create_index("ix_ccat_attempts_at", "ccat_attempts", ["at"])


def downgrade() -> None:
    op.drop_table("ccat_attempts")
