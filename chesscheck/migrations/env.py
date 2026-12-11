"""Ambiente do Alembic para o ChessCheck 2000.

Uso pela linha de comando (na raiz do projeto):

    alembic upgrade head
    alembic revision --autogenerate -m "descrição"

A URL do banco vem de `CHESSCHECK_DB_URL` (ou do SQLite padrão), como no app.
"""

from alembic import context
from sqlalchemy import create_engine

from chesscheck.db import Base, database_url

config = context.config
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url") or database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:  # chamado pelo app (chesscheck.db.migrate)
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    engine = create_engine(config.get_main_option("sqlalchemy.url") or database_url())
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
