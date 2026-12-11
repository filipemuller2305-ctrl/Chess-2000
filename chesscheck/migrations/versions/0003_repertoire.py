"""Repertório de aberturas: linhas e nós (lance do jogador por posição).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

from chesscheck.db import UTCDateTime

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "repertoire_lines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("color", sa.String(5), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("eco", sa.String(3), nullable=True),
        sa.Column("moves", sa.JSON, nullable=False),
        sa.Column("created_at", UTCDateTime, nullable=False),
        sa.Column("drilled_at", UTCDateTime, nullable=True),
    )
    op.create_index("ix_repertoire_lines_user_id", "repertoire_lines", ["user_id"])
    op.create_table(
        "repertoire_nodes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("color", sa.String(5), nullable=False),
        sa.Column("position_key", sa.String(100), nullable=False),
        sa.Column("move_uci", sa.String(5), nullable=False),
        sa.Column("move_san", sa.String(10), nullable=False),
        sa.Column("fsrs", sa.JSON, nullable=False),
        sa.Column("due", UTCDateTime, nullable=False),
        sa.Column("reps", sa.Integer, nullable=False),
        sa.Column("lapses", sa.Integer, nullable=False),
        sa.Column("last_review", UTCDateTime, nullable=True),
        sa.UniqueConstraint("user_id", "color", "position_key", name="uq_repertoire_node"),
    )
    op.create_index("ix_repertoire_nodes_user_id", "repertoire_nodes", ["user_id"])
    op.create_index("ix_repertoire_nodes_due", "repertoire_nodes", ["due"])


def downgrade() -> None:
    op.drop_table("repertoire_nodes")
    op.drop_table("repertoire_lines")
