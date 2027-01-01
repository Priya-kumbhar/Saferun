"""The schema as of version 0.7, also able to adopt databases made before migrations existed.

The tables are written out here, not imported from models.py: a migration must keep meaning the
same thing after the models change. Add later changes as new files (0002, ...).
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

schema = sa.MetaData()


def _id():
    return sa.Column("id", sa.String(32), primary_key=True)


def _time(name):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False)


def _text(name, length=None, **options):
    kind = sa.String(length) if length else sa.Text()
    return sa.Column(name, kind, **{"nullable": False, **options})


sa.Table(
    "actions",
    schema,
    _id(),
    _text("idempotency_key", 64),
    _text("request_hash", 64),
    _text("run_id", 100, index=True),
    _text("step_id", 100),
    _text("tool", 50),
    sa.Column("args", sa.JSON, nullable=False),
    _text("status", 20),
    sa.Column("result", sa.JSON),
    _text("error", nullable=True),
    # The default fills rows that existed before this column did.
    sa.Column("attempts", sa.Integer, nullable=False, server_default="1"),
    _text("client", 100, nullable=True, index=True),
    _text("approval_reason", nullable=True),
    _text("decided_by", 100, nullable=True),
    _text("decision_note", nullable=True),
    sa.Column("started_seq", sa.Integer),
    _text("undo_status", 20, nullable=True),
    sa.Column("undo_result", sa.JSON),
    _text("undo_error", nullable=True),
    _time("created_at"),
    _time("updated_at"),
    sa.UniqueConstraint("idempotency_key"),
)
sa.Table(
    "starts",
    schema,
    sa.Column("id", sa.Integer, primary_key=True),
    _text("action_id", 32),
)
sa.Table(
    "closed_runs",
    schema,
    sa.Column("run_id", sa.String(100), primary_key=True),
    sa.Column("owner", sa.String(100), primary_key=True),
)
sa.Table(
    "events",
    schema,
    sa.Column("id", sa.Integer, primary_key=True),
    _text("run_id", 100, index=True),
    _text("action_id", 32, nullable=True),
    _text("step_id", 100, nullable=True),
    _text("tool", 50, nullable=True),
    _text("client", 100, nullable=True),
    _text("kind", 30),
    _text("actor", 100),
    _text("detail", nullable=True),
    _text("trace_id", 32, nullable=True),
    _time("at"),
)
sa.Table(
    "plans",
    schema,
    _id(),
    _text("run_id", 100, index=True),
    _text("status", 20),
    _text("source", 100),
    _text("explanation"),
    sa.Column("steps", sa.JSON, nullable=False),
    sa.Column("results", sa.JSON),
    _text("note", nullable=True),
    _text("fingerprint", 64),
    _text("created_by", 100),
    _text("decided_by", 100, nullable=True),
    _time("created_at"),
)
sa.Table(
    "effects",
    schema,
    sa.Column("id", sa.Integer, primary_key=True),
    _text("tool", 50),
    _text("key", 100, nullable=True),
    sa.Column("data", sa.JSON, nullable=False),
    sa.UniqueConstraint("tool", "key"),
)


def upgrade() -> None:
    connection = op.get_bind()
    for table in schema.sorted_tables:
        table.create(connection, checkfirst=True)
        have = {column["name"] for column in sa.inspect(connection).get_columns(table.name)}
        for column in table.columns:
            if column.name not in have:
                op.add_column(table.name, column._copy())
        for index in table.indexes:
            index.create(connection, checkfirst=True)
