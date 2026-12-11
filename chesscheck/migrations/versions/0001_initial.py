"""Esquema inicial: usuários, partidas, cards de revisão, revisões e estado.

Revision ID: 0001
Revises:
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

from chesscheck.db import UTCDateTime

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("created_at", UTCDateTime, nullable=False),
    )
    op.create_table(
        "games",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("moves_hash", sa.String(64), nullable=False),
        sa.Column("pgn", sa.Text, nullable=False),
        sa.Column("user_color", sa.String(5), nullable=False),
        sa.Column("white", sa.String(100)),
        sa.Column("black", sa.String(100)),
        sa.Column("result", sa.String(10)),
        sa.Column("acpl", sa.Float),
        sa.Column("created_at", UTCDateTime, nullable=False),
        sa.UniqueConstraint("user_id", "moves_hash", name="uq_games_user_hash"),
    )
    op.create_index("ix_games_user_id", "games", ["user_id"])
    op.create_table(
        "cards",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("ref", sa.String(64)),
        sa.Column("game_id", sa.Integer, sa.ForeignKey("games.id")),
        sa.Column("position_key", sa.String(100), nullable=False),
        sa.Column("fen", sa.String(100), nullable=False),
        sa.Column("played_uci", sa.String(5), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("line", sa.JSON, nullable=False),
        sa.Column("user_moves", sa.Integer, nullable=False),
        sa.Column("meta", sa.JSON, nullable=False),
        sa.Column("fsrs", sa.JSON, nullable=False),
        sa.Column("due", UTCDateTime, nullable=False),
        sa.Column("reps", sa.Integer, nullable=False),
        sa.Column("lapses", sa.Integer, nullable=False),
        sa.Column("suspended", sa.Boolean, nullable=False),
        sa.Column("created_at", UTCDateTime, nullable=False),
        sa.UniqueConstraint("user_id", "source", "position_key", "played_uci", name="uq_cards_identity"),
    )
    op.create_index("ix_cards_user_id", "cards", ["user_id"])
    op.create_index("ix_cards_due", "cards", ["due"])
    op.create_table(
        "reviews",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("card_id", sa.Integer, sa.ForeignKey("cards.id"), nullable=False),
        sa.Column("reviewed_at", UTCDateTime, nullable=False),
        sa.Column("rating", sa.Integer, nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("was_new", sa.Boolean, nullable=False),
        sa.Column("elapsed_ms", sa.Integer),
        sa.Column("hint_used", sa.Boolean, nullable=False),
    )
    op.create_index("ix_reviews_user_id", "reviews", ["user_id"])
    op.create_index("ix_reviews_card_id", "reviews", ["card_id"])
    op.create_index("ix_reviews_reviewed_at", "reviews", ["reviewed_at"])
    op.create_table(
        "user_state",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.JSON),
        sa.Column("updated_at", UTCDateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("user_state")
    op.drop_table("reviews")
    op.drop_table("cards")
    op.drop_table("games")
    op.drop_table("users")
