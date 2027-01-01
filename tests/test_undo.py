"""Phase 4: a half-finished run is reversed, newest step first."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from saferun.api import create_app
from saferun.db import create_session_factory
from saferun.service import ActionService, NotAwaitingApproval, RunNotFound
from saferun.tools import build_registry

PAY = {"customer_id": "c1", "amount_minor": 5_000, "currency": "AED"}
ROOM = {"item_id": "room-7", "quantity": 1}
MAIL = {"to": "a@example.com", "subject": "Hi", "body": "Hello"}


def reserve(service, step="reserve", client=None):
    return service.execute("run-1", step, "reservation", ROOM, client=client)


def charge(service, step="charge", client=None, args=PAY):
    return service.execute("run-1", step, "payment", args, client=client)


def mail(service):
    return service.execute("run-1", "mail", "email", MAIL)


def service_with(database_url, world, tool, **changes):
    registry = build_registry(world)
    registry[tool] = replace(registry[tool], **changes)
    return ActionService(create_session_factory(database_url), registry)


def steps(items):
    return [item["step_id"] for item in items]


def test_half_finished_run_is_undone_newest_first(service, world):
    reserve(service)
    charge(service)
    world.fail_next("email", "before_effect")
    assert mail(service).status == "failed"

    report = service.undo_run("run-1")

    assert report["status"] == "undone"
    assert steps(report["undone"]) == ["charge", "reserve"]
    assert (world.count("refund"), world.count("release")) == (1, 1)


def test_order_follows_when_steps_ran_not_their_names(service, world):
    charge(service, step="a")
    reserve(service, step="b")
    charge(service, step="c")

    assert steps(service.undo_run("run-1")["undone"]) == ["c", "b", "a"]


def test_what_cannot_be_undone_is_reported_and_the_rest_is_undone(service, world):
    charge(service)
    mail(service)

    report = service.undo_run("run-1")

    assert report["status"] == "incomplete"
    assert steps(report["cannot_undo"]) == ["mail"]
    assert world.count("refund") == 1


def test_undoing_twice_refunds_once(service, world):
    charge(service)
    service.undo_run("run-1")

    again = service.undo_run("run-1")

    assert again["status"] == "undone"
    assert world.count("refund") == 1


def test_twenty_simultaneous_undos_call_the_provider_once(database_url, world):
    calls = []
    real = build_registry(world)["payment"]

    def counted(result, key):
        calls.append(key)
        return real.undo(result, key)

    service = service_with(database_url, world, "payment", undo=counted)
    charge(service)

    with ThreadPoolExecutor(20) as pool:
        list(pool.map(lambda _: service.undo_run("run-1"), range(20)))

    assert len(calls) == 1


def test_a_failed_refund_stops_the_walk_and_can_be_repeated(service, world):
    reserve(service)
    charge(service)
    world.fail_next("refund", "before_effect")

    first = service.undo_run("run-1")

    assert first["status"] == "incomplete"
    assert first["blocked_by"]["step_id"] == "charge"
    assert world.count("release") == 0, "the older step must wait"
    assert service.undo_run("run-1")["status"] == "undone"


def test_a_lost_refund_reply_is_settled_by_recovery(service, world):
    charge(service)
    world.fail_next("refund", "after_effect")
    assert service.undo_run("run-1")["status"] == "incomplete"

    assert service.recover(older_than=0)["undos"] == 1

    assert service.undo_run("run-1")["status"] == "undone"
    assert world.count("refund") == 1


def test_a_crash_during_undo_is_recovered(database_url, world):
    def dies(result, key):
        raise KeyboardInterrupt

    service = service_with(database_url, world, "payment", undo=dies)
    charge(service)
    with pytest.raises(KeyboardInterrupt):
        service.undo_run("run-1")
    healthy = ActionService(create_session_factory(database_url), build_registry(world))
    assert healthy.undo_run("run-1")["status"] == "incomplete"

    healthy.recover(older_than=0)

    assert healthy.undo_run("run-1")["status"] == "undone"
    assert world.count("refund") == 1


def test_an_unknown_payment_blocks_undo_until_it_is_settled(service, world):
    reserve(service)
    world.fail_next("payment", "after_effect")
    charge(service)

    first = service.undo_run("run-1")

    assert first["blocked_by"]["step_id"] == "charge"
    assert world.count("release") == 0
    service.recover(older_than=0)
    assert service.undo_run("run-1")["status"] == "undone"


def test_undoing_while_a_step_is_still_running(database_url, world):
    real = build_registry(world)["payment"]
    during = []

    def slow(args, key):
        during.append(service.undo_run("run-1"))
        return real.run(args, key)

    service = service_with(database_url, world, "payment", run=slow)
    charge(service)

    assert during[0]["status"] == "incomplete"
    assert service.undo_run("run-1")["status"] == "undone"
    assert world.count("refund") == 1


def test_nothing_new_runs_in_an_undone_run(service, world):
    charge(service)
    service.undo_run("run-1")

    late = charge(service, step="late")

    assert (late.status, late.decision_note) == ("rejected", "the run was undone")
    assert len(world.charges) == 1


def test_a_failed_step_is_not_retried_after_undo(service, world):
    charge(service)
    world.fail_next("reservation", "before_effect")
    reserve(service)
    service.undo_run("run-1")

    assert reserve(service).status == "rejected"
    assert world.count("reservation") == 0


def test_undo_cancels_actions_still_waiting_for_approval(service, world):
    held = charge(service, args={**PAY, "amount_minor": 90_000})

    service.undo_run("run-1")

    with pytest.raises(NotAwaitingApproval):
        service.approve(held.action_id, "asha")
    assert world.charges == []


def test_an_agent_undoes_only_its_own_actions(service, world):
    charge(service, step="mine", client="agent-a")
    charge(service, step="theirs", client="agent-b")

    report = service.undo_run("run-1", client="agent-a")

    assert steps(report["undone"]) == ["mine"]
    assert world.count("refund") == 1
    assert charge(service, step="more", client="agent-b").status == "succeeded"


def test_a_run_with_nothing_of_yours_is_not_found(service):
    charge(service, client="agent-a")

    with pytest.raises(RunNotFound):
        service.undo_run("run-1", client="agent-b")
    with pytest.raises(RunNotFound):
        service.undo_run("no-such-run")


def test_undo_through_the_api(database_url):
    keys = (
        "a:agent:agent-key-0123456789abcdef,b:agent:other-key-0123456789abcdef,"
        "boss:approver:boss-key-0123456789abcdefg"
    )
    client = TestClient(create_app(database_url, demo=False, api_keys=keys))
    a, b, boss = (
        {"X-API-Key": k}
        for k in (
            "agent-key-0123456789abcdef",
            "other-key-0123456789abcdef",
            "boss-key-0123456789abcdefg",
        )
    )
    body = {"run_id": "r1", "step_id": "s1", "tool": "payment", "args": PAY}
    client.post("/actions", json=body, headers=a)

    assert client.post("/runs/r1/undo").status_code == 401
    assert client.post("/runs/r1/undo", headers=b).status_code == 404
    assert client.post("/runs/r1/undo", headers=boss).json()["status"] == "undone"
    assert client.get("/actions", headers=a).json()[0]["undo_status"] == "done"
