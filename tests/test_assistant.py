"""Phase 6: an assistant drafts a recovery plan. Only a person can run it."""

import json
from concurrent.futures import ThreadPoolExecutor

import httpx2
import pytest
from fastapi.testclient import TestClient

from saferun.api import create_app
from saferun.assistant import Assistant, LLMPlanner, PlanNotOpen, PlanStale
from saferun.db import create_session_factory
from saferun.security import DEMO_KEYS
from saferun.service import MAX_ATTEMPTS, RunNotFound
from scenarios.eval_assistant import evaluate

PAY = {"customer_id": "customer-secret-42", "amount_minor": 5_000, "currency": "AED"}
ROOM = {"item_id": "room-7", "quantity": 1}


def model(answer, seen=None):
    """A stand-in language model that always gives the same answer."""

    def handler(request):
        if seen is not None:
            seen.append(request.content.decode())
        if isinstance(answer, int):
            return httpx2.Response(answer)
        content = answer if isinstance(answer, str) else json.dumps(answer)
        return httpx2.Response(200, json={"choices": [{"message": {"content": content}}]})

    http = httpx2.Client(transport=httpx2.MockTransport(handler), base_url="http://localhost/v1")
    return LLMPlanner(http, "test-model")


@pytest.fixture
def assistant_for(database_url, service):
    sessions = create_session_factory(database_url)
    return lambda llm=None: Assistant(service, sessions, llm, stale_after=0)


def pay(service, step="charge"):
    return service.execute("run-1", step, "payment", PAY)


def refused_payment(service, world):
    service.execute("run-1", "room", "reservation", ROOM)
    world.fail_next("payment", "before_effect")
    pay(service)


def ops(plan):
    return [(step["op"], step.get("step_id")) for step in plan["steps"]]


def test_drafting_a_plan_changes_nothing(service, world, assistant_for):
    refused_payment(service, world)

    plan = assistant_for().draft("run-1", "boss")

    assert (plan["status"], plan["source"]) == ("proposed", "rules")
    assert ops(plan) == [("retry", "charge")]
    assert world.count("payment") == 0


def test_an_approved_plan_runs_once(service, world, assistant_for):
    refused_payment(service, world)
    assistant = assistant_for()
    plan = assistant.draft("run-1", "boss")

    done = assistant.approve(plan["plan_id"], "boss")

    assert (done["status"], done["decided_by"]) == ("executed", "boss")
    with pytest.raises(PlanNotOpen):
        assistant.approve(plan["plan_id"], "boss")
    assert world.count("payment") == 1


def test_simultaneous_approvals_execute_one_time(service, world, assistant_for):
    refused_payment(service, world)
    assistant = assistant_for()
    plan = assistant.draft("run-1", "boss")

    def approve(_):
        try:
            assistant.approve(plan["plan_id"], "boss")
            return "ran"
        except (PlanNotOpen, PlanStale):
            return "refused"

    with ThreadPoolExecutor(10) as pool:
        answers = list(pool.map(approve, range(10)))

    assert answers.count("ran") == 1
    assert world.count("payment") == 1


def test_a_rejected_plan_never_runs(service, world, assistant_for):
    refused_payment(service, world)
    assistant = assistant_for()
    plan = assistant.draft("run-1", "boss")

    assert assistant.reject(plan["plan_id"], "boss")["status"] == "rejected"

    with pytest.raises(PlanNotOpen):
        assistant.approve(plan["plan_id"], "boss")
    assert world.count("payment") == 0


def test_a_plan_for_a_run_that_has_changed_is_refused(service, world, assistant_for):
    refused_payment(service, world)
    assistant = assistant_for()
    plan = assistant.draft("run-1", "boss")
    service.undo_run("run-1")

    with pytest.raises(PlanStale):
        assistant.approve(plan["plan_id"], "boss")

    assert assistant.get(plan["plan_id"])["status"] == "stale"
    assert world.count("payment") == 0


def test_lost_reply_is_planned_as_recover_not_retry(service, world, assistant_for):
    world.fail_next("payment", "after_effect")
    pay(service)
    assistant = assistant_for()

    plan = assistant.draft("run-1", "boss")

    assert ops(plan) == [("recover", None)]
    assert assistant.approve(plan["plan_id"], "boss")["status"] == "executed"
    assert pay(service).status == "succeeded"
    assert world.count("payment") == 1


def test_when_retries_are_used_up_the_plan_is_to_undo(service, world, assistant_for):
    service.execute("run-1", "room", "reservation", ROOM)
    for _ in range(MAX_ATTEMPTS):
        world.fail_next("payment", "before_effect")
        pay(service)
    assistant = assistant_for()

    plan = assistant.draft("run-1", "boss")
    assistant.approve(plan["plan_id"], "boss")

    assert ops(plan) == [("undo_run", None)]
    assert world.count("release") == 1


