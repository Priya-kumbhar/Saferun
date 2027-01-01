"""Database connection. SQLite for local work, PostgreSQL when hosted."""

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from saferun.models import Base


def normalize_url(url: str) -> str:
    """Hosting providers give postgres:// URLs; SQLAlchemy needs the driver name."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


# Columns added after version 0.1.0, with the SQL that adds each one.
ADDED_COLUMNS = {
    "attempts": "INTEGER NOT NULL DEFAULT 1",
    "client": "VARCHAR(100)",
    "approval_reason": "TEXT",
    "decided_by": "VARCHAR(100)",
    "decision_note": "TEXT",
    "started_seq": "INTEGER",
    "undo_status": "VARCHAR(20)",
    "undo_result": "JSON",
    "undo_error": "TEXT",
}


def _upgrade(engine: Engine) -> None:
    """Add columns that older databases lack. A migration tool replaces this in Phase 8."""
    columns = {column["name"] for column in inspect(engine).get_columns("actions")}
    with engine.begin() as connection:
        for name, definition in ADDED_COLUMNS.items():
            if name not in columns:
                connection.execute(text(f"ALTER TABLE actions ADD COLUMN {name} {definition}"))


def engine_options(url: str) -> dict:
    if url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    # Connection poolers (Neon's default) can break server-side prepared statements.
    return {"connect_args": {"prepare_threshold": None}}


def create_session_factory(url: str) -> sessionmaker[Session]:
    url = normalize_url(url)
    options = engine_options(url)
    # pool_pre_ping replaces connections that a sleeping hosted database has dropped.
    engine = create_engine(url, pool_pre_ping=True, **options)
    Base.metadata.create_all(engine)
    _upgrade(engine)
    return sessionmaker(engine, expire_on_commit=False)
