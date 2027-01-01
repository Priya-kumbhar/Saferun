"""Measure what SafeRun changes, using identical injected faults on both sides.

Run:  uv run python -m scenarios.run_scenarios --requests 1000 --lost-rate 0.2
"""

import argparse
import logging
import random
import statistics
import tempfile
from pathlib import Path
from time import perf_counter

from saferun.db import create_session_factory
from saferun.policy import Policy
from saferun.service import ActionService
from saferun.tools import FakeWorld, PaymentArgs, build_registry

ATTEMPTS = 3  # the agent tries at most this many times


def _schedule(requests: int, lost_rate: float, refusal_rate: float, seed: int) -> list:
    """Decide, in advance, which first attempts go wrong."""
    rng = random.Random(seed)
    faults = []
    for _ in range(requests):
        roll = rng.random()
        if roll < lost_rate:
            faults.append("after_effect")
        elif roll < lost_rate + refusal_rate:
            faults.append("before_effect")
        else:
            faults.append(None)
    return faults


def _args(number: int) -> dict:
    return {"customer_id": f"customer-{number}", "amount_minor": 5000, "currency": "AED"}


def _naive(world: FakeWorld, number: int) -> str:
    """A typical agent loop: call the tool again after any error."""
    for _ in range(ATTEMPTS):
        try:
            world.charge(PaymentArgs(**_args(number)))
            return "succeeded"
        except Exception:
            continue
    return "failed"


def _with_saferun(service: ActionService, number: int) -> str:
    status = "failed"
    for _ in range(ATTEMPTS):
        status = service.execute("bench", f"step-{number}", "payment", _args(number)).status
        if status == "succeeded":
            break
    return status


def _percentile(values: list[float], percent: int) -> float:
    return round(statistics.quantiles(values, n=100)[percent - 1], 3) if len(values) > 1 else 0.0


def _measure(world: FakeWorld, faults: list, call) -> dict:
    statuses, healthy_ms = [], []
    for number, fault in enumerate(faults):
        if fault:
            world.fail_next("payment", fault)
        start = perf_counter()
        statuses.append(call(number))
        if not fault:
            healthy_ms.append((perf_counter() - start) * 1000)
    charged = [charge["customer_id"] for charge in world.charges]
    return {
        "charged_customers": len(set(charged)),
        "duplicate_charges": len(charged) - len(set(charged)),
        "unknown": statuses.count("unknown"),
        "failed": statuses.count("failed"),
        "p50_ms": _percentile(healthy_ms, 50),
        "p95_ms": _percentile(healthy_ms, 95),
    }


def run_fault_scenario(
    database_url: str, requests: int, lost_rate: float, refusal_rate: float, seed: int
) -> dict:
    if not 1 <= requests <= 1000:
        raise ValueError("requests must be between 1 and 1000")
    faults = _schedule(requests, lost_rate, refusal_rate, seed)

    naive_world = FakeWorld(keep=None)
    naive = _measure(naive_world, faults, lambda n: _naive(naive_world, n))

    safe_world = FakeWorld(keep=None)
    sessions = create_session_factory(database_url)
    service = ActionService(sessions, build_registry(safe_world))
    saferun = _measure(safe_world, faults, lambda n: _with_saferun(service, n))
    while service.recover(older_than=0)["examined"]:
        pass
    still_unknown = [a for a in service.list_actions(limit=requests) if a.status == "unknown"]
    saferun["unknown_after_recovery"] = len(still_unknown)
    naive["unknown_after_recovery"] = 0  # the naive loop never records anything to check
    sessions.kw["bind"].dispose()  # release the SQLite file so Windows can delete it

    return {
        "requests": requests,
        "lost_responses": faults.count("after_effect"),
        "refusals": faults.count("before_effect"),
        "naive": naive,
        "saferun": saferun,
    }