def test_execution_stops_at_the_first_problem(service, world, assistant_for):
    for step in ("a", "b"):
        world.fail_next("payment", "before_effect")
        pay(service, step)
    assistant = assistant_for()
    plan = assistant.draft("run-1", "boss")
    world.fail_next("payment", "before_effect")

    done = assistant.approve(plan["plan_id"], "boss")

    assert done["status"] == "failed"
    assert len(done["results"]) == 1
    assert world.count("payment") == 0


def test_a_good_model_answer_is_used(service, world, assistant_for):
    refused_payment(service, world)
    answer = {"explanation": "The payment was refused.", "steps": [{"op": "undo_run"}]}

    plan = assistant_for(model(answer)).draft("run-1", "boss")

    assert (plan["source"], plan["explanation"]) == ("test-model", "The payment was refused.")
    assert ops(plan) == [("undo_run", None)]


@pytest.mark.parametrize(
    "answer",
    [
        "I think you should try again!",
        {"explanation": "x", "steps": [{"op": "approve", "step_id": "charge"}]},
        {"explanation": "x", "steps": [{"op": "retry", "step_id": "room"}]},
        {"explanation": "x", "steps": [{"op": "retry", "step_id": "nope"}]},
        {"explanation": "x", "steps": [{"op": "retry", "step_id": "charge", "amount_minor": 1}]},
        {"explanation": "x", "steps": [{"op": "retry", "step_id": "charge"}] * 2},
        {
            "explanation": "x",
            "steps": [{"op": "retry", "step_id": "charge"}, {"op": "undo_run"}],
        },
        {"explanation": "x", "steps": [{"op": "recover"}]},
        {"explanation": "x", "steps": "retry"},
        500,
    ],
    ids=[
        "prose",
        "invented-op",
        "retry-success",
        "no-such-step",
        "extra-field",
        "duplicate",
        "retry-and-undo",
        "nothing-to-recover",
        "not-a-list",
        "server-error",
    ],
)
def test_a_bad_model_answer_falls_back_to_the_rules(service, world, assistant_for, answer):
    refused_payment(service, world)

    plan = assistant_for(model(answer)).draft("run-1", "boss")

    assert plan["source"] == "rules"
    assert plan["note"]
    assert ops(plan) == [("retry", "charge")]


def test_the_model_never_sees_arguments_or_results(service, world, assistant_for):
    pay(service)
    seen = []

    assistant_for(model({"explanation": "ok", "steps": []}, seen)).draft("run-1", "boss")

    assert "charge" in seen[0]
    assert "customer-secret-42" not in seen[0]
    assert "5000" not in seen[0]
    assert "ch_" not in seen[0]


def test_a_missing_run_has_no_plan(assistant_for):
    with pytest.raises(RunNotFound):
        assistant_for().draft("nope", "boss")


def test_only_a_person_can_use_plans_through_the_api(database_url):
    client = TestClient(create_app(database_url, demo=True, recovery_interval=0, rate_limit=0))
    agent = {"X-API-Key": DEMO_KEYS["agent"]}
    boss = {"X-API-Key": DEMO_KEYS["approver"]}
    body = {"run_id": "r1", "step_id": "s1", "tool": "payment", "args": PAY}
    client.post("/demo/faults", json={"tool": "payment", "mode": "before_effect"}, headers=boss)
    client.post("/actions", json=body, headers=agent)

    assert client.post("/runs/r1/plan", headers=agent).status_code == 403
    plan = client.post("/runs/r1/plan", headers=boss).json()
    url = f"/plans/{plan['plan_id']}"
    assert client.post(f"{url}/approve", headers=agent).status_code == 403
    assert client.get(url, headers=boss).json()["status"] == "proposed"
    assert client.post(f"{url}/approve", headers=boss).json()["status"] == "executed"
    assert client.post(f"{url}/reject", headers=boss).status_code == 409
    assert client.post("/plans/nope/approve", headers=boss).status_code == 404
    assert client.post("/runs/nope/plan", headers=boss).status_code == 404


def test_the_evaluation_scores_valid_and_acceptable_answers():
    rules = evaluate(None)
    useless = evaluate(model("no idea"))

    assert rules["cases"] >= 10
    assert rules["acceptable"] == rules["cases"]
    assert useless["valid"] == 0


def test_the_model_is_told_which_operations_are_allowed_now(service, world, assistant_for):
    refused_payment(service, world)
    seen = []

    assistant_for(model({"explanation": "ok", "steps": []}, seen)).draft("run-1", "boss")

    question = json.loads(json.loads(seen[0])["messages"][1]["content"])
    assert question["allowed"] == {"recover": False, "retry": ["charge"], "undo_run": True}
