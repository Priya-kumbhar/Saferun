"""Database connection and migrations. SQLite for local work, PostgreSQL when hosted."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

MIGRATIONS = Path(__file__).parent / "migrations"
_MIGRATION_LOCK = 727_001  # any fixed number; it names one PostgreSQL advisory lock
_SQLITE_WAIT_SECONDS = 30


def normalize_url(url: str) -> str:
    """Hosting providers give postgres:// URLs; SQLAlchemy needs the driver name."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def engine_options(url: str) -> dict:
    if url.startswith("sqlite"):
        wait = {"check_same_thread": False, "timeout": _SQLITE_WAIT_SECONDS}
        return {"connect_args": wait}
    # Connection poolers (Neon's default) can break server-side prepared statements.
    return {"connect_args": {"prepare_threshold": None}}


def _use_write_ahead_log(connection, _) -> None:
    """Readers stop blocking the writer. Commits still reach the disk before we act."""
    cursor = connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


def migrate(engine: Engine) -> None:
    """Bring the database to the latest version. Safe to call on every start."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            # Two servers starting together must not migrate at the same time.
            connection.execute(text(f"SELECT pg_advisory_xact_lock({_MIGRATION_LOCK})"))
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def create_session_factory(url: str) -> sessionmaker[Session]:
    url = normalize_url(url)
    # pool_pre_ping replaces connections that a sleeping hosted database has dropped.
    engine = create_engine(url, pool_pre_ping=True, **engine_options(url))
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _use_write_ahead_log)
    migrate(engine)
    return sessionmaker(engine, expire_on_commit=False)
