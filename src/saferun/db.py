"""Database connection. SQLite for local work, PostgreSQL when hosted."""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from saferun.models import Base


def normalize_url(url: str) -> str:
    """Hosting providers give postgres:// URLs; SQLAlchemy needs the driver name."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def create_session_factory(url: str) -> sessionmaker[Session]:
    url = normalize_url(url)
    options = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    # pool_pre_ping replaces connections that a sleeping hosted database has dropped.
    engine = create_engine(url, pool_pre_ping=True, **options)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
