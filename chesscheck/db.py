"""Persistência no servidor (SQLAlchemy + Alembic).

O banco padrão é um arquivo SQLite (`chesscheck.db` na raiz do projeto). Defina
`CHESSCHECK_DB_URL` para usar outro, por exemplo Postgres na hospedagem:

    CHESSCHECK_DB_URL=postgresql+psycopg://user:senha@host/chesscheck

O esquema é criado e atualizado pelas migrações do Alembic
(`chesscheck/migrations`), aplicadas automaticamente na primeira conexão.
Todas as tabelas têm `user_id`: hoje existe um único usuário padrão; quando a
autenticação chegar, só a dependência `current_user` da API muda.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    create_engine,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
DEFAULT_USER_ID = 1


def database_url() -> str:
    return os.environ.get("CHESSCHECK_DB_URL") or f"sqlite:///{ROOT / 'chesscheck.db'}"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Datas sempre em UTC e com fuso (o SQLite não guarda o fuso)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Use datas com fuso horário (UTC).")
        return value.astimezone(timezone.utc).replace(tzinfo=None) if dialect.name == "sqlite" else value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), default="Jogador")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Game(Base):
    """Partida analisada. `moves_hash` evita salvar (e gerar cards) duas vezes."""

    __tablename__ = "games"
    __table_args__ = (UniqueConstraint("user_id", "moves_hash", name="uq_games_user_hash"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    moves_hash: Mapped[str] = mapped_column(String(64))
    pgn: Mapped[str] = mapped_column(Text)
    user_color: Mapped[str] = mapped_column(String(5))
    white: Mapped[str | None] = mapped_column(String(100), nullable=True)
    black: Mapped[str | None] = mapped_column(String(100), nullable=True)
    result: Mapped[str | None] = mapped_column(String(10), nullable=True)
    acpl: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Card(Base):
    """Card de revisão espaçada: uma posição em que o jogador deve achar o lance.

    * `source`: "mistake" (erro de partida) ou "puzzle" (puzzle errado de primeira).
    * `mode`: "engine" (qualquer lance que a engine aceite) ou "exact" (lance
      da solução ou qualquer mate, como nos puzzles).
    * `line`: linha de referência em UCI a partir de `fen` (lance, resposta, lance...).
    * `user_moves`: quantos lances o jogador precisa acertar (continuação da linha).
    * `fsrs`: estado do agendador FSRS (`fsrs.Card.to_dict()`).
    """

    __tablename__ = "cards"
    __table_args__ = (
        UniqueConstraint("user_id", "source", "position_key", "played_uci", name="uq_cards_identity"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    source: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    game_id: Mapped[int | None] = mapped_column(ForeignKey("games.id"), nullable=True)
    position_key: Mapped[str] = mapped_column(String(100))
    fen: Mapped[str] = mapped_column(String(100))
    played_uci: Mapped[str] = mapped_column(String(5), default="")
    mode: Mapped[str] = mapped_column(String(8))
    line: Mapped[list] = mapped_column(JSON, default=list)
    user_moves: Mapped[int] = mapped_column(Integer, default=1)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    fsrs: Mapped[dict] = mapped_column(JSON)
    due: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    reps: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    suspended: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Review(Base):
    """Log bruto de cada revisão (permite recalibrar o FSRS e gerar estatísticas)."""

    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    card_id: Mapped[int] = mapped_column(ForeignKey("cards.id"), index=True)
    reviewed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    rating: Mapped[int] = mapped_column(Integer)  # 1 Again · 2 Hard · 3 Good · 4 Easy
    outcome: Mapped[str] = mapped_column(String(16))  # pass | partial | fail | gave_up | repeated
    source: Mapped[str] = mapped_column(String(16), default="review")  # review | game
    was_new: Mapped[bool] = mapped_column(Boolean, default=False)
    elapsed_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hint_used: Mapped[bool] = mapped_column(Boolean, default=False)


class UserState(Base):
    """Preferências e progresso do front (resultados, sequência, rating, log...)."""

    __tablename__ = "user_state"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[object] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class PlayerRating(Base):
    """Rating Glicko-2 do jogador. `kind`: "puzzle" (rating tático)."""

    __tablename__ = "player_ratings"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    rating: Mapped[float] = mapped_column(Float)
    rd: Mapped[float] = mapped_column(Float)
    vol: Mapped[float] = mapped_column(Float)
    games: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PuzzleAttempt(Base):
    """Primeira tentativa de um puzzle (só ela conta para o rating)."""

    __tablename__ = "puzzle_attempts"
    __table_args__ = (UniqueConstraint("user_id", "puzzle_id", name="uq_attempts_user_puzzle"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    puzzle_id: Mapped[str] = mapped_column(String(32))
    attempted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    win: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(String(16))  # solved | wrong | hint
    puzzle_rating: Mapped[float] = mapped_column(Float)
    rating_before: Mapped[float] = mapped_column(Float)
    rating_after: Mapped[float] = mapped_column(Float)
    rd_after: Mapped[float] = mapped_column(Float)


class RepertoireLine(Base):
    """Linha de abertura do repertório (lances em SAN a partir da posição inicial).

    `color` é o lado do jogador. Linhas da mesma cor formam uma árvore: o
    adversário pode ter várias respostas, mas o jogador tem um só lance por
    posição (ver `RepertoireNode`).
    """

    __tablename__ = "repertoire_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    color: Mapped[str] = mapped_column(String(5))  # white | black
    name: Mapped[str] = mapped_column(String(200))
    eco: Mapped[str | None] = mapped_column(String(3), nullable=True)
    moves: Mapped[list] = mapped_column(JSON)  # SAN
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    drilled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class RepertoireNode(Base):
    """Posição do repertório em que é a vez do jogador, com o lance dele.

    Cada nó tem seu próprio estado FSRS: revisar a linha revisa os nós dela.
    """

    __tablename__ = "repertoire_nodes"
    __table_args__ = (UniqueConstraint("user_id", "color", "position_key", name="uq_repertoire_node"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    color: Mapped[str] = mapped_column(String(5))
    position_key: Mapped[str] = mapped_column(String(100))
    move_uci: Mapped[str] = mapped_column(String(5))
    move_san: Mapped[str] = mapped_column(String(10))
    fsrs: Mapped[dict] = mapped_column(JSON)
    due: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    reps: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    last_review: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class LessonProgress(Base):
    """Conjunto de prática de uma lição (ids de puzzles) e quando terminou.

    O acerto de cada puzzle vem de `PuzzleAttempt`: a prática usa o mesmo
    caminho dos puzzles comuns e conta para o rating tático.
    """

    __tablename__ = "lesson_progress"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    lesson_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    puzzle_ids: Mapped[list] = mapped_column(JSON)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class CcatAttempt(Base):
    """Primeira resposta a um item dos modos CCAT (Ameaças e Blunder check).

    `ref` é o id do puzzle (Ameaças) ou do item do blunder check; `detail`
    guarda o que errou (casas esquecidas, alarme falso, refutação achada...).
    """

    __tablename__ = "ccat_attempts"
    __table_args__ = (UniqueConstraint("user_id", "mode", "ref", name="uq_ccat_user_mode_ref"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    mode: Mapped[str] = mapped_column(String(10))  # threats | blunder
    ref: Mapped[str] = mapped_column(String(32))
    correct: Mapped[bool] = mapped_column(Boolean)
    detail: Mapped[dict] = mapped_column(JSON)
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


# ----------------------------------------------------------- conexão ------

_lock = threading.Lock()
_engine: Engine | None = None
_sessionmaker: sessionmaker | None = None


def _alembic_config(url: str):
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def migrate(engine: Engine) -> None:
    """Aplica as migrações pendentes (alembic upgrade head)."""
    from alembic import command

    cfg = _alembic_config(str(engine.url.render_as_string(hide_password=False)))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def get_engine() -> Engine:
    global _engine, _sessionmaker
    if _engine is None:
        with _lock:
            if _engine is None:
                url = database_url()
                kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
                engine = create_engine(url, **kwargs)
                migrate(engine)
                _sessionmaker = sessionmaker(engine, expire_on_commit=False)
                _engine = engine
    return _engine


def reset(url: str | None = None) -> None:
    """Descarta a conexão atual (testes). A próxima sessão usa `url` ou o env."""
    global _engine, _sessionmaker
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _sessionmaker = None
        if url is not None:
            os.environ["CHESSCHECK_DB_URL"] = url


def session() -> Session:
    get_engine()
    assert _sessionmaker is not None
    return _sessionmaker()


def get_session() -> Iterator[Session]:
    """Dependência do FastAPI: uma sessão por requisição."""
    s = session()
    try:
        yield s
    finally:
        s.close()


def ensure_user(s: Session, user_id: int = DEFAULT_USER_ID) -> User:
    user = s.get(User, user_id)
    if user is None:
        user = User(id=user_id)
        s.add(user)
        s.commit()
    return user


def get_state(s: Session, user_id: int) -> dict:
    rows = s.scalars(select(UserState).where(UserState.user_id == user_id))
    return {r.key: r.value for r in rows}


def set_state(s: Session, user_id: int, key: str, value: object) -> None:
    row = s.get(UserState, (user_id, key))
    if row is None:
        s.add(UserState(user_id=user_id, key=key, value=value))
    else:
        row.value = value
        row.updated_at = utcnow()
