"""Phase 2: finish what a timeout or a crash left open, without ever doing it twice."""

import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from saferun.api import create_app
from saferun.db import create_session_factory
from saferun.security import DEMO_KEYS
from saferun.service import MAX_ATTEMPTS, ActionService
from saferun.tools import DatabaseStore, FakeWorld, Tool, build_registry

PAY = {"customer_id": "c1", "amount_minor": 5000, "currency": "AED"}
MAIL = {"to": "a@example.com", "subject": "Hi", "body": "Hello"}


def pay(service):
    return service.execute("run-1", "step-1", "payment", PAY)


# --- reconcile unknown outcomes ---------------------------------------------------------------


def test_unknown_that_really_happened_becomes_succeeded(service, world):
    world.fail_next("payment", "after_effect")
    assert pay(service).status == "unknown"

    report = service.recover(older_than=0)

    outcome = pay(service)
    assert outcome.status == "succeeded"
    assert outcome.result["charge_id"] == world.charges[0]["charge_id"]
    assert report == {"examined": 1, "succeeded": 1, "failed": 0, "unknown": 0, "undos": 0}
    assert len(world.charges) == 1


def test_unknown_that_never_happened_becomes_failed_and_can_be_retried(service, world):
    def time_out_without_doing_anything(args, key):
        raise TimeoutError("no answer")

    registry = build_registry(world)
    real = registry["payment"]
    registry["payment"] = Tool(
        "payment", real.args_model, time_out_without_doing_anything, real.lookup
    )
    service._registry = registry
    assert pay(service).status == "unknown"

    assert service.recover(older_than=0)["failed"] == 1
    registry["payment"] = real
    outcome = pay(service)

    assert (outcome.status, outcome.attempts, outcome.replayed) == ("succeeded", 2, False)
    assert len(world.charges) == 1


def test_a_tool_that_cannot_be_asked_stays_unknown(service, world):
    world.fail_next("email", "after_effect")
    service.execute("run-1", "step-1", "email", MAIL)

    service.recover(older_than=0)

    assert service.execute("run-1", "step-1", "email", MAIL).status == "unknown"
    assert len(world.emails) == 1


def test_lookup_that_fails_leaves_the_action_unknown(service, world):
    registry = build_registry(world)
    real = registry["payment"]

    def broken(key):
        raise ConnectionError("provider is down")

    registry["payment"] = Tool("payment", real.args_model, real.run, broken)
    service._registry = registry
    world.fail_next("payment", "after_effect")
    pay(service)

    report = service.recover(older_than=0)

    assert report["unknown"] == 1
    assert pay(service).status == "unknown"


def test_recent_actions_are_left_alone(service, world):
    world.fail_next("payment", "after_effect")
    pay(service)

    assert service.recover(older_than=60)["examined"] == 0


# --- safe retry -------------------------------------------------------------------------------


def test_a_refused_action_is_retried_on_the_next_request(service, world):
    world.fail_next("payment", "before_effect")
    assert pay(service).status == "failed"

    outcome = pay(service)

    assert (outcome.status, outcome.attempts) == ("succeeded", 2)
    assert len(world.charges) == 1


def test_retries_stop_after_the_maximum(service, world):
    for _ in range(MAX_ATTEMPTS):
        world.fail_next("payment", "before_effect")
        pay(service)

    outcome = pay(service)

    assert (outcome.status, outcome.attempts, outcome.replayed) == ("failed", MAX_ATTEMPTS, True)
    assert world.charges == []


def test_many_simultaneous_retries_run_the_tool_once(service, world):
    world.fail_next("payment", "before_effect")
    pay(service)

    with ThreadPoolExecutor(20) as pool:
        list(pool.map(lambda _: pay(service), range(20)))

    assert len(world.charges) == 1


def test_two_retries_that_both_saw_failed_run_the_tool_once(database_url, world):
    # The provider's own duplicate protection would hide a bug here, so count tool calls.
    both_have_read = Barrier(2, timeout=5)
    calls = []

    class Colliding(ActionService):
        def _claim_retry(self, session, existing):
            both_have_read.wait()
            return super()._claim_retry(session, existing)

    registry = build_registry(world)
    real = registry["payment"]

    def counted(args, key):
        calls.append(key)
        return real.run(args, key)

    registry["payment"] = Tool("payment", real.args_model, counted, real.lookup)
    service = Colliding(create_session_factory(database_url), registry)
    world.fail_next("payment", "before_effect")
    pay(service)
    calls.clear()

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: pay(service), range(2)))

    assert len(calls) == 1


def test_provider_ignores_a_second_call_with_the_same_key(world):
    payment = build_registry(world)["payment"]
    args = payment.args_model(**PAY)

    first = payment.run(args, "key-1")
    second = payment.run(args, "key-1")

    assert first == second
    assert len(world.charges) == 1


def test_slow_first_call_arriving_after_a_retry_does_not_charge_twice(database_url, world):
    """The hardest race: recovery says 'it never happened' while the first call is still going."""
    started, release = Event(), Event()
    registry = build_registry(world)
    real = registry["payment"]

    def slow_then_charge(args, key):
        started.set()
        release.wait(5)
        return real.run(args, key)

    sessions = create_session_factory(database_url)
    slow = ActionService(
        sessions, {"payment": Tool("payment", real.args_model, slow_then_charge, real.lookup)}
    )
    normal = ActionService(sessions, registry)

    with ThreadPoolExecutor() as pool:
        first = pool.submit(pay, slow)
        assert started.wait(5)
        normal.recover(older_than=0)  # provider has no record yet
        retry = pay(normal)
        release.set()
        late = first.result()

    assert retry.status == "succeeded"
    assert late.result["charge_id"] == retry.result["charge_id"]
    assert len(world.charges) == 1


