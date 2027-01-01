"""HTTP layer. It only translates requests and errors; the rules live in service.py."""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from saferun.db import create_session_factory
from saferun.service import ActionService, IdempotencyConflict, InvalidArguments, UnknownTool
from saferun.tools import DatabaseStore, FakeWorld, FaultMode, build_registry

log = logging.getLogger(__name__)

HOME = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SafeRun</title>
<style>body{font:16px/1.6 system-ui,sans-serif;max-width:44rem;margin:3rem auto;padding:0 1rem}
code{background:#eef;padding:0 .3rem;border-radius:4px}</style></head><body>
<h1>SafeRun</h1>
<p>A safety layer that stops AI agents from repeating real-world actions such as payments.</p>
<h2>Try it in one minute</h2>
<ol><li>Open the <a href="/docs">interactive API page</a>.</li>
<li>In <code>POST /actions</code>, change <code>run_id</code> to something of your own, such as
<code>my-test-42</code>. Send it twice. The second answer says <code>"replayed": true</code>.</li>
<li>Open <a href="/demo/world">/demo/world</a>: the count went up once, not twice.</li></ol>
<h2>Recovery</h2>
<p>Lost responses are checked with the payment tool automatically after about 30 seconds, or run
<code>POST /recover</code>. A request that certainly failed runs again when you resend it.</p>
<p>Demo only: tools are fake and everyone can see what is entered. Do not type real data.</p>
</body></html>"""


class ActionRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=100, examples=["run-1"])
    step_id: str = Field(min_length=1, max_length=100, examples=["step-1"])
    tool: str = Field(min_length=1, max_length=50, examples=["payment"])
    args: dict = Field(examples=[{"customer_id": "c1", "amount_minor": 5000, "currency": "AED"}])


class FaultRequest(BaseModel):
    tool: str = Field(pattern="^(payment|email)$")
    mode: FaultMode


def create_app(
    database_url: str,
    demo: bool,
    stale_after: float = 30,
    recovery_interval: float = 10,
) -> FastAPI:
    sessions = create_session_factory(database_url)
    world = FakeWorld(DatabaseStore(sessions))
    service = ActionService(sessions, build_registry(world))

    async def recover_forever() -> None:
        while True:
            await asyncio.sleep(recovery_interval)
            try:
                await asyncio.to_thread(service.recover, stale_after)
            except Exception:
                log.exception("recovery pass failed; trying again later")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        task = asyncio.create_task(recover_forever()) if recovery_interval > 0 else None
        yield
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="SafeRun", version="0.2.0", lifespan=lifespan)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home() -> str:
        return HOME

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/actions")
    def execute(request: ActionRequest, response: Response) -> dict:
        try:
            outcome = service.execute(request.run_id, request.step_id, request.tool, request.args)
        except UnknownTool as exc:
            raise HTTPException(404, f"unknown tool: {exc}") from exc
        except InvalidArguments as exc:
            raise HTTPException(422, exc.errors) from exc
        except IdempotencyConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        if outcome.status in ("pending", "unknown"):
            response.status_code = 202  # accepted, but we cannot yet say how it ended
        return asdict(outcome)

    @app.post("/recover")
    def recover() -> dict:
        # The age limit comes from server settings, so a caller cannot weaken it.
        return service.recover(stale_after)

    @app.get("/actions")
    def list_actions() -> list[dict]:
        return [asdict(o) for o in service.list_actions()]

    @app.get("/actions/{action_id}")
    def get_action(action_id: str) -> dict:
        outcome = service.get_action(action_id)
        if outcome is None:
            raise HTTPException(404, "action not found")
        return asdict(outcome)

    if demo:

        @app.post("/demo/faults")
        def inject_fault(request: FaultRequest) -> dict:
            world.fail_next(request.tool, request.mode)
            return {"next_call_will_fail": request.tool, "mode": request.mode}

        @app.get("/demo/world")
        def outside_world() -> dict:
            return {
                "charges_count": world.count("payment"),
                "emails_count": world.count("email"),
                "latest_charges": world.latest("payment", 10),
            }

    return app
