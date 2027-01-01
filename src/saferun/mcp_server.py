"""SafeRun as an MCP server, so that an AI agent can act through it.

A thin client of the HTTP API: keys, approval rules and rate limits are enforced there, once.
It runs on the agent's machine and talks over stdin/stdout, so never print() here.
"""

import os
from collections.abc import Mapping
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx2
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

# Letters, digits and . _ : - only. A slash or ".." would change which URL gets called.
Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")]
RunId = Annotated[Id, Field(description="One name for the whole task, e.g. order-1042")]
StepId = Annotated[
    Id,
    Field(description="One name per real action. Repeating an action? Use the SAME step_id."),
]

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

INSTRUCTIONS = """Perform real-world actions safely.
Give every action a run_id and a step_id. If you are unsure whether an action happened, call the
same tool again with the SAME run_id, step_id and values: it will not happen twice. A new step_id
means a new action. Some actions wait for a person; you cannot approve them."""

NEXT_STEP = {
    "succeeded": "Done. Do not repeat it under a new step_id.",
    "failed": "It did not happen. Calling again with the same ids and values retries it safely.",
    "rejected": "A person refused it or the run was undone. Do not retry; tell the user.",
    "awaiting_approval": "A person must approve it. Do not send it again under a new step_id. "
    "Tell the user, then check later with get_action.",
    "pending": "Still running. Check with get_action; do not use a new step_id.",
    "unknown": "It may or may not have happened. Wait, then call again with the same run_id and "
    "step_id, or use get_action. Never use a new step_id.",
}

CHANGES_THINGS = ToolAnnotations(destructive_hint=True, idempotent_hint=True)


def load_settings(env: Mapping[str, str]) -> tuple[str, str]:
    url = env.get("SAFERUN_URL", "http://127.0.0.1:8000").rstrip("/")
    key = env.get("SAFERUN_API_KEY", "").strip()
    if not key:
        raise ValueError("set SAFERUN_API_KEY to an agent key")
    parts = urlsplit(url)
    if parts.scheme != "https" and parts.hostname not in LOCAL_HOSTS:
        raise ValueError("SAFERUN_URL must use https, or the key would travel unprotected")
    return url, key


def build_server(http: httpx2.AsyncClient) -> MCPServer:
    server = MCPServer("saferun", instructions=INSTRUCTIONS)

    async def ask(method: str, path: str, json: dict | None = None, *, repeat: str) -> Any:
        """Call SafeRun. Every failure says whether the action may have happened."""
        unsure = f"No clear answer from SafeRun, so it may have happened. {repeat}"
        try:
            response = await http.request(method, path, json=json)
        except (httpx2.ConnectError, httpx2.ConnectTimeout) as exc:
            raise ToolError(
                f"SafeRun cannot be reached, so nothing was sent. Try later. {repeat}"
            ) from exc
        except httpx2.HTTPError as exc:
            raise ToolError(unsure) from exc

        code = response.status_code
        if code >= 500:
            raise ToolError(unsure)
        if code in (401, 403):
            raise ToolError("SafeRun refused the API key. Ask whoever set up this connection.")
        if code == 429:
            seconds = response.headers.get("Retry-After", "60")
            raise ToolError(f"Too many requests. Wait {seconds} seconds. {repeat}")
        if code >= 400:
            raise ToolError(f"SafeRun refused the request ({code}): {response.json()['detail']}")
        return response.json()

    async def act(run_id: str, step_id: str, tool: str, args: dict) -> dict[str, Any]:
        body = {"run_id": run_id, "step_id": step_id, "tool": tool, "args": args}
        outcome = await ask(
            "POST",
            "/actions",
            body,
            repeat="Call again with the same run_id and step_id; that is safe.",
        )
        return {**outcome, "next_step": NEXT_STEP[outcome["status"]]}

    @server.tool(annotations=CHANGES_THINGS)
    async def charge_payment(
        run_id: RunId,
        step_id: StepId,
        customer_id: str,
        amount_minor: Annotated[
            int,
            Field(
                strict=True,
                gt=0,
                description="Whole number of the smallest unit: 5000 means 50.00",
            ),
        ],
        currency: Annotated[str, Field(description="Three capital letters, e.g. AED")],
    ) -> dict[str, Any]:
        """Charge a customer (a demo tool; no real money moves)."""
        args = {"customer_id": customer_id, "amount_minor": amount_minor, "currency": currency}
        return await act(run_id, step_id, "payment", args)

    @server.tool(annotations=CHANGES_THINGS)
    async def reserve_item(
        run_id: RunId,
        step_id: StepId,
        item_id: str,
        quantity: Annotated[int, Field(strict=True, gt=0)],
    ) -> dict[str, Any]:
        """Reserve stock or a room (a demo tool)."""
        args = {"item_id": item_id, "quantity": quantity}
        return await act(run_id, step_id, "reservation", args)

    @server.tool(annotations=CHANGES_THINGS)
    async def send_email(
        run_id: RunId, step_id: StepId, to: str, subject: str, body: str
    ) -> dict[str, Any]:
        """Send an email (a demo tool). It cannot be unsent."""
        return await act(run_id, step_id, "email", {"to": to, "subject": subject, "body": body})

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    async def get_action(action_id: Id) -> dict[str, Any]:
        """Check what happened to an action."""
        outcome = await ask("GET", f"/actions/{action_id}", repeat="Reading again is safe.")
        return {**outcome, "next_step": NEXT_STEP[outcome["status"]]}

    @server.tool(annotations=CHANGES_THINGS)
    async def undo_run(run_id: RunId) -> dict[str, Any]:
        """Reverse your finished actions in a run, newest first, and close the run."""
        return await ask("POST", f"/runs/{run_id}/undo", repeat="Calling undo_run again is safe.")

    return server


def main() -> None:
    try:
        url, key = load_settings(os.environ)
    except ValueError as exc:
        raise SystemExit(f"saferun MCP: {exc}") from exc
    # Longer than a slow tool, and long enough for a sleeping free server to wake.
    http = httpx2.AsyncClient(base_url=url, headers={"X-API-Key": key}, timeout=90)
    build_server(http).run("stdio")


if __name__ == "__main__":
    main()
