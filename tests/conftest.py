import os

import pytest
from sqlalchemy import text

from saferun.db import create_session_factory
from saferun.models import Base
from saferun.service import ActionService
from saferun.tools import FakeWorld, build_registry


@pytest.fixture
def database_url(tmp_path):
    """A fresh SQLite file, or TEST_DATABASE_URL (emptied first) to test on PostgreSQL."""
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        return f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    engine = create_session_factory(url).kw["bind"]
    Base.metadata.drop_all(engine)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
    engine.dispose()
    return url


@pytest.fixture
def world():
    return FakeWorld()


@pytest.fixture
def service(database_url, world):
    return ActionService(create_session_factory(database_url), build_registry(world))
