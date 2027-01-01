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
| Outcomes reported `unknown` | 0 | 178 |
| Customers charged | 1000 | 940 |

The trade-off is real: SafeRun does not retry refusals under the same step, and reports lost
responses as `unknown` until Phase 2 can check them. These are simulations with fake tools.

Reproduce: `uv run python -m scenarios.run_scenarios`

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

## Status

Phase 1 of 8 is complete. See the [roadmap](docs/ROADMAP.md). There is no login or rate limit yet,
tools are fake, and this is not ready to guard real payments.

## Documents

| Document | For |
|---|---|
| [Understand this project](docs/UNDERSTAND.md) | Learning it from zero, and interview questions |
| [Architecture](docs/ARCHITECTURE.md) | Parts, data model, decisions, security |
| [API](docs/API.md) | Endpoints and status codes |
| [Testing](docs/TESTING.md) | Every test case, test scenarios and XYZ numbers |
| [Check Phase 1](docs/PHASE_1_CHECK.md) | Verifying the output yourself |
| [Deployment](docs/DEPLOYMENT.md) | Free hosting and alternatives |
| [Design](docs/DESIGN.md) and [Roadmap](docs/ROADMAP.md) | Intent and plan |
| [Changelog](CHANGELOG.md) | What changed |
