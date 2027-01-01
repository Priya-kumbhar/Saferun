"""Phase 8: the database schema is built and upgraded by migrations."""

import sqlite3
from threading import Timer

from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text

from saferun.db import create_session_factory
from saferun.models import Base
from saferun.service import ActionService
from saferun.tools import build_registry


def engine_for(url):
    return create_session_factory(url).kw["bind"]


def differences(engine):
    """What the models expect that the database does not have, or the reverse."""
    with engine.connect() as connection:
        return compare_metadata(MigrationContext.configure(connection), Base.metadata)


def version(engine):
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()


def test_a_new_database_matches_the_models(database_url):
    engine = engine_for(database_url)

    assert version(engine) == "0001"
    assert differences(engine) == []


def test_starting_again_changes_nothing(database_url):
    engine_for(database_url).dispose()

    engine = engine_for(database_url)

    assert version(engine) == "0001"


def test_a_database_made_before_migrations_is_adopted_with_its_data(database_url):
    first = engine_for(database_url)
    with first.begin() as connection:
        connection.execute(text("DROP TABLE alembic_version"))
        connection.execute(text("INSERT INTO closed_runs (run_id, owner) VALUES ('kept', '')"))
    first.dispose()

    engine = engine_for(database_url)

    assert version(engine) == "0001"
    assert "closed_runs" in inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert connection.execute(text("SELECT run_id FROM closed_runs")).scalar() == "kept"


def test_missing_tables_columns_and_indexes_are_added(database_url):
    first = engine_for(database_url)
    with first.begin() as connection:
        connection.execute(text("DROP TABLE alembic_version"))
        connection.execute(text("DROP TABLE events"))
        connection.execute(text("DROP INDEX ix_actions_client"))
        connection.execute(text("ALTER TABLE actions DROP COLUMN client"))
    first.dispose()

    assert differences(engine_for(database_url)) == []


def test_a_writer_waits_for_a_busy_sqlite_instead_of_failing(tmp_path, world):
    path = tmp_path / "busy.db"
    url = f"sqlite:///{path.as_posix()}"
    service = ActionService(create_session_factory(url), build_registry(world))
    other = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    other.execute("BEGIN IMMEDIATE")  # another writer holds the database
    release = Timer(7, lambda: other.execute("COMMIT"))  # longer than SQLite's default wait
    release.start()
    try:
        args = {"customer_id": "c", "amount_minor": 1, "currency": "AED"}
        outcome = service.execute("r", "s", "payment", args)
    finally:
        release.join()
        other.close()

    assert outcome.status == "succeeded"
