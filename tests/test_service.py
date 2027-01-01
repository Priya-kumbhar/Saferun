"""Core safety rules. Each test name states the rule it protects."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from saferun.db import create_session_factory, normalize_url
from saferun.service import ActionService, IdempotencyConflict, InvalidArguments, UnknownTool
from saferun.tools import Tool, build_registry

PAY = {"customer_id": "c1", "amount_minor": 5000, "currency": "AED"}


def test_successful_action_runs_once_and_is_recorded(service, world):
    outcome = service.execute("run-1", "step-1", "payment", PAY)

    assert outcome.status == "succeeded"
    assert outcome.replayed is False
    assert outcome.result["charge_id"]
    assert len(world.charges) == 1


def test_retry_returns_stored_result_without_running_again(service, world):
    first = service.execute("run-1", "step-1", "payment", PAY)
    second = service.execute("run-1", "step-1", "payment", PAY)

    assert second.replayed is True
    assert second.result == first.result
    assert len(world.charges) == 1


def test_different_steps_are_different_actions(service, world):
    service.execute("run-1", "step-1", "payment", PAY)
    service.execute("run-1", "step-2", "payment", PAY)

    assert len(world.charges) == 2


def test_ids_cannot_collide_by_joining(service, world):
    service.execute("a:b", "c", "payment", PAY)
    service.execute("a", "b:c", "payment", PAY)

    assert len(world.charges) == 2


def test_same_step_with_different_arguments_is_rejected(service, world):
    service.execute("run-1", "step-1", "payment", PAY)

    with pytest.raises(IdempotencyConflict):
        service.execute("run-1", "step-1", "payment", {**PAY, "amount_minor": 9999})
    assert len(world.charges) == 1


def test_same_step_with_different_tool_is_rejected(service, world):
    service.execute("run-1", "step-1", "payment", PAY)

    with pytest.raises(IdempotencyConflict):
        service.execute(
            "run-1", "step-1", "email", {"to": "a@example.com", "subject": "s", "body": "b"}
        )
    assert world.emails == []


def test_lost_response_is_unknown_and_retry_does_not_charge_again(service, world):
    world.fail_next("payment", "after_effect")

    first = service.execute("run-1", "step-1", "payment", PAY)
    second = service.execute("run-1", "step-1", "payment", PAY)

    assert first.status == "unknown"
    assert second.status == "unknown"
    assert second.replayed is True
    assert len(world.charges) == 1


def test_refusal_before_effect_is_failed(service, world):
    world.fail_next("payment", "before_effect")

    outcome = service.execute("run-1", "step-1", "payment", PAY)

    assert outcome.status == "failed"
    assert outcome.error
    assert world.charges == []


def test_unknown_tool_is_rejected(service):
    with pytest.raises(UnknownTool):
        service.execute("run-1", "step-1", "launch_rocket", {})


@pytest.mark.parametrize("bad", [0, -1, 10.5, "5000"])
def test_invalid_amount_is_rejected_and_nothing_is_recorded(service, world, bad):
    with pytest.raises(InvalidArguments):
        service.execute("run-1", "step-1", "payment", {**PAY, "amount_minor": bad})
    assert service.list_actions() == []
    assert world.charges == []


def test_intent_is_saved_before_the_tool_is_called(database_url, world):
    seen = []
    registry = build_registry(world)
    real = registry["payment"]

    def spy(args, key):
        seen.append(service.list_actions()[0].status)
        return real.run(args, key)

    registry["payment"] = Tool("payment", real.args_model, spy)
    service = ActionService(create_session_factory(database_url), registry)

    service.execute("run-1", "step-1", "payment", PAY)

    assert seen == ["pending"]


def test_ledger_survives_a_restart(database_url, world, service):
    service.execute("run-1", "step-1", "payment", PAY)

    restarted = ActionService(create_session_factory(database_url), build_registry(world))
    outcome = restarted.execute("run-1", "step-1", "payment", PAY)

    assert outcome.replayed is True
    assert len(world.charges) == 1


def test_duplicate_arriving_while_first_is_still_running_does_not_run(database_url, world):
    started, release = Event(), Event()
    registry = build_registry(world)
    real = registry["payment"]

    def slow(args, key):
        started.set()
        release.wait(5)
        return real.run(args, key)

    registry["payment"] = Tool("payment", real.args_model, slow)
    service = ActionService(create_session_factory(database_url), registry)

    with ThreadPoolExecutor() as pool:
        first = pool.submit(service.execute, "run-1", "step-1", "payment", PAY)
        assert started.wait(5)
        duplicate = service.execute("run-1", "step-1", "payment", PAY)
        release.set()

    assert duplicate.status == "pending"
    assert first.result().status == "succeeded"
    assert len(world.charges) == 1


def test_twenty_simultaneous_requests_charge_once(service, world):
    with ThreadPoolExecutor(20) as pool:
        outcomes = list(
            pool.map(lambda _: service.execute("run-1", "step-1", "payment", PAY), range(20))
        )

    assert len(world.charges) == 1
    assert sum(not o.replayed for o in outcomes) == 1


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@h/d", "postgresql+psycopg://u:p@h/d"),
        ("postgresql://u:p@h/d?sslmode=require", "postgresql+psycopg://u:p@h/d?sslmode=require"),
        ("sqlite:///x.db", "sqlite:///x.db"),
    ],
)
def test_hosted_database_urls_are_normalised(given, expected):
    assert normalize_url(given) == expected


def test_email_is_also_sent_only_once(service, world):
    mail = {"to": "a@example.com", "subject": "Hi", "body": "Hello"}
    service.execute("run-1", "step-1", "email", mail)
    service.execute("run-1", "step-1", "email", mail)

    assert len(world.emails) == 1
