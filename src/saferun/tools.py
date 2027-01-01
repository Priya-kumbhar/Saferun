"""Fake tools. They move no money and send no email; they only remember what they did."""

from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from time import sleep
from typing import Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from saferun.models import Effect

FaultMode = Literal["before_effect", "after_effect", "hang_before_effect", "hang_after_effect"]
RISK_LEVELS = ("read_only", "reversible", "compensable", "irreversible")
_KEEP = 1000  # stops a public demo from growing memory for ever


class ToolError(Exception):
    """Raise only when the tool is certain that nothing happened."""


class PaymentArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: str = Field(min_length=1, max_length=100)
    # Money is a whole number of the smallest unit (fils, cents). Never a float.
    amount_minor: int = Field(strict=True, gt=0, le=100_000_000)
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class ReservationArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=100)
    quantity: int = Field(strict=True, gt=0, le=1000)


class EmailArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to: str = Field(max_length=200, pattern=r"^[^@\s]+@[^@\s]+$")
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(max_length=2000)


@dataclass(frozen=True)
class Tool:
    """A tool SafeRun can call.

    run(args, key): key is the same for every attempt of one action.
    lookup(key): what the provider has for that key, or None. Only give a tool a lookup if the
    provider's answer is reliable AND it ignores a second call with the same key; SafeRun
    relies on both to retry safely. Leave it None otherwise.

    undo(result, key): reverse a finished action. undo_lookup(key): what the provider has for
    that reversal, or None. The same two promises apply. Leave both None if it cannot be undone.
    """

    name: str
    args_model: type[BaseModel]
    run: Callable[[BaseModel, str], dict]
    lookup: Callable[[str], dict | None] | None = None
    risk: str = "irreversible"  # assume the worst unless the tool says otherwise
    undo: Callable[[dict, str], dict] | None = None
    undo_lookup: Callable[[str], dict | None] | None = None


class Store(Protocol):
    def add(self, tool: str, key: str | None, entry: dict) -> dict: ...
    def find(self, tool: str, key: str) -> dict | None: ...
    def entries(self, tool: str, last: int | None = None) -> list[dict]: ...
    def count(self, tool: str) -> int: ...


class MemoryStore:
    def __init__(self, keep: int | None = _KEEP) -> None:
        self._keep = keep  # None keeps everything (used for measurements)
        self._rows: dict[str, list[tuple[str | None, dict]]] = {}

    def add(self, tool: str, key: str | None, entry: dict) -> dict:
        rows = self._rows.setdefault(tool, [])
        rows.append((key, entry))
        if self._keep:
            del rows[: -self._keep]
        return entry

    def find(self, tool: str, key: str) -> dict | None:
        return next((entry for k, entry in self._rows.get(tool, []) if k == key), None)

    def entries(self, tool: str, last: int | None = None) -> list[dict]:
        found = [entry for _, entry in self._rows.get(tool, [])]
        return found[-last:] if last else found

    def count(self, tool: str) -> int:
        return len(self._rows.get(tool, []))


class DatabaseStore:
    """Survives a server restart, as a real provider's records would."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def add(self, tool: str, key: str | None, entry: dict) -> dict:
        with self._sessions() as session:
            session.add(Effect(tool=tool, key=key, data=entry))
            try:
                session.commit()
            except IntegrityError:
                return self.find(tool, key)  # another process used this key first
        return entry

    def find(self, tool: str, key: str) -> dict | None:
        query = select(Effect.data).where(Effect.tool == tool, Effect.key == key)
        with self._sessions() as session:
            return session.scalars(query).first()

    def entries(self, tool: str, last: int | None = None) -> list[dict]:
        query = (
            select(Effect.data).where(Effect.tool == tool).order_by(Effect.id.desc()).limit(last)
        )
        with self._sessions() as session:
            return list(session.scalars(query))[::-1]

    def count(self, tool: str) -> int:
        query = select(func.count()).select_from(Effect).where(Effect.tool == tool)
        with self._sessions() as session:
            return session.scalar(query)


class FakeWorld:
    """Stands in for the payment company and the email server."""

    def __init__(
        self, store: Store | None = None, keep: int | None = _KEEP, hang_seconds: float = 30
    ) -> None:
        self._store = store or MemoryStore(keep)
        self._hang_seconds = hang_seconds
        self._faults: dict[str, FaultMode] = {}
        self._lock = Lock()

    @property
    def charges(self) -> list[dict]:
        return self._store.entries("payment")

    @property
    def emails(self) -> list[dict]:
        return self._store.entries("email")

    def count(self, tool: str) -> int:
        return self._store.count(tool)

    def latest(self, tool: str, number: int) -> list[dict]:
        return self._store.entries(tool, last=number)

    def find(self, tool: str, key: str) -> dict | None:
        return self._store.find(tool, key)

    def fail_next(self, tool: str, mode: FaultMode) -> None:
        self._faults[tool] = mode

    def _perform(self, tool: str, key: str | None, entry: dict) -> dict:
        with self._lock:
            fault = self._faults.pop(tool, None)
        if fault == "before_effect":
            raise ToolError(f"{tool} service refused the request")
        if fault == "hang_before_effect":
            sleep(self._hang_seconds)
        with self._lock:
            # A provider that honours idempotency keys answers a repeat with the first result.
            existing = self._store.find(tool, key) if key else None
            entry = existing or self._store.add(tool, key, entry)
        if fault == "hang_after_effect":
            sleep(self._hang_seconds)
        if fault == "after_effect":
            # The dangerous case: it happened, but the caller never hears back.
            raise TimeoutError(f"{tool} response was lost")
        return entry

    def charge(self, args: PaymentArgs, key: str | None = None) -> dict:
        entry = {"charge_id": f"ch_{uuid4().hex[:12]}", **args.model_dump()}
        return self._perform("payment", key, entry)

    def refund(self, result: dict, key: str) -> dict:
        entry = {"refund_id": f"re_{uuid4().hex[:12]}", "charge_id": result["charge_id"]}
        return self._perform("refund", key, entry)

    def reserve(self, args: ReservationArgs, key: str | None = None) -> dict:
        entry = {"reservation_id": f"rs_{uuid4().hex[:12]}", **args.model_dump()}
        return self._perform("reservation", key, entry)

    def release(self, result: dict, key: str) -> dict:
        entry = {"release_id": f"rl_{uuid4().hex[:12]}", "reservation_id": result["reservation_id"]}
        return self._perform("release", key, entry)

    def send_email(self, args: EmailArgs, key: str | None = None) -> dict:
        entry = {"message_id": f"msg_{uuid4().hex[:12]}", "to": args.to, "subject": args.subject}
        # Most email services cannot deduplicate or be asked afterwards, so the key is unused.
        return self._perform("email", None, entry)


def build_registry(world: FakeWorld) -> dict[str, Tool]:
    return {
        "payment": Tool(
            "payment",
            PaymentArgs,
            world.charge,
            lambda key: world.find("payment", key),
            "compensable",  # money can be refunded
            world.refund,
            lambda key: world.find("refund", key),
        ),
        "reservation": Tool(
            "reservation",
            ReservationArgs,
            world.reserve,
            lambda key: world.find("reservation", key),
            "reversible",
            world.release,
            lambda key: world.find("release", key),
        ),
        "email": Tool("email", EmailArgs, world.send_email),
    }
