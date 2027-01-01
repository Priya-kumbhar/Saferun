"""Fake tools. They move no money and send no email; they only remember what they did."""

from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

FaultMode = Literal["before_effect", "after_effect"]
_KEEP = 1000  # stops a public demo from growing memory for ever


class ToolError(Exception):
    """Raise only when the tool is certain that nothing happened."""


class PaymentArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: str = Field(min_length=1, max_length=100)
    # Money is a whole number of the smallest unit (fils, cents). Never a float.
    amount_minor: int = Field(strict=True, gt=0, le=100_000_000)
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class EmailArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to: str = Field(max_length=200, pattern=r"^[^@\s]+@[^@\s]+$")
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(max_length=2000)


@dataclass(frozen=True)
class Tool:
    name: str
    args_model: type[BaseModel]
    run: Callable[[BaseModel], dict]


class FakeWorld:
    """Stands in for the payment company and the email server."""

    def __init__(self, keep: int | None = _KEEP) -> None:
        self._keep = keep  # None keeps everything (used for measurements)
        self.charges: list[dict] = []
        self.emails: list[dict] = []
        self._faults: dict[str, FaultMode] = {}
        self._lock = Lock()

    def fail_next(self, tool: str, mode: FaultMode) -> None:
        self._faults[tool] = mode

    def _perform(self, tool: str, log: list[dict], entry: dict) -> dict:
        with self._lock:
            fault = self._faults.pop(tool, None)
            if fault == "before_effect":
                raise ToolError(f"{tool} service refused the request")
            log.append(entry)
            if self._keep:
                del log[: -self._keep]
        if fault == "after_effect":
            # The dangerous case: it happened, but the caller never hears back.
            raise TimeoutError(f"{tool} response was lost")
        return entry

    def charge(self, args: PaymentArgs) -> dict:
        entry = {"charge_id": f"ch_{uuid4().hex[:12]}", **args.model_dump()}
        return self._perform("payment", self.charges, entry)

    def send_email(self, args: EmailArgs) -> dict:
        entry = {"message_id": f"msg_{uuid4().hex[:12]}", "to": args.to, "subject": args.subject}
        return self._perform("email", self.emails, entry)


def build_registry(world: FakeWorld) -> dict[str, Tool]:
    return {
        "payment": Tool("payment", PaymentArgs, world.charge),
        "email": Tool("email", EmailArgs, world.send_email),
    }
