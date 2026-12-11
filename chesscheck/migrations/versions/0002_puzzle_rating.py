"""Rating tático (Glicko-2): ratings do jogador e tentativas de puzzles.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

from chesscheck.db import UTCDateTime

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "player_ratings",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("rating", sa.Float, nullable=False),
        sa.Column("rd", sa.Float, nullable=False),
        sa.Column("vol", sa.Float, nullable=False),
        sa.Column("games", sa.Integer, nullable=False),
        sa.Column("updated_at", UTCDateTime, nullable=False),
    )
    op.create_table(
        "puzzle_attempts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("puzzle_id", sa.String(32), nullable=False),
        sa.Column("attempted_at", UTCDateTime, nullable=False),
        sa.Column("win", sa.Boolean, nullable=False),
        sa.Column("reason", sa.String(16), nullable=False),
        sa.Column("puzzle_rating", sa.Float, nullable=False),
        sa.Column("rating_before", sa.Float, nullable=False),
        sa.Column("rating_after", sa.Float, nullable=False),
        sa.Column("rd_after", sa.Float, nullable=False),
        sa.UniqueConstraint("user_id", "puzzle_id", name="uq_attempts_user_puzzle"),
    )
    op.create_index("ix_puzzle_attempts_user_id", "puzzle_attempts", ["user_id"])
    op.create_index("ix_puzzle_attempts_attempted_at", "puzzle_attempts", ["attempted_at"])


def downgrade() -> None:
    op.drop_table("puzzle_attempts")
    op.drop_table("player_ratings")