def run_approval_scenario(database_url: str, requests: int, seed: int) -> dict:
    """Random amounts around the limit: how many wait, and does any slip through?"""
    rng = random.Random(seed)
    world = FakeWorld(keep=None)
    sessions = create_session_factory(database_url)
    service = ActionService(sessions, build_registry(world))
    limit = Policy().payment_limit_minor

    held = []
    for number in range(requests):
        args = {**_args(number), "amount_minor": rng.randint(1_000, 2 * limit)}
        outcome = service.execute("approvals", f"step-{number}", "payment", args)
        if outcome.status == "awaiting_approval":
            held.append(outcome.action_id)
    slipped = sum(charge["amount_minor"] > limit for charge in world.charges)

    for action_id in held:
        service.approve(action_id, "reviewer")
    report = {
        "requests": requests,
        "held": len(held),
        "ran_without_approval_above_limit": slipped,
        "charges_after_approving_all": world.count("payment"),
    }
    sessions.kw["bind"].dispose()
    return report


def run_undo_scenario(database_url: str, requests: int, seed: int) -> dict:
    """Runs of reserve, charge, email where a step may be refused or lose its reply.

    "left" counts charges and reservations that a failed run leaves behind.
    """
    rng = random.Random(seed)
    world = FakeWorld(keep=None)
    sessions = create_session_factory(database_url)
    service = ActionService(sessions, build_registry(world))

    failed_runs, left_without_undo = 0, 0
    for number in range(requests):
        run = f"order-{number}"
        plan = [
            ("reservation", {"item_id": "item-1", "quantity": 1}),
            ("payment", _args(number)),
            ("email", {"to": "a@example.com", "subject": "Done", "body": "Thanks"}),
        ]
        broken = rng.randrange(len(plan)) if rng.random() < 0.3 else None
        for index, (tool, args) in enumerate(plan):
            if index == broken:
                world.fail_next(tool, rng.choice(["before_effect", "after_effect"]))
            if service.execute(run, tool, tool, args).status != "succeeded":
                failed_runs += 1
                behind = world.count("payment") + world.count("reservation")
                behind -= (
                    world.count("refund") + world.count("release") + 2 * (number - failed_runs + 1)
                )
                left_without_undo += behind  # this run's effects, as they stand with no undo
                service.recover(older_than=0)  # settle a lost reply before undoing
                service.undo_run(run)
                break

    kept = requests - failed_runs
    effects = world.count("payment") + world.count("reservation")
    reversed_ = world.count("refund") + world.count("release")
    report = {
        "runs": requests,
        "failed_runs": failed_runs,
        "completed_runs_kept": kept,
        "left_without_undo": left_without_undo,
        "left_with_saferun": effects - reversed_ - 2 * kept,
    }
    sessions.kw["bind"].dispose()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=1000)
    parser.add_argument("--lost-rate", type=float, default=0.2)
    parser.add_argument("--refusal-rate", type=float, default=0.05)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--undo", action="store_true", help="measure undo of failed runs")
    parser.add_argument("--approvals", action="store_true", help="measure the approval rule")
    options = parser.parse_args()
    logging.disable(logging.WARNING)

    with tempfile.TemporaryDirectory() as folder:
        url = f"sqlite:///{(Path(folder) / 'bench.db').as_posix()}"
        if options.undo:
            for name, value in run_undo_scenario(url, options.requests, options.seed).items():
                print(f"{name:<36}{value:>8}")
            return
        if options.approvals:
            for name, value in run_approval_scenario(url, options.requests, options.seed).items():
                print(f"{name:<36}{value:>8}")
            return
        report = run_fault_scenario(
            url, options.requests, options.lost_rate, options.refusal_rate, options.seed
        )

    print(
        f"{report['requests']} payments, {report['lost_responses']} lost responses, "
        f"{report['refusals']} refusals (seed {options.seed})\n"
    )
    print(f"{'measure':<20}{'naive retry':>14}{'SafeRun':>12}")
    for key in report["naive"]:
        print(f"{key:<20}{report['naive'][key]:>14}{report['saferun'][key]:>12}")


if __name__ == "__main__":
    main()
