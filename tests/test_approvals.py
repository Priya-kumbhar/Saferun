"""Phase 3: a risky action waits for a person, and an approval works exactly one time."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from saferun.db import create_session_factory
from saferun.policy import Policy
from saferun.service import ActionService, IdempotencyConflict, NotAwaitingApproval
from saferun.tools import Tool, build_registry

SMALL = {"customer_id": "c1", "amount_minor": 50_000, "currency": "AED"}
BIG = {**SMALL, "amount_minor": 50_001}
MAIL = {"to": "a@example.com", "subject": "Hi", "body": "Hello"}


def send(service, args=BIG, client=None, step="step-1"):
    return service.execute("run-1", step, "payment", args, client=client)


def test_amount_at_the_limit_runs_and_above_it_waits(service, world):
    assert send(service, SMALL, step="a").status == "succeeded"

    held = send(service, BIG, step="b")

    assert held.status == "awaiting_approval"
    assert "limit" in held.approval_reason
    assert len(world.charges) == 1


def test_resending_a_held_action_does_not_run_it(service, world):
    send(service)
    again = send(service)

    assert (again.status, again.replayed) == ("awaiting_approval", True)
    assert world.charges == []


def test_approval_runs_the_action_once_and_records_who(service, world):
    held = send(service)

    done = service.approve(held.action_id, "asha")

    assert (done.status, done.decided_by) == ("succeeded", "asha")
    assert send(service).result == done.result
    assert len(world.charges) == 1


def test_rejection_is_final(service, world):
    held = send(service)

    refused = service.reject(held.action_id, "asha", "wrong customer")

    assert (refused.status, refused.decision_note) == ("rejected", "wrong customer")
    assert send(service).status == "rejected"
    with pytest.raises(NotAwaitingApproval):
        service.approve(held.action_id, "asha")
    assert world.charges == []


def test_approving_twice_is_refused(service, world):
    held = send(service)
    service.approve(held.action_id, "asha")

    with pytest.raises(NotAwaitingApproval):
        service.approve(held.action_id, "ben")
    assert len(world.charges) == 1


def test_twenty_simultaneous_approvals_call_the_tool_once(database_url, world):
    calls = []
    registry = build_registry(world)
    real = registry["payment"]

    def counted(args, key):
        calls.append(key)
        return real.run(args, key)

    registry["payment"] = Tool("payment", real.args_model, counted, real.lookup, real.risk)
    service = ActionService(create_session_factory(database_url), registry)
    held = send(service)

    def approve(_):
        try:
            service.approve(held.action_id, "asha")
            return "approved"
        except NotAwaitingApproval:
            return "refused"

    with ThreadPoolExecutor(20) as pool:
        answers = list(pool.map(approve, range(20)))

    assert answers.count("approved") == 1
    assert len(calls) == 1


def test_recovery_does_not_touch_actions_waiting_for_a_person(service, world):
    send(service)

    assert service.recover(older_than=0)["examined"] == 0
    assert send(service).status == "awaiting_approval"


def test_approved_action_with_a_lost_response_is_recovered(service, world):
    held = send(service)
    world.fail_next("payment", "after_effect")
    assert service.approve(held.action_id, "asha").status == "unknown"

    service.recover(older_than=0)

    assert send(service).status == "succeeded"
    assert len(world.charges) == 1


def test_retry_after_an_approved_refusal_keeps_the_same_approval(service, world):
    held = send(service)
    world.fail_next("payment", "before_effect")
    service.approve(held.action_id, "asha")

    retried = send(service)

    assert (retried.status, retried.attempts, retried.decided_by) == ("succeeded", 2, "asha")


def test_a_changed_amount_cannot_ride_on_an_approval(service):
    held = send(service)
    service.approve(held.action_id, "asha")

    with pytest.raises(IdempotencyConflict):
        send(service, {**BIG, "amount_minor": 900_000})


def test_whole_risk_levels_can_require_approval(database_url, world):
    policy = Policy(approve_risks=frozenset({"irreversible"}))
    service = ActionService(create_session_factory(database_url), build_registry(world), policy)

    held = service.execute("run-1", "step-1", "email", MAIL)

    assert held.status == "awaiting_approval"
    assert "irreversible" in held.approval_reason
    assert world.emails == []


def test_unknown_risk_level_is_a_configuration_error():
    with pytest.raises(ValueError):
        Policy(approve_risks=frozenset({"scary"}))


def test_one_agent_cannot_read_another_agents_result_by_reusing_ids(service):
    send(service, SMALL, client="agent-a")

    with pytest.raises(IdempotencyConflict):
        send(service, SMALL, client="agent-b")


def test_actions_can_be_filtered_by_status_and_owner(service):
    send(service, SMALL, client="agent-a", step="a")
    send(service, BIG, client="agent-a", step="b")
    send(service, BIG, client="agent-b", step="c")

    assert len(service.list_actions(status="awaiting_approval")) == 2
    assert len(service.list_actions(client="agent-a")) == 2
    assert len(service.list_actions(status="awaiting_approval", client="agent-a")) == 1
