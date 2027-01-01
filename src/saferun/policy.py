"""Which actions must wait for a person. Plain rules, so that anyone can read and test them."""

from dataclasses import dataclass

from saferun.tools import RISK_LEVELS, Tool


@dataclass(frozen=True)
class Policy:
    # In the smallest money unit. The same number applies to every currency.
    payment_limit_minor: int = 50_000
    approve_risks: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        unknown = self.approve_risks - set(RISK_LEVELS)
        if unknown:
            raise ValueError(f"unknown risk level: {', '.join(sorted(unknown))}")

    def approval_reason(self, tool: Tool, args: dict) -> str | None:
        """Why a person must approve this action, or None if it may run straight away."""
        if tool.risk in self.approve_risks:
            return f"{tool.name} is {tool.risk}"
        amount = args.get("amount_minor")
        if amount is not None and amount > self.payment_limit_minor:
            return f"amount {amount} is above the limit {self.payment_limit_minor}"
        return None
