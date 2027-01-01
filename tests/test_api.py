import pytest
from fastapi.testclient import TestClient

from saferun.api import create_app
from saferun.security import DEMO_KEYS

AGENT = {"X-API-Key": DEMO_KEYS["agent"]}

BODY = {
    "run_id": "run-1",
    "step_id": "step-1",
    "tool": "payment",
    "args": {"customer_id": "c1", "amount_minor": 5000, "currency": "AED"},
}


@pytest.fixture
def client(database_url):
    return TestClient(create_app(database_url, demo=True), headers=AGENT)


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_home_page_introduces_the_project(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "SafeRun" in page.text and "/docs" in page.text


def test_execute_then_replay(client):
    first = client.post("/actions", json=BODY)
    second = client.post("/actions", json=BODY)

    assert first.status_code == 200
    assert first.json()["replayed"] is False
    assert second.json()["replayed"] is True
    assert client.get("/demo/world").json()["charges_count"] == 1


def test_conflicting_reuse_returns_409(client):
    client.post("/actions", json=BODY)
    changed = {**BODY, "args": {**BODY["args"], "amount_minor": 1}}
    assert client.post("/actions", json=changed).status_code == 409


def test_unknown_outcome_returns_202(client):
    client.post("/demo/faults", json={"tool": "payment", "mode": "after_effect"})
    response = client.post("/actions", json=BODY)
    assert response.status_code == 202
    assert response.json()["status"] == "unknown"


def test_unknown_tool_returns_404(client):
    assert client.post("/actions", json={**BODY, "tool": "nope"}).status_code == 404


def test_bad_arguments_return_422(client):
    assert client.post("/actions", json={**BODY, "args": {}}).status_code == 422


def test_empty_or_huge_ids_are_rejected(client):
    assert client.post("/actions", json={**BODY, "run_id": ""}).status_code == 422
    assert client.post("/actions", json={**BODY, "run_id": "x" * 101}).status_code == 422


def test_actions_can_be_listed_and_fetched(client):
    action_id = client.post("/actions", json=BODY).json()["action_id"]

    assert [a["action_id"] for a in client.get("/actions").json()] == [action_id]
    assert client.get(f"/actions/{action_id}").json()["tool"] == "payment"
    assert client.get("/actions/missing").status_code == 404


def test_demo_controls_are_off_unless_enabled(database_url):
    keys = "bot:agent:agent-key-0123456789abcdef"
    locked = TestClient(
        create_app(database_url, demo=False, api_keys=keys),
        headers={"X-API-Key": "agent-key-0123456789abcdef"},
    )
    response = locked.post("/demo/faults", json={"tool": "payment", "mode": "after_effect"})
    assert response.status_code == 404