def test_a_late_refusal_cannot_overwrite_a_confirmed_success(database_url, world):
    started, release = Event(), Event()
    registry = build_registry(world)
    real = registry["payment"]

    def slow_then_time_out(args, key):
        real.run(args, key)
        started.set()
        release.wait(5)
        raise TimeoutError("answer came too late")

    sessions = create_session_factory(database_url)
    slow = ActionService(
        sessions, {"payment": Tool("payment", real.args_model, slow_then_time_out, real.lookup)}
    )
    normal = ActionService(sessions, registry)

    with ThreadPoolExecutor() as pool:
        first = pool.submit(pay, slow)
        assert started.wait(5)
        normal.recover(older_than=0)
        release.set()

    assert first.result().status == "succeeded"
    assert pay(normal).status == "succeeded"


# --- real crashes -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("moment", "after_recovery"), [("after_effect", "succeeded"), ("before_effect", "failed")]
)
def test_killed_process_is_recovered_without_a_duplicate(database_url, moment, after_recovery):
    child = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("crash_child.py")), database_url, moment],
        timeout=60,
        check=False,
    )
    assert child.returncode == 9

    sessions = create_session_factory(database_url)
    world = FakeWorld(DatabaseStore(sessions))
    service = ActionService(sessions, build_registry(world))
    assert service.list_actions()[0].status == "pending"

    service.recover(older_than=0)
    assert service.list_actions()[0].status == after_recovery

    assert pay(service).status == "succeeded"
    assert len(world.charges) == 1


def test_stuck_action_without_lookup_is_flagged_unknown(service, world):
    def interrupted(args, key):
        raise KeyboardInterrupt  # not an Exception, so nothing records an outcome

    registry = build_registry(world)
    real = registry["email"]
    service._registry = {"email": Tool("email", real.args_model, interrupted)}
    with pytest.raises(KeyboardInterrupt):
        service.execute("run-1", "step-1", "email", MAIL)
    assert service.list_actions()[0].status == "pending"

    service.recover(older_than=0)

    assert service.list_actions()[0].status == "unknown"


# --- upgrade, API, background job -------------------------------------------------------------


def test_a_phase_1_database_is_upgraded(tmp_path):
    url = f"sqlite:///{(tmp_path / 'old.db').as_posix()}"
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE actions (id VARCHAR(32) PRIMARY KEY, idempotency_key VARCHAR(64) "
                "UNIQUE, request_hash VARCHAR(64), run_id VARCHAR(100), step_id VARCHAR(100), "
                "tool VARCHAR(50), args JSON, status VARCHAR(20), result JSON, error TEXT, "
                "created_at DATETIME, updated_at DATETIME)"
            )
        )
    engine.dispose()

    service = ActionService(create_session_factory(url), build_registry(FakeWorld()))

    assert pay(service).attempts == 1


AGENT = {"X-API-Key": DEMO_KEYS["agent"]}
APPROVER = {"X-API-Key": DEMO_KEYS["approver"]}
BODY = {"run_id": "r", "step_id": "s", "tool": "payment", "args": PAY}


def lose_one_response(client):
    client.post("/demo/faults", json={"tool": "payment", "mode": "after_effect"})
    assert client.post("/actions", json=BODY).status_code == 202


def test_recover_endpoint_reconciles(database_url):
    client = TestClient(
        create_app(database_url, demo=True, stale_after=0, recovery_interval=0), headers=AGENT
    )
    lose_one_response(client)

    assert client.post("/recover", headers=APPROVER).json()["succeeded"] == 1
    assert client.post("/actions", json=BODY).json()["status"] == "succeeded"


def test_background_job_reconciles_without_being_asked(database_url):
    app = create_app(database_url, demo=True, stale_after=0, recovery_interval=0.05, rate_limit=0)
    with TestClient(app, headers=AGENT) as client:
        lose_one_response(client)
        deadline = time.monotonic() + 5
        while client.get("/actions").json()[0]["status"] != "succeeded":
            assert time.monotonic() < deadline, "background recovery never ran"
            time.sleep(0.05)


def test_outside_world_survives_a_restart(database_url):
    first = TestClient(create_app(database_url, demo=True), headers=AGENT)
    first.post("/actions", json=BODY)

    second = TestClient(create_app(database_url, demo=True))

    assert second.get("/demo/world").json()["charges_count"] == 1


def test_slow_fault_completes_after_its_delay():
    world = FakeWorld(hang_seconds=0.01)
    world.fail_next("payment", "hang_after_effect")
    payment = build_registry(world)["payment"]

    assert payment.run(payment.args_model(**PAY), "k")["charge_id"]


def test_recovery_during_a_call_cannot_hide_a_payment_that_then_happens(database_url, world):
    registry = build_registry(world)
    real = registry["payment"]

    def checked_too_early(args, key):
        service.recover(older_than=0)  # the provider has nothing yet
        real.run(args, key)
        raise TimeoutError("reply lost")

    registry["payment"] = Tool("payment", real.args_model, checked_too_early, real.lookup)
    service = ActionService(create_session_factory(database_url), registry)

    assert pay(service).status == "unknown", "must not claim that nothing happened"
    service.recover(older_than=0)

    assert pay(service).status == "succeeded"
    assert len(world.charges) == 1
