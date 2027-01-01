"""HTTP layer. It only translates requests and errors; the rules live in service.py."""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Response, Security
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from saferun.assistant import (
    Assistant,
    LLMPlanner,
    PlanNotFound,
    PlanNotOpen,
    PlanStale,
)
from saferun.db import create_session_factory
from saferun.policy import Policy
from saferun.security import DEMO_KEYS, Client, RateLimiter, find_client, load_clients
from saferun.service import (
    ActionNotFound,
    ActionService,
    IdempotencyConflict,
    InvalidArguments,
    NotAwaitingApproval,
    RunNotFound,
    UnknownTool,
)
from saferun.tools import DatabaseStore, FakeWorld, FaultMode, build_registry

log = logging.getLogger(__name__)

HOME = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SafeRun</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;max-width:44rem;margin:3rem auto;padding:0 1rem}}
code{{background:#eef;padding:0 .3rem;border-radius:4px}}</style></head><body>
<h1>SafeRun</h1>
<p>A safety layer that stops AI agents from repeating real-world actions such as payments.</p>
<h2>Try it in one minute</h2>
<ol><li>See runs and their history on the <a href="/dashboard">dashboard</a>.</li>
<li>Open the <a href="/docs">interactive API page</a>, press <b>Authorize</b> and enter the
agent key.</li>
<li>In <code>POST /actions</code>, change <code>run_id</code> to something of your own, such as
<code>my-test-42</code>. Send it twice. The second answer says <code>"replayed": true</code>.</li>
<li>Open <a href="/demo/world">/demo/world</a>: the count went up once, not twice.</li></ol>
{keys}
<h2>Approvals</h2>
<p>A payment above the limit waits for a person. Send one with <code>amount_minor</code> 90000,
then approve it with the approver key at <code>POST /actions/{{action_id}}/approve</code>.</p>
<h2>Undo</h2>
<p>Send a <code>reservation</code> (<code>item_id</code>, <code>quantity</code>) and a
<code>payment</code> with the same <code>run_id</code>, then call
<code>POST /runs/{{run_id}}/undo</code>. The payment is refunded first, then the reservation
released. <code>/demo/world</code> shows both.</p>
<h2>Recovery plans</h2>
<p>With the approver key, <code>POST /runs/{{run_id}}/plan</code> explains a run and proposes what
to do. Nothing happens until <code>POST /plans/{{plan_id}}/approve</code>.</p>
<h2>Recovery</h2>
<p>Lost responses are checked with the payment tool automatically after about 30 seconds, or run
<code>POST /recover</code>. A request that certainly failed runs again when you resend it.</p>
<p>Demo only: tools are fake and everyone can see what is entered. Do not type real data.</p>
</body></html>"""


DEMO_KEY_NOTE = f"""<p>Demo keys, shared by every visitor:
agent <code>{DEMO_KEYS["agent"]}</code>, approver <code>{DEMO_KEYS["approver"]}</code></p>"""


STATIC = Path(__file__).parent / "static"
# Only our own files may run or load, so injected text cannot become script.
DASHBOARD_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)


class ActionRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=100, examples=["run-1"])
    step_id: str = Field(min_length=1, max_length=100, examples=["step-1"])
    tool: str = Field(min_length=1, max_length=50, examples=["payment"])
    args: dict = Field(examples=[{"customer_id": "c1", "amount_minor": 5000, "currency": "AED"}])


class FaultRequest(BaseModel):
    tool: str = Field(pattern="^(payment|refund|reservation|release|email)$")
    mode: FaultMode


class RejectRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500)


def create_app(
    database_url: str,
    demo: bool,
    stale_after: float = 30,
    recovery_interval: float = 10,
    api_keys: str | None = None,
    rate_limit: int = 60,
    policy: Policy | None = None,
    llm: LLMPlanner | list[LLMPlanner] | None = None,
) -> FastAPI:
    clients = load_clients(api_keys, demo)
    limiter = RateLimiter(rate_limit)
    sessions = create_session_factory(database_url)
    world = FakeWorld(DatabaseStore(sessions))
    service = ActionService(sessions, build_registry(world), policy)
    assistant = Assistant(service, sessions, llm, stale_after)
    key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

    def allow(*roles: str):
        def check(key: Annotated[str | None, Security(key_header)] = None) -> Client:
            caller = find_client(clients, key)
            if caller is None:
                raise HTTPException(401, "send a valid X-API-Key header")
            wait = limiter.wait_seconds(caller.name)
            if wait:
                raise HTTPException(429, "too many requests", {"Retry-After": str(wait)})
            if caller.role not in roles:
                raise HTTPException(403, f"only these roles may do this: {', '.join(roles)}")
            return caller

        return check

    Agent = Annotated[Client, Depends(allow("agent"))]
    Approver = Annotated[Client, Depends(allow("approver"))]
    Anyone = Annotated[Client, Depends(allow("agent", "approver"))]

    def owner_filter(caller: Client) -> str | None:
        return caller.name if caller.role == "agent" else None  # approvers see everything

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

    app = FastAPI(title="SafeRun", version="0.7.0", lifespan=lifespan)

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home() -> str:
        # Only the published demo keys are ever shown, never configured ones.
        return HOME.format(keys=DEMO_KEY_NOTE if not (api_keys or "").strip() else "")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/actions")
    def execute(request: ActionRequest, response: Response, caller: Agent) -> dict:
        try:
            outcome = service.execute(
                request.run_id, request.step_id, request.tool, request.args, client=caller.name
            )
        except UnknownTool as exc:
            raise HTTPException(404, f"unknown tool: {exc}") from exc
        except InvalidArguments as exc:
            raise HTTPException(422, exc.errors) from exc
        except IdempotencyConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        if outcome.status in ("awaiting_approval", "pending", "unknown"):
            response.status_code = 202  # accepted, but we cannot yet say how it ended
        return asdict(outcome)

    def decide(action) -> dict:
        try:
            return asdict(action())
        except ActionNotFound as exc:
            raise HTTPException(404, "action not found") from exc
        except NotAwaitingApproval as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/actions/{action_id}/approve")
    def approve(action_id: str, caller: Approver) -> dict:
        return decide(lambda: service.approve(action_id, caller.name))

    @app.post("/actions/{action_id}/reject")
    def reject(action_id: str, caller: Approver, request: RejectRequest | None = None) -> dict:
        note = request.note if request else None
        return decide(lambda: service.reject(action_id, caller.name, note))

    @app.post("/runs/{run_id}/undo")
    def undo_run(run_id: str, caller: Anyone) -> dict:
        try:
            return service.undo_run(run_id, client=owner_filter(caller), by=caller.name)
        except RunNotFound as exc:
            raise HTTPException(404, "run not found") from exc

    def dashboard_file(name: str, media_type: str) -> FileResponse:
        headers = {
            "Content-Security-Policy": DASHBOARD_POLICY,
            "X-Content-Type-Options": "nosniff",
        }
        return FileResponse(STATIC / name, media_type=media_type, headers=headers)

    @app.get("/dashboard", include_in_schema=False)
    def dashboard() -> FileResponse:
        return dashboard_file("dashboard.html", "text/html")

    @app.get("/dashboard.js", include_in_schema=False)
    def dashboard_script() -> FileResponse:
        return dashboard_file("dashboard.js", "text/javascript")

    @app.get("/dashboard.css", include_in_schema=False)
    def dashboard_style() -> FileResponse:
        return dashboard_file("dashboard.css", "text/css")

    @app.get("/runs")
    def list_runs(caller: Anyone) -> list[dict]:
        return service.list_runs(client=owner_filter(caller))

    @app.get("/runs/{run_id}/timeline")
    def timeline(run_id: str, caller: Anyone) -> dict:
        try:
            return service.timeline(run_id, client=owner_filter(caller))
        except RunNotFound as exc:
            raise HTTPException(404, "run not found") from exc

    def planned(action) -> dict:
        try:
            return action()
        except (RunNotFound, PlanNotFound) as exc:
            raise HTTPException(404, "not found") from exc
        except (PlanNotOpen, PlanStale) as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/runs/{run_id}/plan")
    def draft_plan(run_id: str, caller: Approver) -> dict:
        return planned(lambda: assistant.draft(run_id, caller.name))

    @app.get("/plans/{plan_id}")
    def get_plan(plan_id: str, caller: Approver) -> dict:
        return planned(lambda: assistant.get(plan_id))

    @app.post("/plans/{plan_id}/approve")
    def approve_plan(plan_id: str, caller: Approver) -> dict:
        return planned(lambda: assistant.approve(plan_id, caller.name))

    @app.post("/plans/{plan_id}/reject")
    def reject_plan(plan_id: str, caller: Approver) -> dict:
        return planned(lambda: assistant.reject(plan_id, caller.name))

    @app.post("/recover")
    def recover(caller: Approver) -> dict:
        # The age limit comes from server settings, so a caller cannot weaken it.
        return service.recover(stale_after)

    @app.get("/actions")
    def list_actions(caller: Anyone, status: str | None = None) -> list[dict]:
        found = service.list_actions(status=status, client=owner_filter(caller))
        return [asdict(o) for o in found]

    @app.get("/actions/{action_id}")
    def get_action(action_id: str, caller: Anyone) -> dict:
        outcome = service.get_action(action_id)
        owner = owner_filter(caller)
        # 404, not 403: do not reveal that another agent's action exists.
        if outcome is None or (owner and outcome.client not in (None, owner)):
            raise HTTPException(404, "action not found")
        return asdict(outcome)

    if demo:

        @app.post("/demo/faults")
        def inject_fault(request: FaultRequest, caller: Anyone) -> dict:
            world.fail_next(request.tool, request.mode)
            return {"next_call_will_fail": request.tool, "mode": request.mode}

        @app.post("/demo/sample-run")
        def sample_run(caller: Anyone) -> dict:
            """A short run with a lost reply, a repeat and a refusal, to look at."""
            run_id = f"sample-{uuid4().hex[:8]}"
            room = {"item_id": "room-7", "quantity": 1}
            pay = {"customer_id": "sample", "amount_minor": 5000, "currency": "AED"}
            mail = {"to": "guest@example.com", "subject": "Booked", "body": "See you"}

            def step(name: str, tool: str, args: dict) -> None:
                service.execute(run_id, name, tool, args, client=caller.name)

            step("reserve", "reservation", room)
            world.fail_next("payment", "after_effect")
            step("charge", "payment", pay)
            step("charge", "payment", pay)  # the repeat is blocked
            world.fail_next("email", "before_effect")
            step("confirm", "email", mail)
            return {"run_id": run_id}

        @app.get("/demo/world")
        def outside_world() -> dict:
            return {
                "charges_count": world.count("payment"),
                "emails_count": world.count("email"),
                "refunds_count": world.count("refund"),
                "reservations_count": world.count("reservation"),
                "releases_count": world.count("release"),
                "latest_charges": world.latest("payment", 10),
            }

    return app
