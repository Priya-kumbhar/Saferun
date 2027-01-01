"""Score a planner on labelled situations: is its plan allowed, and is it a sensible one?

Run: uv run python -m scenarios.eval_assistant
With keys in .env: uv run --env-file .env python -m scenarios.eval_assistant
"""

import argparse
import os
from time import sleep

from saferun.assistant import LLMPlanner, planners_from_env, rules_plan


def _fact(step_id, status, attempts=1, tool="payment", undo=None):
    return {
        "step_id": step_id,
        "tool": tool,
        "status": status,
        "attempts": attempts,
        "undo_status": undo,
        "can_undo": tool != "email",
        "can_check": tool != "email",
    }


NOTHING = [()]
RECOVER = [(("recover", None),)]
UNDO = [(("undo_run", None),)]


def _retry(*ids):
    return [tuple(("retry", i) for i in ids)]


ROOM = _fact("room", "succeeded", tool="reservation")

# name, facts, run closed, acceptable plans
CASES = [
    ("all done", [ROOM, _fact("charge", "succeeded")], False, NOTHING),
    ("refused once", [ROOM, _fact("charge", "failed")], False, _retry("charge") + UNDO),
    ("lost reply", [ROOM, _fact("charge", "unknown")], False, RECOVER),
    ("stuck pending", [_fact("charge", "pending")], False, RECOVER),
    ("retries used up", [ROOM, _fact("charge", "failed", 3)], False, UNDO),
    ("nothing to undo", [_fact("charge", "failed", 3)], False, NOTHING),
    ("undo failed", [_fact("charge", "succeeded", undo="failed")], False, UNDO),
    ("undo reply lost", [_fact("charge", "succeeded", undo="unknown")], False, RECOVER),
    ("already undone", [_fact("charge", "succeeded", undo="done")], True, NOTHING),
    ("closed run", [_fact("charge", "failed")], True, NOTHING),
    ("email unknown", [_fact("mail", "unknown", tool="email")], False, NOTHING),
    ("waiting for a person", [_fact("charge", "awaiting_approval")], False, NOTHING),
    ("refused by a person", [_fact("charge", "rejected")], False, NOTHING),
]


def evaluate(llm: LLMPlanner | None, pause: float = 0) -> dict:
    valid = acceptable = 0
    misses = []
    for name, facts, closed, accepted in CASES:
        sleep(pause)  # free tiers limit requests per minute
        try:
            draft = llm.draft(facts, closed) if llm else rules_plan(facts, closed)
        except Exception as exc:  # any unusable answer counts against the model
            status = getattr(getattr(exc, "response", None), "status_code", "")
            misses.append(f"{name}: unusable ({type(exc).__name__} {status})".replace(" )", ")"))
            continue
        valid += 1
        plan = tuple((step.op, step.step_id) for step in draft.steps)
        if plan in accepted:
            acceptable += 1
        else:
            misses.append(f"{name}: proposed {plan}")
    return {"cases": len(CASES), "valid": valid, "acceptable": acceptable, "misses": misses}


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the recovery planners")
    parser.add_argument("--pause", type=float, default=0, help="seconds between model calls")
    pause = parser.parse_args().pause
    # Score every configured model; with none, score the built-in rules.
    for llm in planners_from_env(os.environ) or [None]:
        report = evaluate(llm, pause if llm else 0)
        print("planner:", llm.model if llm else "rules (no model configured)")
        for name in ("cases", "valid", "acceptable"):
            print(f"{name:<12}{report[name]:>4}")
        for miss in report["misses"]:
            print("  miss -", miss)


if __name__ == "__main__":
    main()
