# SafeRun

A safety layer that stops AI agents from repeating real-world actions.

An agent asks to charge a customer. The response is lost. The agent tries again, and the customer
is charged twice. SafeRun records every action before it runs and refuses to run it a second time.

**Live demo:** _add your URL here after following [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)_

## Measured result

1000 simulated payments, 178 lost responses, 60 refusals, up to 3 attempts each (seed 42):

| | Naive retry | SafeRun |
|---|---|---|
| Duplicate charges | 178 | **0** |
| Customers charged | 1000 | 1000 |
| Outcomes `unknown` during the run | 0 | 178 |
| Still `unknown` after recovery | not tracked | 0 |

These are simulations with fake tools. Recovery settles every case here because the fake payment
provider can be asked what happened. A tool that cannot be asked stays `unknown`. A client that
sends its own idempotency key to such a provider would also avoid duplicates for that one tool.

Reproduce: `uv run python -m scenarios.run_scenarios`

**Undo** (1000 simulated runs of reserve, charge, email; 288 failed partway):

| Charges and reservations left behind by failed runs | Without undo | With SafeRun |
|---|---|---|
| | 387 | **0** |

Reproduce: `uv run python -m scenarios.run_scenarios --undo`

## Quick start

Needs [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
```

```powershell
uv run uvicorn saferun.main:app --reload
```

Open http://127.0.0.1:8000

## How it works

1. Build a key from `run_id` + `step_id`.
2. Save the intent as `pending`. A unique database constraint lets only one request win.
3. Call the tool.
4. Save `succeeded`, `failed` (certainly nothing happened) or `unknown` (cannot tell).
5. A recovery job asks the tool about unfinished actions. Only `failed` ones may run again.
6. Risky actions (by default, payments above 500.00) wait until a person with an approver key
   decides. The agent's key cannot approve.
7. A run that fails halfway can be undone: finished steps are reversed, newest first.
8. AI agents connect through MCP (`uv run saferun-mcp`) with tools to act, check and undo, and
   none to approve. See [connecting an agent](docs/PHASE_5_CHECK.md#3-connect-an-agent).
9. An assistant explains a run and proposes recover, retry or undo. Code checks the proposal and
   only a person can run it. A language model is optional.
10. A dashboard at `/dashboard` shows each run's history, including blocked duplicates, and
    requests are traced with OpenTelemetry.

## Status

All 8 phases are built. A public live demo has not been deployed yet. See the [roadmap](docs/ROADMAP.md). Tools are fake, and this is not
ready to guard real payments.

## Documents

| Document | For |
|---|---|
| [Understand this project](docs/UNDERSTAND.md) | Learning it from zero, and interview questions |
| [Architecture](docs/ARCHITECTURE.md) | Parts, data model, decisions, security |
| [API](docs/API.md) | Endpoints and status codes |
| [Testing](docs/TESTING.md) | Every test case, test scenarios and XYZ numbers |
| [Benchmark](docs/BENCHMARK.md) | Load test, database distance, model evaluation |
| [Check Phase 8](docs/PHASE_8_CHECK.md), [7](docs/PHASE_7_CHECK.md), [6](docs/PHASE_6_CHECK.md), [5](docs/PHASE_5_CHECK.md), [4](docs/PHASE_4_CHECK.md), [3](docs/PHASE_3_CHECK.md), [2](docs/PHASE_2_CHECK.md), [1](docs/PHASE_1_CHECK.md) | Verifying the output yourself |
| [Deployment](docs/DEPLOYMENT.md) | Free hosting and alternatives |
| [Design](docs/DESIGN.md) and [Roadmap](docs/ROADMAP.md) | Intent and plan |
| [Changelog](CHANGELOG.md) | What changed |
