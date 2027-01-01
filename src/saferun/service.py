"""The safety rules. See docs/DESIGN.md for the tables this code implements."""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from saferun.models import Action
from saferun.tools import Tool, ToolError

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3  # how often a certainly-not-done action may be run
RECOVERY_BATCH = 100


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
    attempts: int = 1


def _digest(value: object) -> str:
    # JSON keeps the parts separate, so ("a:b", "c") cannot collide with ("a", "b:c").
    text = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _outcome(row: Action, replayed: bool = False) -> Outcome:
    return Outcome(
        row.id,
        row.run_id,
        row.step_id,
        row.tool,
        row.status,
        row.result,
        row.error,
        replayed,
        row.attempts,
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
                action_id, attempt = row.id, 1
            except IntegrityError:
                session.rollback()
                existing = session.scalars(
                    select(Action).where(Action.idempotency_key == key)
                ).one()
                if existing.request_hash != request_hash:
                    raise IdempotencyConflict(
                        "this run_id and step_id were used for a different request"
                    ) from None
                if not self._claim_retry(session, existing):
                    return _outcome(existing, replayed=True)
                action_id, attempt = existing.id, existing.attempts

        try:
            result, status, error = tool.run(args, key), "succeeded", None
        except ToolError as exc:
            result, status, error = None, "failed", str(exc)
        except Exception as exc:
            # Rule 2: when we cannot tell what happened, say so. Never guess.
            log.warning("outcome unknown for action %s: %r", action_id, exc)
            result, status, error = None, "unknown", f"{type(exc).__name__}: {exc}"
        return self._record(action_id, attempt, status, result, error)

    def _claim_retry(self, session: Session, existing: Action) -> bool:
        """Rule 3: only an action that certainly did not happen may run again, once at a time."""
        if existing.status != "failed" or existing.attempts >= MAX_ATTEMPTS:
            return False
        claimed = session.execute(
            update(Action)
            .where(
                Action.id == existing.id,
                Action.status == "failed",
                Action.attempts == existing.attempts,
            )
            .values(status="pending", attempts=existing.attempts + 1, error=None)
        ).rowcount
        session.commit()
        session.refresh(existing)
        return claimed == 1

    def _record(
        self, action_id: str, attempt: int, status: str, result: dict | None, error: str | None
    ) -> Outcome:
        """Rule 4: a confirmed success is never overwritten; other news must be current."""
        if status == "succeeded":
            allowed = [Action.status != "succeeded"]
        else:
            allowed = [Action.attempts == attempt, Action.status.in_(["pending", "unknown"])]
        with self._sessions() as session:
            session.execute(
                update(Action)
                .where(Action.id == action_id, *allowed)
                .values(status=status, result=result, error=error)
            )
            session.commit()
            return _outcome(session.get(Action, action_id))

    def recover(self, older_than: float) -> dict[str, int]:
        """Settle actions left `pending` by a crash, or `unknown` by a lost response."""
        cutoff = datetime.now(UTC) - timedelta(seconds=older_than)
        askable = [name for name, tool in self._registry.items() if tool.lookup]
        query = (
            select(Action)
            .where(
                Action.updated_at <= cutoff,
                or_(
                    Action.status == "pending",
                    and_(Action.status == "unknown", Action.tool.in_(askable)),
                ),
            )
            .order_by(Action.updated_at)
            .limit(RECOVERY_BATCH)
        )
        with self._sessions() as session:
            rows = list(session.scalars(query))

        report = {"examined": len(rows), "succeeded": 0, "failed": 0, "unknown": 0}
        for row in rows:
            status, result, error = self._ask_provider(row)
            with self._sessions() as session:
                # Change the row only if nobody else has since we read it.
                changed = session.execute(
                    update(Action)
                    .where(
                        Action.id == row.id,
                        Action.status == row.status,
                        Action.attempts == row.attempts,
                    )
                    .values(status=status, result=result, error=error)
                ).rowcount
                session.commit()
            report[status] += changed
        return report

    def _ask_provider(self, row: Action) -> tuple[str, dict | None, str | None]:
        tool = self._registry.get(row.tool)
        if tool is None or tool.lookup is None:
            return "unknown", None, "interrupted, and this tool cannot be asked what happened"
        try:
            found = tool.lookup(row.idempotency_key)
        except Exception as exc:
            log.warning("could not check action %s: %r", row.id, exc)
            return "unknown", None, f"could not check with the tool: {type(exc).__name__}"
        if found is None:
            return "failed", None, "reconciled: the tool has no record of this action"
        return "succeeded", found, None

    def get_action(self, action_id: str) -> Outcome | None:
        with self._sessions() as session:
            row = session.get(Action, action_id)
            return _outcome(row) if row else None

    def list_actions(self, limit: int = 50) -> list[Outcome]:
        query = select(Action).order_by(Action.created_at.desc()).limit(limit)
        with self._sessions() as session:
            return [_outcome(row) for row in session.scalars(query)]
