"""Alembic's entry point. The application passes in an open connection (see db.migrate)."""

from alembic import context

context.configure(connection=context.config.attributes["connection"])
with context.begin_transaction():
    context.run_migrations()
