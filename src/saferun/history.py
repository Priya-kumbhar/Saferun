"""The run history. An event is added in the same transaction as the change it describes."""

from sqlalchemy.orm import Session

from saferun.models import Action, Event
from saferun.tracing import current_trace_id


def record(
    session: Session,
    kind: str,
    actor: str | None,
    *,
    action: Action | None = None,
    run_id: str | None = None,
    owner: str | None = None,
    detail: str | None = None,
) -> None:
    """Never pass arguments or results as detail."""
    session.add(
        Event(
            run_id=action.run_id if action else run_id,
            action_id=action.id if action else None,
            step_id=action.step_id if action else None,
            tool=action.tool if action else None,
            client=action.client if action else owner,
            kind=kind,
            actor=actor or "system",
            detail=detail[:500] if detail else None,
            trace_id=current_trace_id(),
        )
    )


def view(event: Event) -> dict:
    return {
        "at": event.at.isoformat(),
        "kind": event.kind,
        "actor": event.actor,
        "step_id": event.step_id,
        "tool": event.tool,
        "detail": event.detail,
        "trace_id": event.trace_id,
    }
