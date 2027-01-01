"""Who may do what, and how often."""

import pytest
from fastapi.testclient import TestClient

from saferun.api import create_app
from saferun.security import DEMO_KEYS, RateLimiter, load_clients

AGENT_KEY = "agent-key-0123456789abcdef"
OTHER_KEY = "other-key-0123456789abcdef"
BOSS_KEY = "boss-key-0123456789abcdefg"
KEYS = f"bot:agent:{AGENT_KEY},other:agent:{OTHER_KEY},asha:approver:{BOSS_KEY}"
BIG = {
    "run_id": "r",
    "step_id": "s",
    "tool": "payment",
    "args": {"customer_id": "c1", "amount_minor": 90_000, "currency": "AED"},
}


def as_(key):
    return {"X-API-Key": key}


@pytest.fixture
def client(database_url):
    return TestClient(create_app(database_url, demo=False, api_keys=KEYS))


def hold(client):
    response = client.post("/actions", json=BIG, headers=as_(AGENT_KEY))
    assert response.status_code == 202
    return response.json()["action_id"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/actions"),
        ("get", "/actions"),
        ("get", "/actions/x"),
        ("post", "/actions/x/approve"),
        ("post", "/actions/x/reject"),
        ("post", "/recover"),
    ],
)
def test_no_key_or_a_wrong_key_is_refused(client, method, path):
    assert getattr(client, method)(path).status_code == 401
    assert getattr(client, method)(path, headers=as_("wrong")).status_code == 401


def test_health_and_home_page_need_no_key(client):
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200


def test_agent_cannot_approve_its_own_request(client):
    action_id = hold(client)

    response = client.post(f"/actions/{action_id}/approve", headers=as_(AGENT_KEY))

    assert response.status_code == 403


def test_approver_cannot_submit_actions(client):
    assert client.post("/actions", json=BIG, headers=as_(BOSS_KEY)).status_code == 403


def test_approver_approves_and_a_second_decision_conflicts(client):
    action_id = hold(client)
    url = f"/actions/{action_id}"

    done = client.post(f"{url}/approve", headers=as_(BOSS_KEY))
    again = client.post(f"{url}/reject", json={"note": "late"}, headers=as_(BOSS_KEY))

    assert (done.json()["status"], done.json()["decided_by"]) == ("succeeded", "asha")
    assert again.status_code == 409


def test_reject_through_the_api(client):
    action_id = hold(client)

    response = client.post(
        f"/actions/{action_id}/reject", json={"note": "no"}, headers=as_(BOSS_KEY)
    )

    assert response.json()["status"] == "rejected"


def test_deciding_on_a_missing_action_is_404(client):
    assert client.post("/actions/nope/approve", headers=as_(BOSS_KEY)).status_code == 404


def test_agents_only_see_their_own_actions(client):
    action_id = hold(client)

    assert client.get("/actions", headers=as_(OTHER_KEY)).json() == []
    assert client.get(f"/actions/{action_id}", headers=as_(OTHER_KEY)).status_code == 404
    assert len(client.get("/actions?status=awaiting_approval", headers=as_(BOSS_KEY)).json()) == 1


def test_production_without_keys_refuses_to_start(database_url):
    with pytest.raises(ValueError, match="SAFERUN_API_KEYS"):
        create_app(database_url, demo=False)


def test_demo_without_keys_publishes_demo_keys(database_url):
    client = TestClient(create_app(database_url, demo=True))

    assert DEMO_KEYS["agent"] in client.get("/").text
    assert client.get("/actions", headers=as_(DEMO_KEYS["agent"])).status_code == 200


def test_real_keys_are_never_shown(database_url):
    client = TestClient(create_app(database_url, demo=True, api_keys=KEYS))

    page = client.get("/").text

    assert AGENT_KEY not in page and BOSS_KEY not in page
    assert client.get("/actions", headers=as_(DEMO_KEYS["agent"])).status_code == 401


@pytest.mark.parametrize(
    "bad",
    [
        "bot:agent:short",
        f"bot:admin:{AGENT_KEY}",
        f"bot:{AGENT_KEY}",
        f"a:agent:{AGENT_KEY},b:approver:{AGENT_KEY}",
    ],
)
def test_unsafe_key_settings_are_rejected_without_printing_the_key(bad):
    with pytest.raises(ValueError) as error:
        load_clients(bad, demo=False)
    assert AGENT_KEY not in str(error.value)


def test_too_many_requests_get_429_per_client(database_url):
    client = TestClient(create_app(database_url, demo=False, api_keys=KEYS, rate_limit=3))
    codes = [client.get("/actions", headers=as_(AGENT_KEY)).status_code for _ in range(4)]

    assert codes == [200, 200, 200, 429]
    refused = client.get("/actions", headers=as_(AGENT_KEY))
    assert int(refused.headers["Retry-After"]) > 0
    assert client.get("/actions", headers=as_(OTHER_KEY)).status_code == 200


def test_the_limit_resets_after_a_minute():
    now = [1000.0]
    limiter = RateLimiter(2, clock=lambda: now[0])
    assert [limiter.wait_seconds("a") for _ in range(2)] == [0, 0]
    assert limiter.wait_seconds("a") > 0

    now[0] += 61

    assert limiter.wait_seconds("a") == 0
