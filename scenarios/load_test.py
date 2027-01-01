"""Send many payments at a running SafeRun and check that repeats never charge twice.

Start the server with the rate limit off and demo mode on (the tools are fake), then:
    uv run python -m scenarios.load_test --url http://127.0.0.1:8000
"""

import argparse
import asyncio
from collections import Counter
from time import perf_counter
from uuid import uuid4

import httpx2

from saferun.security import DEMO_KEYS


async def run_load(
    http: httpx2.AsyncClient, requests: int, concurrency: int, repeat_every: int
) -> dict:
    """repeat_every=10 sends every tenth request a second time, at the same moment."""
    run_id = f"load-{uuid4().hex[:8]}"
    bodies = []
    for number in range(requests):
        args = {"customer_id": f"c{number}", "amount_minor": 100, "currency": "AED"}
        body = {"run_id": run_id, "step_id": f"s{number}", "tool": "payment", "args": args}
        bodies.append(body)
        if repeat_every and number % repeat_every == 0:
            bodies.append(body)

    async def charges() -> int:
        return (await http.get("/demo/world")).json()["charges_count"]

    before = await charges()
    gate = asyncio.Semaphore(concurrency)
    times, codes, repeats = [], Counter(), 0

    async def send(body: dict) -> None:
        nonlocal repeats
        async with gate:
            start = perf_counter()
            try:
                response = await http.post("/actions", json=body)
            except httpx2.HTTPError as exc:
                codes[type(exc).__name__] += 1
                return
            times.append((perf_counter() - start) * 1000)
            codes[response.status_code] += 1
            if response.status_code < 300 and response.json()["replayed"]:
                repeats += 1

    started = perf_counter()
    await asyncio.gather(*(send(body) for body in bodies))
    seconds = perf_counter() - started
    new_charges = await charges() - before

    times.sort()

    def percentile(share: float) -> float:
        return round(times[min(len(times) - 1, int(share * len(times)))], 1) if times else 0

    return {
        "sent": len(bodies),
        "errors": sum(n for code, n in codes.items() if code not in (200, 202)),
        "status_codes": dict(codes),
        "new_charges": new_charges,
        "duplicate_charges": max(0, new_charges - requests),
        "repeats_recognised": repeats,
        "seconds": round(seconds, 1),
        "per_second": round(len(bodies) / seconds, 1),
        "p50_ms": percentile(0.50),
        "p95_ms": percentile(0.95),
        "p99_ms": percentile(0.99),
    }


async def _main(options: argparse.Namespace) -> None:
    headers = {"X-API-Key": options.key}
    async with httpx2.AsyncClient(base_url=options.url, headers=headers, timeout=60) as http:
        report = await run_load(http, options.requests, options.concurrency, options.repeat_every)
    for name, value in report.items():
        print(f"{name:<20}{value}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Load-test a running SafeRun (fake tools)")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--key", default=DEMO_KEYS["agent"])
    parser.add_argument("--requests", type=int, default=1000)
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--repeat-every", type=int, default=10)
    asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    main()
