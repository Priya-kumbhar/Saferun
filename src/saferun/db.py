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


def _upgrade(engine: Engine) -> None:
    """Add columns that older databases lack. A migration tool replaces this in Phase 8."""
    columns = {column["name"] for column in inspect(engine).get_columns("actions")}
    if "attempts" not in columns:
        with engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE actions ADD COLUMN attempts INTEGER NOT NULL DEFAULT 1")
            )


def create_session_factory(url: str) -> sessionmaker[Session]:
    url = normalize_url(url)
    options = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    # pool_pre_ping replaces connections that a sleeping hosted database has dropped.
    engine = create_engine(url, pool_pre_ping=True, **options)
    Base.metadata.create_all(engine)
    _upgrade(engine)
    return sessionmaker(engine, expire_on_commit=False)
