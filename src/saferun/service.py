"""The safety rules. See docs/DESIGN.md for the tables this code implements."""

import hashlib
import json
import logging
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from saferun import history
from saferun.models import Action, ClosedRun, Event, Start
from saferun.policy import Policy
from saferun.tools import Tool, ToolError
from saferun.tracing import span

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


class ActionNotFound(Exception):
    pass


class NotAwaitingApproval(Exception):
    pass


class RunNotFound(Exception):
    pass


UNDONE_NOTE = "the run was undone"


@dataclass(frozen=True)
class Outcome:
    action_id: str
    run_id: str
    step_id: str
    tool: str
    status: str  # awaiting_approval | rejected | pending | succeeded | failed | unknown
    result: dict | None
    error: str | None
    replayed: bool = False
    attempts: int = 1
    client: str | None = None
    approval_reason: str | None = None
    decided_by: str | None = None
    decision_note: str | None = None
    undo_status: str | None = None  # None | pending | done | failed | unknown
    undo_error: str | None = None


def _item(row: Action) -> dict:
    return {"action_id": row.id, "step_id": row.step_id, "tool": row.tool}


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
        row.client,
        row.approval_reason,
        row.decided_by,
        row.decision_note,
        row.undo_status,
        row.undo_error,
    )


class ActionService:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        registry: dict[str, Tool],
        policy: Policy | None = None,
    ) -> None:
        self._sessions = sessions
        self._registry = registry
        self._policy = policy or Policy()

    def execute(
        self,
        run_id: str,
        step_id: str,
        tool_name: str,
        raw_args: dict,
        client: str | None = None,
    ) -> Outcome:
        with span("saferun.execute", run_id=run_id, step_id=step_id, tool=tool_name) as current:
            outcome = self._execute(run_id, step_id, tool_name, raw_args, client)
            current.set_attribute("saferun.status", outcome.status)
            current.set_attribute("saferun.replayed", outcome.replayed)
            return outcome

    def _execute(
        self, run_id: str, step_id: str, tool_name: str, raw_args: dict, client: str | None
    ) -> Outcome:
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
        reason = self._policy.approval_reason(tool, clean)

        row = Action(
            idempotency_key=key,
            request_hash=request_hash,
            run_id=run_id,
            step_id=step_id,
            tool=tool_name,
            args=clean,
            client=client,
            approval_reason=reason,
            status="awaiting_approval" if reason else "pending",
        )
        # Rule 1: save the intent BEFORE touching the outside world.
        with self._sessions() as session:
            session.add(row)
            try:
                session.flush()  # a duplicate fails here
                kind = "held" if reason else "requested"
                history.record(session, kind, client, action=row, detail=reason)
                session.commit()
                if reason:
                    if self._is_closed(session, run_id, client):
                        return self._refuse(row.id, "awaiting_approval")
                    return _outcome(row)  # a person decides; nothing runs yet
                action_id, attempt = row.id, 1
            except IntegrityError:
                session.rollback()
                existing = session.scalars(
                    select(Action).where(Action.idempotency_key == key)
                ).one()
                other_owner = existing.client and client and existing.client != client
                if existing.request_hash != request_hash or other_owner:
                    raise IdempotencyConflict(
                        "this run_id and step_id were used for a different request"
                    ) from None
                if not self._claim_retry(session, existing):
                    history.record(session, "duplicate_blocked", client, action=existing)
                    session.commit()
                    return _outcome(existing, replayed=True)
                action_id, attempt = existing.id, existing.attempts

        return self._run(tool, args, key, action_id, attempt)

    def _run(self, tool: Tool, args, key: str, action_id: str, attempt: int) -> Outcome:
        # Every path to a tool comes through here, after its intent is committed. So either
        # we see that the run was undone, or the undo sees this action.
        with self._sessions() as session:
            start = Start(action_id=action_id)
            session.add(start)
            session.flush()
            row = session.get(Action, action_id)
            row.started_seq = start.id
            closed = self._is_closed(session, row.run_id, row.client)
            if not closed:
                history.record(session, "started", row.client, action=row)
            session.commit()
        if closed:
            return self._refuse(action_id, "pending")
        with span("saferun.tool", tool=tool.name, attempt=attempt) as current:
            try:
                result, status, error = tool.run(args, key), "succeeded", None
            except ToolError as exc:
                result, status, error = None, "failed", str(exc)
            except Exception as exc:
                # Rule 2: when we cannot tell what happened, say so. Never guess.
                log.warning("outcome unknown for action %s: %r", action_id, exc)
                result, status, error = None, "unknown", f"{type(exc).__name__}: {exc}"
            current.set_attribute("saferun.status", status)
        return self._record(action_id, attempt, status, result, error)

    def _is_closed(self, session: Session, run_id: str, client: str | None) -> bool:
        query = select(ClosedRun.run_id).where(
            ClosedRun.run_id == run_id, ClosedRun.owner.in_(["", client or ""])
        )
        return session.scalars(query).first() is not None

    def _refuse(self, action_id: str, expected: str) -> Outcome:
        with self._sessions() as session:
            self._change(
                session,
                [Action.id == action_id, Action.status == expected],
                {"status": "rejected", "decision_note": UNDONE_NOTE},
                "rejected",
                "system",
                UNDONE_NOTE,
            )
            session.commit()
        return self.get_action(action_id)

    def _change(
        self,
        session: Session,
        where: list,
        values: dict,
        kind: str,
        actor: str | None = None,
        detail: str | None = None,
    ) -> int:
        """Update one action and, only if it really changed, record it. The caller commits."""
        action_id = session.scalars(select(Action.id).where(*where)).first()
        if action_id is None:
            return 0
        changed = session.execute(
            update(Action).where(Action.id == action_id, *where).values(**values)
        ).rowcount
        if changed:
            row = session.get(Action, action_id, populate_existing=True)
            history.record(session, kind, actor or row.client, action=row, detail=detail)
        return changed

    def undo_run(self, run_id: str, client: str | None = None, by: str | None = None) -> dict:
        """Reverse a run's finished steps, newest first. Safe to call again.

        With a client, only that client's actions are touched. `by` names who asked.
        """
        with span("saferun.undo", run_id=run_id):
            return self._undo_run(run_id, client, by or client)

    def _undo_run(self, run_id: str, client: str | None, by: str | None) -> dict:
        scope = [Action.run_id == run_id]
        if client:
            scope.append(Action.client == client)
        with self._sessions() as session:
            if session.scalars(select(Action.id).where(*scope)).first() is None:
                raise RunNotFound(run_id)
            # Close first, then read: a step that starts after this is refused.
            session.add(ClosedRun(run_id=run_id, owner=client or ""))
            try:
                session.flush()
                history.record(session, "run_closed", by, run_id=run_id, owner=client)
                session.commit()
            except IntegrityError:
                session.rollback()  # closed by an earlier call
            held = [*scope, Action.status == "awaiting_approval"]
            rejected = {"status": "rejected", "decision_note": UNDONE_NOTE}
            while self._change(session, held, rejected, "rejected", by, UNDONE_NOTE):
                pass
            session.commit()
            rows = list(session.scalars(select(Action).where(*scope)))
        rows.sort(key=lambda row: (row.started_seq or 0, row.created_at), reverse=True)

        undone, cannot_undo, blocked = [], [], None
        for row in rows:
            if row.status in ("failed", "rejected"):
                continue  # certainly did not happen
            tool = self._registry.get(row.tool)
            if tool is None or tool.undo is None:
                cannot_undo.append(_item(row))
                continue
            if row.status != "succeeded":
                blocked = {**_item(row), "reason": f"the step is still {row.status}"}
                break
            state = self._compensate(tool, row, by)
            if state != "done":
                # Stop: undoing an older step before a newer one could break things.
                blocked = {**_item(row), "reason": f"the undo is {state}"}
                break
            undone.append(_item(row))

        return {
            "run_id": run_id,
            "status": "incomplete" if blocked or cannot_undo else "undone",
            "undone": undone,
            "cannot_undo": cannot_undo,
            "blocked_by": blocked,
        }

    def _compensate(self, tool: Tool, row: Action, by: str | None) -> str:
        with self._sessions() as session:
            claimed = self._change(
                session,
                [
                    Action.id == row.id,
                    or_(Action.undo_status.is_(None), Action.undo_status == "failed"),
                ],
                {"undo_status": "pending", "undo_error": None},
                "undo_started",
                by,
            )
            session.commit()
            if not claimed:
                return session.get(Action, row.id).undo_status
        try:
            result, status, error = tool.undo(row.result, row.idempotency_key), "done", None
        except ToolError as exc:
            result, status, error = None, "failed", str(exc)
        except Exception as exc:
            log.warning("undo outcome unknown for action %s: %r", row.id, exc)
            result, status, error = None, "unknown", f"{type(exc).__name__}: {exc}"
        with self._sessions() as session:
            self._change(
                session,
                [
                    Action.id == row.id,
                    or_(Action.undo_status.is_(None), Action.undo_status != "done"),
                ],
                {"undo_status": status, "undo_result": result, "undo_error": error},
                f"undo_{status}",
                by,
                error,
            )
            session.commit()
        return status

    def _settle_undos(self, cutoff: datetime) -> int:
        """Settle undos interrupted by a crash or a lost reply, by asking the provider."""
        query = (
            select(Action)
            .where(Action.updated_at <= cutoff, Action.undo_status.in_(["pending", "unknown"]))
            .order_by(Action.updated_at)
            .limit(RECOVERY_BATCH)
        )
        with self._sessions() as session:
            rows = list(session.scalars(query))

        settled = 0
        for row in rows:
            tool = self._registry.get(row.tool)
            if tool is None or tool.undo_lookup is None:
                continue
            try:
                found = tool.undo_lookup(row.idempotency_key)
            except Exception as exc:
                log.warning("could not check undo of action %s: %r", row.id, exc)
                continue
            with self._sessions() as session:
                state = "failed" if found is None else "done"
                settled += self._change(
                    session,
                    [Action.id == row.id, Action.undo_status == row.undo_status],
                    {"undo_status": state, "undo_result": found, "undo_error": None},
                    f"undo_{state}",
                    "recovery",
                )
                session.commit()
        return settled

    def run_facts(self, run_id: str) -> tuple[list[dict], bool]:
        """A run's steps without arguments or results, and whether the run is closed."""
        with self._sessions() as session:
            rows = list(session.scalars(select(Action).where(Action.run_id == run_id)))
            closed = (
                session.scalars(select(ClosedRun.run_id).where(ClosedRun.run_id == run_id)).first()
                is not None
            )
        if not rows:
            raise RunNotFound(run_id)
        rows.sort(key=lambda row: (row.started_seq or 0, row.created_at))
        facts = []
        for row in rows:
            tool = self._registry.get(row.tool)
            facts.append(
                {
                    "step_id": row.step_id,
                    "tool": row.tool,
                    "status": row.status,
                    "attempts": row.attempts,
                    "undo_status": row.undo_status,
                    "can_undo": bool(tool and tool.undo),
                    "can_check": bool(tool and tool.lookup),
                }
            )
        return facts, closed

    def retry(self, run_id: str, step_id: str) -> Outcome:
        """Send a stored request again. The usual rules decide whether it may run."""
        query = select(Action).where(Action.run_id == run_id, Action.step_id == step_id)
        with self._sessions() as session:
            row = session.scalars(query).one()
        return self.execute(run_id, step_id, row.tool, row.args, client=row.client)

    def approve(self, action_id: str, approver: str) -> Outcome:
        """Let a held action run. Only the first decision counts."""
        row = self._held(action_id)
        tool = self._registry.get(row.tool)
        if tool is None:
            raise UnknownTool(row.tool)
        args = tool.args_model.model_validate(row.args)
        self._decide(action_id, "approved", approver, status="pending", decided_by=approver)
        return self._run(tool, args, row.idempotency_key, action_id, row.attempts)

    def reject(self, action_id: str, approver: str, note: str | None = None) -> Outcome:
        self._held(action_id)
        self._decide(
            action_id,
            "rejected",
            approver,
            status="rejected",
            decided_by=approver,
            decision_note=note,
        )
        return self.get_action(action_id)

    def _held(self, action_id: str) -> Action:
        with self._sessions() as session:
            row = session.get(Action, action_id)
        if row is None:
            raise ActionNotFound(action_id)
        return row

    def _decide(self, action_id: str, kind: str, actor: str, **values: str | None) -> None:
        """Rule 5: move out of awaiting_approval exactly once, even if two people click."""
        with self._sessions() as session:
            changed = self._change(
                session,
                [Action.id == action_id, Action.status == "awaiting_approval"],
                values,
                kind,
                actor,
                values.get("decision_note"),
            )
            session.commit()
        if changed != 1:
            raise NotAwaitingApproval("this action is not waiting for approval")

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
        if claimed:
            history.record(session, "retry", existing.client, action=existing)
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
            # "unknown" also replaces "failed": recovery may have asked the provider while
            # this very call was still running, and found nothing only because it was early.
            replaceable = ["pending", "unknown"] + (["failed"] if status == "unknown" else [])
            allowed = [Action.attempts == attempt, Action.status.in_(replaceable)]
        with self._sessions() as session:
            self._change(
                session,
                [Action.id == action_id, *allowed],
                {"status": status, "result": result, "error": error},
                status,
                detail=error,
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
        report["undos"] = self._settle_undos(cutoff)
        for row in rows:
            status, result, error = self._ask_provider(row)
            with self._sessions() as session:
                # Change the row only if nobody else has since we read it.
                unchanged_since_read = [
                    Action.id == row.id,
                    Action.status == row.status,
                    Action.attempts == row.attempts,
                ]
                values = {"status": status, "result": result, "error": error}
                if status == row.status:  # still unknown: nothing new to write down
                    changed = session.execute(
                        update(Action).where(*unchanged_since_read).values(**values)
                    ).rowcount
                else:
                    changed = self._change(
                        session, unchanged_since_read, values, status, "recovery", error
                    )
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

    def list_runs(self, client: str | None = None, limit: int = 50) -> list[dict]:
        """Newest runs first, with how many actions are in each state."""
        owned = [Action.client == client] if client else []
        latest = func.max(Action.updated_at)
        with self._sessions() as session:
            runs = session.execute(
                select(Action.run_id, latest)
                .where(*owned)
                .group_by(Action.run_id)
                .order_by(latest.desc())
                .limit(limit)
            ).all()
            counts = session.execute(
                select(Action.run_id, Action.status, func.count())
                .where(Action.run_id.in_([run_id for run_id, _ in runs]), *owned)
                .group_by(Action.run_id, Action.status)
            ).all()
        found = []
        for run_id, updated in runs:
            statuses = {status: number for run, status, number in counts if run == run_id}
            found.append(
                {
                    "run_id": run_id,
                    "actions": sum(statuses.values()),
                    "statuses": statuses,
                    "updated_at": updated.isoformat(),
                }
            )
        return found

    def timeline(self, run_id: str, client: str | None = None) -> dict:
        """A run's actions now, and everything that happened to them."""
        actions = select(Action).where(Action.run_id == run_id).order_by(Action.created_at)
        events = select(Event).where(Event.run_id == run_id).order_by(Event.id)
        if client:
            actions = actions.where(Action.client == client)
            events = events.where(Event.client == client)
        with self._sessions() as session:
            rows = list(session.scalars(actions))
            if not rows:
                raise RunNotFound(run_id)
            return {
                "run_id": run_id,
                "actions": [asdict(_outcome(row)) for row in rows],
                "events": [history.view(event) for event in session.scalars(events)],
            }

    def get_action(self, action_id: str) -> Outcome | None:
        with self._sessions() as session:
            row = session.get(Action, action_id)
            return _outcome(row) if row else None

    def list_actions(
        self, limit: int = 50, status: str | None = None, client: str | None = None
    ) -> list[Outcome]:
        query = select(Action).order_by(Action.created_at.desc()).limit(limit)
        if status:
            query = query.where(Action.status == status)
        if client:
            query = query.where(Action.client == client)
        with self._sessions() as session:
            return [_outcome(row) for row in session.scalars(query)]
