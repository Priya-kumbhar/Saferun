"""The safety rules. See docs/DESIGN.md for the tables this code implements."""

import hashlib
import json
import logging
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from saferun.models import Action
from saferun.tools import Tool, ToolError

log = logging.getLogger(__name__)


class UnknownTool(Exception):
    pass


class InvalidArguments(Exception):
    def __init__(self, errors: list) -> None:
        super().__init__("invalid tool arguments")
        self.errors = errors


class IdempotencyConflict(Exception):
    pass


@dataclass(frozen=True)
class Outcome:
    action_id: str
    run_id: str
    step_id: str
    tool: str
    status: str  # pending | succeeded | failed | unknown
    result: dict | None
    error: str | None
    replayed: bool = False


def _digest(value: object) -> str:
    # JSON keeps the parts separate, so ("a:b", "c") cannot collide with ("a", "b:c").
    text = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _outcome(row: Action, replayed: bool = False) -> Outcome:
    return Outcome(
        row.id, row.run_id, row.step_id, row.tool, row.status, row.result, row.error, replayed
    )


class ActionService:
    def __init__(self, sessions: sessionmaker[Session], registry: dict[str, Tool]) -> None:
        self._sessions = sessions
        self._registry = registry

    def execute(self, run_id: str, step_id: str, tool_name: str, raw_args: dict) -> Outcome:
        tool = self._registry.get(tool_name)
        if tool is None:
            raise UnknownTool(tool_name)
        try:
            args = tool.args_model.model_validate(raw_args)
        except ValidationError as exc:
            raise InvalidArguments(
                exc.errors(include_url=False, include_input=False, include_context=False)
            ) from exc

        clean = args.model_dump(mode="json")
        key = _digest([run_id, step_id])
        request_hash = _digest([tool_name, clean])

        row = Action(
            idempotency_key=key,
            request_hash=request_hash,
            run_id=run_id,
            step_id=step_id,
            tool=tool_name,
            args=clean,
        )
        # Rule 1: save the intent BEFORE touching the outside world.
        with self._sessions() as session:
            session.add(row)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                return self._replay(session, key, request_hash)

        try:
            result, status, error = tool.run(args), "succeeded", None
        except ToolError as exc:
            result, status, error = None, "failed", str(exc)
        except Exception as exc:
            # Rule 2: when we cannot tell what happened, say so. Never guess.
            log.warning("outcome unknown for action %s: %r", row.id, exc)
            result, status, error = None, "unknown", f"{type(exc).__name__}: {exc}"

        with self._sessions() as session:
            saved = session.get(Action, row.id)
            saved.status, saved.result, saved.error = status, result, error
            session.commit()
            return _outcome(saved)

    def _replay(self, session: Session, key: str, request_hash: str) -> Outcome:
        existing = session.scalars(select(Action).where(Action.idempotency_key == key)).one()
        if existing.request_hash != request_hash:
            raise IdempotencyConflict("this run_id and step_id were used for a different request")
        return _outcome(existing, replayed=True)

    def get_action(self, action_id: str) -> Outcome | None:
        with self._sessions() as session:
            row = session.get(Action, action_id)
            return _outcome(row) if row else None

    def list_actions(self, limit: int = 50) -> list[Outcome]:
        query = select(Action).order_by(Action.created_at.desc()).limit(limit)
        with self._sessions() as session:
            return [_outcome(row) for row in session.scalars(query)]
