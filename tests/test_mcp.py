"""Phase 5: an AI agent uses SafeRun through MCP, with the same safety rules as the HTTP API."""

import socket
import sys
from threading import Thread
from time import monotonic, sleep

import httpx2
import pytest
import uvicorn
from mcp import Client, StdioServerParameters

from saferun.api import create_app
from saferun.mcp_server import build_server, load_settings
from saferun.security import DEMO_KEYS

pytestmark = pytest.mark.anyio

PAY = {
    "run_id": "order-1",
    "step_id": "charge",
    "customer_id": "c1",
    "amount_minor": 5_000,
    "currency": "AED",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


def http_for(app, key=DEMO_KEYS["agent"]):
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://127.0.0.1",
        headers={"X-API-Key": key},
    )


def failing_http(error=None, status=None, headers=None):
    def handler(request):
        if error:
            raise error("boom", request=request)
        return httpx2.Response(status, json={"detail": "nope"}, headers=headers)

    return httpx2.AsyncClient(transport=httpx2.MockTransport(handler), base_url="http://127.0.0.1")


@pytest.fixture
def app(database_url):
    return create_app(database_url, demo=True, recovery_interval=0, rate_limit=0)


async def call(http, tool, args):
    async with Client(build_server(http)) as client:
        return await client.call_tool(tool, args)


def text(result):
    return " ".join(block.text for block in result.content)


async def world(app):
    async with http_for(app) as http:
        return (await http.get("/demo/world")).json()


async def test_the_agent_is_offered_no_way_to_approve(app):
    async with Client(build_server(http_for(app))) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}

    assert names == {"charge_payment", "reserve_item", "send_email", "get_action", "undo_run"}


async def test_repeating_a_call_charges_once(app):
    first = await call(http_for(app), "charge_payment", PAY)
    again = await call(http_for(app), "charge_payment", PAY)

    assert first.structured_content["status"] == "succeeded"
    assert again.structured_content["replayed"] is True
    assert (await world(app))["charges_count"] == 1


async def test_a_large_payment_waits_and_the_agent_is_told_not_to_resend(app):
    result = await call(http_for(app), "charge_payment", {**PAY, "amount_minor": 90_000})

    assert result.structured_content["status"] == "awaiting_approval"
    assert "do not send it again" in result.structured_content["next_step"].lower()
    assert (await world(app))["charges_count"] == 0


async def test_a_lost_reply_tells_the_agent_to_keep_the_same_ids(app):
    async with http_for(app) as http:
        await http.post("/demo/faults", json={"tool": "payment", "mode": "after_effect"})

    result = await call(http_for(app), "charge_payment", PAY)

    assert result.structured_content["status"] == "unknown"
    assert "same run_id and step_id" in result.structured_content["next_step"]


@pytest.mark.parametrize(
    "change",
    [{"amount_minor": 50.0}, {"amount_minor": "50"}, {"run_id": "a/b"}, {"run_id": ".."}],
)
async def test_unclear_amounts_and_unsafe_ids_are_refused(app, change):
    result = await call(http_for(app), "charge_payment", {**PAY, **change})

    assert result.is_error
    assert (await world(app))["charges_count"] == 0


async def test_the_agent_can_check_and_undo_its_work(app):
    room = {"run_id": "order-1", "step_id": "room", "item_id": "room-7", "quantity": 1}
    held = await call(http_for(app), "reserve_item", room)
    await call(http_for(app), "charge_payment", PAY)
    mail = {"run_id": "order-2", "step_id": "mail", "to": "a@example.com", "subject": "Hi"}
    await call(http_for(app), "send_email", {**mail, "body": "x"})

    seen = await call(
        http_for(app), "get_action", {"action_id": held.structured_content["action_id"]}
    )
    report = await call(http_for(app), "undo_run", {"run_id": "order-1"})

    assert seen.structured_content["status"] == "succeeded"
    assert report.structured_content["status"] == "undone"
    now = await world(app)
    assert (now["refunds_count"], now["releases_count"], now["emails_count"]) == (1, 1, 1)


async def test_unreachable_saferun_says_nothing_was_sent():
    result = await call(failing_http(error=httpx2.ConnectError), "charge_payment", PAY)

    assert result.is_error
    assert "nothing was sent" in text(result)


@pytest.mark.parametrize(
    "http",
    [failing_http(error=httpx2.ReadTimeout), failing_http(status=500)],
    ids=["timeout", "server-error"],
)
async def test_no_clear_answer_is_never_reported_as_failure(http):
    result = await call(http, "charge_payment", PAY)

    assert result.is_error
    assert "may have happened" in text(result)
    assert "same run_id and step_id" in text(result)


async def test_a_wrong_key_is_explained_without_printing_it(app):
    result = await call(http_for(app, key="secret-wrong-key"), "charge_payment", PAY)

    assert result.is_error
    assert "key" in text(result)
    assert "secret-wrong-key" not in text(result)


async def test_rate_limit_says_how_long_to_wait():
    limited = failing_http(status=429, headers={"Retry-After": "17"})

    result = await call(limited, "charge_payment", PAY)

    assert "17 seconds" in text(result)


def test_the_key_is_required_and_only_sent_safely():
    with pytest.raises(ValueError, match="SAFERUN_API_KEY"):
        load_settings({})
    with pytest.raises(ValueError, match="https"):
        load_settings({"SAFERUN_API_KEY": "k", "SAFERUN_URL": "http://saferun.example.com"})
    assert load_settings({"SAFERUN_API_KEY": "k"}) == ("http://127.0.0.1:8000", "k")
    remote = {"SAFERUN_API_KEY": "k", "SAFERUN_URL": "https://saferun.example.com/"}
    assert load_settings(remote) == ("https://saferun.example.com", "k")


@pytest.fixture
def live_server(app):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    deadline = monotonic() + 15
    while not server.started:
        assert monotonic() < deadline, "test server did not start"
        sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


async def test_a_real_mcp_client_over_stdio(live_server, app):
    process = StdioServerParameters(
        command=sys.executable,
        args=["-m", "saferun.mcp_server"],
        env={"SAFERUN_URL": live_server, "SAFERUN_API_KEY": DEMO_KEYS["agent"]},
    )

    async with Client(process) as client:
        await client.call_tool("charge_payment", PAY)
        again = await client.call_tool("charge_payment", PAY)

    assert again.structured_content["replayed"] is True
    assert (await world(app))["charges_count"] == 1
