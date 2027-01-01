"""The load test itself must count honestly."""

import httpx2
import pytest

from saferun.api import create_app
from saferun.security import DEMO_KEYS
from scenarios.load_test import run_load

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_every_request_is_counted_and_repeats_add_no_charges(database_url):
    app = create_app(database_url, demo=True, recovery_interval=0, rate_limit=0)
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://127.0.0.1",
        headers={"X-API-Key": DEMO_KEYS["agent"]},
    ) as http:
        report = await run_load(http, requests=40, concurrency=8, repeat_every=4)

    assert report["sent"] == 50  # 40 new requests and 10 repeats
    assert (report["errors"], report["new_charges"], report["duplicate_charges"]) == (0, 40, 0)
    assert report["repeats_recognised"] == 10
    assert 0 < report["p50_ms"] <= report["p95_ms"] <= report["p99_ms"]
    assert report["per_second"] > 0


async def test_failed_requests_are_reported_not_hidden():
    def refuse(request):
        if request.url.path == "/demo/world":
            return httpx2.Response(200, json={"charges_count": 0})
        return httpx2.Response(500, json={"detail": "boom"})

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(refuse), base_url="http://127.0.0.1"
    ) as http:
        report = await run_load(http, requests=5, concurrency=2, repeat_every=0)

    assert (report["errors"], report["new_charges"]) == (5, 0)
    assert report["status_codes"] == {500: 5}
