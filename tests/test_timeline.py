"""Phase 7: every change is written down, shown on a dashboard and traced."""

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from saferun import tracing
from saferun.api import create_app
from saferun.assistant import Assistant
from saferun.db import create_session_factory
from saferun.service import NotAwaitingApproval

PAY = {"customer_id": "customer-secret-42", "amount_minor": 5_000, "currency": "AED"}
BIG = {**PAY, "amount_minor": 90_000}
KEYS = (
    "bot:agent:agent-key-0123456789abcdef,other:agent:other-key-0123456789abcdef,"
    "asha:approver:boss-key-0123456789abcdefg"
)
BOT = {"X-API-Key": "agent-key-0123456789abcdef"}
OTHER = {"X-API-Key": "other-key-0123456789abcdef"}
BOSS = {"X-API-Key": "boss-key-0123456789abcdefg"}


def pay(service, args=PAY, client="bot"):
    return service.execute("run-1", "charge", "payment", args, client=client)


def history(service):
    return [(e["kind"], e["actor"]) for e in service.timeline("run-1")["events"]]


def kinds(service):
    return [kind for kind, _ in history(service)]


def test_a_successful_action_tells_its_story(service):
    pay(service)

    assert history(service) == [("requested", "bot"), ("started", "bot"), ("succeeded", "bot")]


def test_a_blocked_duplicate_is_visible(service):
    pay(service)
    pay(service)

    assert kinds(service)[-1] == "duplicate_blocked"


def test_approval_shows_who_decided(service):
    held = pay(service, BIG)
    service.approve(held.action_id, "asha")

    assert history(service) == [
        ("held", "bot"),
        ("approved", "asha"),
        ("started", "bot"),
        ("succeeded", "bot"),
    ]


def test_only_a_change_that_happens_is_recorded(service):
    held = pay(service, BIG)
    service.reject(held.action_id, "asha", "no")
    with pytest.raises(NotAwaitingApproval):
        service.approve(held.action_id, "ben")

    assert history(service) == [("held", "bot"), ("rejected", "asha")]


def test_lost_reply_and_recovery_are_recorded(service, world):
    world.fail_next("payment", "after_effect")
    pay(service)
    service.recover(older_than=0)

    assert history(service)[-2:] == [("unknown", "bot"), ("succeeded", "recovery")]


def test_retry_and_undo_are_recorded(service, world):
    world.fail_next("payment", "before_effect")
    pay(service)
    pay(service)
    service.undo_run("run-1", by="asha")

    assert kinds(service) == [
        "requested",
        "started",
        "failed",
        "retry",
        "started",
        "succeeded",
        "run_closed",
        "undo_started",
        "undo_done",
    ]


def test_plans_are_recorded(service, world, database_url):
    world.fail_next("payment", "before_effect")
    pay(service)
    assistant = Assistant(service, create_session_factory(database_url), stale_after=0)
    plan = assistant.draft("run-1", "asha")
    assistant.approve(plan["plan_id"], "asha")

    seen = kinds(service)
    assert [k for k in seen if k.startswith("plan_")] == [
        "plan_drafted",
        "plan_approved",
        "plan_executed",
    ]


def test_history_holds_no_arguments_or_results(service):
    pay(service)

    text = str(service.timeline("run-1")["events"])

    assert "customer-secret-42" not in text
    assert "ch_" not in text


@pytest.fixture
def client(database_url):
    return TestClient(create_app(database_url, demo=True, api_keys=KEYS, rate_limit=0))


def send(client, run_id, headers, step="s1"):
    body = {"run_id": run_id, "step_id": step, "tool": "payment", "args": PAY}
    client.post("/actions", json=body, headers=headers)


def test_each_caller_sees_only_what_they_may(client):
    send(client, "mine", BOT)
    send(client, "theirs", OTHER)

    assert [r["run_id"] for r in client.get("/runs", headers=BOT).json()] == ["mine"]
    assert {r["run_id"] for r in client.get("/runs", headers=BOSS).json()} == {"mine", "theirs"}
    assert client.get("/runs/theirs/timeline", headers=BOT).status_code == 404
    assert client.get("/runs/theirs/timeline", headers=BOSS).status_code == 200
    assert client.get("/runs").status_code == 401
    assert client.get("/runs/mine/timeline").status_code == 401


def test_in_a_shared_run_an_agent_sees_only_its_own_events(client):
    send(client, "shared", BOT, step="a")
    send(client, "shared", OTHER, step="b")

    seen = client.get("/runs/shared/timeline", headers=BOT).json()

    assert {e["step_id"] for e in seen["events"]} == {"a"}
    assert [a["step_id"] for a in seen["actions"]] == ["a"]


def test_the_run_list_summarises_states(client):
    send(client, "mine", BOT, step="a")
    send(client, "mine", BOT, step="b")

    run = client.get("/runs", headers=BOT).json()[0]

    assert (run["actions"], run["statuses"]) == (2, {"succeeded": 2})


def test_the_dashboard_cannot_run_injected_script(client):
    page = client.get("/dashboard")
    script = client.get("/dashboard.js")

    assert "default-src 'none'" in page.headers["Content-Security-Policy"]
    assert "unsafe-inline" not in page.headers["Content-Security-Policy"]
    assert "<script>" not in page.text
    assert "innerHTML" not in script.text
    assert client.get("/dashboard.css").status_code == 200


def test_a_demo_visitor_can_create_something_to_look_at(client, database_url):
    made = client.post("/demo/sample-run", headers=BOT).json()

    seen = client.get(f"/runs/{made['run_id']}/timeline", headers=BOT).json()

    assert {"duplicate_blocked", "unknown", "failed"} <= {e["kind"] for e in seen["events"]}
    locked = TestClient(create_app(database_url, demo=False, api_keys=KEYS))
    assert locked.post("/demo/sample-run", headers=BOT).status_code == 404


def test_actions_are_traced_without_their_contents(service):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracing.use_provider(provider)
    try:
        pay(service)
    finally:
        tracing.use_provider(None)

    spans = {span.name: span for span in exporter.get_finished_spans()}
    assert spans["saferun.tool"].parent.span_id == spans["saferun.execute"].context.span_id
    assert spans["saferun.execute"].attributes["saferun.status"] == "succeeded"
    assert "customer-secret-42" not in str([dict(s.attributes) for s in spans.values()])
    trace_id = format(spans["saferun.execute"].context.trace_id, "032x")
    assert {e["trace_id"] for e in service.timeline("run-1")["events"]} == {trace_id}
