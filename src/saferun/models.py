"""The action ledger: one row for every action an agent asked for."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, DateTime, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Action(Base):
    __tablename__ = "actions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    # unique=True is the safety net: the database itself refuses a second insert.
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[str] = mapped_column(String(100), index=True)
    step_id: Mapped[str] = mapped_column(String(100))
    tool: Mapped[str] = mapped_column(String(50))
    args: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    result: Mapped[dict | None] = mapped_column(JSON, default=None)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    attempts: Mapped[int] = mapped_column(default=1)
    client: Mapped[str | None] = mapped_column(String(100), default=None, index=True)
    approval_reason: Mapped[str | None] = mapped_column(Text, default=None)
    decided_by: Mapped[str | None] = mapped_column(String(100), default=None)
    decision_note: Mapped[str | None] = mapped_column(Text, default=None)
    started_seq: Mapped[int | None] = mapped_column(default=None)  # order the tool was started
    undo_status: Mapped[str | None] = mapped_column(String(20), default=None)
    undo_result: Mapped[dict | None] = mapped_column(JSON, default=None)
    undo_error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class Start(Base):
    """One row each time a tool is started. Its id orders steps; clocks are too coarse to."""

    __tablename__ = "starts"

    id: Mapped[int] = mapped_column(primary_key=True)
    action_id: Mapped[str] = mapped_column(String(32))


class ClosedRun(Base):
    """An undone run. Nothing new may start in it."""

    __tablename__ = "closed_runs"

    run_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    owner: Mapped[str] = mapped_column(String(100), primary_key=True)  # "" means everyone


class Plan(Base):
    """A recovery plan: drafted by the assistant, run only if a person approves it."""

    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid4().hex)
    run_id: Mapped[str] = mapped_column(String(100), index=True)
    status: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(100))  # "rules" or the model's name
    explanation: Mapped[str] = mapped_column(Text)
    steps: Mapped[list] = mapped_column(JSON)
    results: Mapped[list | None] = mapped_column(JSON, default=None)
    note: Mapped[str | None] = mapped_column(Text, default=None)
    fingerprint: Mapped[str] = mapped_column(String(64))  # the run's state when drafted
    created_by: Mapped[str] = mapped_column(String(100))
    decided_by: Mapped[str | None] = mapped_column(String(100), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Event(Base):
    """One line of a run's history. Rows are only ever added."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)  # also the order
    run_id: Mapped[str] = mapped_column(String(100), index=True)
    action_id: Mapped[str | None] = mapped_column(String(32), default=None)
    step_id: Mapped[str | None] = mapped_column(String(100), default=None)
    tool: Mapped[str | None] = mapped_column(String(50), default=None)
    client: Mapped[str | None] = mapped_column(String(100), default=None)  # whose action
    kind: Mapped[str] = mapped_column(String(30))
    actor: Mapped[str] = mapped_column(String(100))  # who or what caused it
    detail: Mapped[str | None] = mapped_column(Text, default=None)
    trace_id: Mapped[str | None] = mapped_column(String(32), default=None)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Effect(Base):
    """What the fake payment and email providers did. It stands in for their databases."""

    __tablename__ = "effects"
    __table_args__ = (UniqueConstraint("tool", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tool: Mapped[str] = mapped_column(String(50))
    key: Mapped[str | None] = mapped_column(String(100))
    data: Mapped[dict] = mapped_column(JSON)
