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

## Setup and run

### What you need
| Requirement | Why | Get it |
|---|---|---|
| Git | Download the code | https://git-scm.com/downloads |
| uv | Installs Python 3.12 and every package | Step 1 |
| About 500 MB of disk space | Python and packages | |

You do **not** need to install Python, a database server, Docker or any paid service. API keys are
optional. The commands are for Windows PowerShell. On macOS or Linux, step 1 differs, and you use
`cp` instead of `Copy-Item` and `curl` instead of `Invoke-RestMethod`.

### 1. Install uv
Windows:
```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```
macOS or Linux:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```
Close the terminal, open a new one, and check:
```powershell
uv --version
```

### 2. Download the project
```powershell
git clone https://github.com/Priya-kumbhar/Saferun.git
```
```powershell
cd Saferun
```

### 3. Install the packages
Creates a `.venv` folder with everything inside it:
```powershell
uv sync
```

### 4. Start the server
```powershell
uv run uvicorn saferun.main:app --port 8000
```
Keep this window open. With no settings, SafeRun runs in demo mode, stores data in a local
`saferun.db` file and uses fake payment and email tools. Stop it with `Ctrl+C`.

| Open | What you get |
|---|---|
| http://127.0.0.1:8000 | Start page |
| http://127.0.0.1:8000/dashboard | Run history. Enter the key `demo-agent-key`, then create a sample run |
| http://127.0.0.1:8000/docs | Try every endpoint in the browser |

### 5. See a duplicate get blocked
In a second PowerShell window, send the same payment twice:
```powershell
$body = '{"run_id":"my-run-1","step_id":"charge","tool":"payment","args":{"customer_id":"c1","amount_minor":1000,"currency":"AED"}}'
```
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/actions -Headers @{"X-API-Key"="demo-agent-key"} -ContentType application/json -Body $body
```
Run that last command again. The first reply shows `replayed : False`, the second `replayed : True`:
the customer was charged once.

### 6. Run the tests
```powershell
uv run pytest
```
Expected: `179 passed`. It takes a few minutes. No server or API key is needed.

### 7. Optional: your own settings
Copy the example file, then edit `.env`. Blank values mean "use the default".
```powershell
Copy-Item .env.example .env
```
```powershell
uv run uvicorn saferun.main:app --port 8000 --env-file .env
```
| Setting | Purpose |
|---|---|
| `GROQ_API_KEY`, `GEMINI_API_KEY` | Let a language model draft recovery plans (free tiers: [Groq](https://console.groq.com/keys), [Gemini](https://aistudio.google.com/apikey)) |
| `DATABASE_URL` | Use PostgreSQL, such as [Neon](docs/DEPLOYMENT.md). Keep it blank on your computer if the database is far away |
| `SAFERUN_DEMO`, `SAFERUN_API_KEYS` | Turn off demo mode and use private keys |
| `SAFERUN_APPROVAL_LIMIT` | Payments above this, in the smallest unit, wait for a person (default 50000) |

Never commit `.env`. Git already ignores it.

### Other commands
| Task | Command |
|---|---|
| Duplicate-charge simulation | `uv run python -m scenarios.run_scenarios` |
| Undo simulation | `uv run python -m scenarios.run_scenarios --undo` |
| Score the recovery planners | `uv run --env-file .env python -m scenarios.eval_assistant --pause 8` |
| Load test (see [how](docs/PHASE_8_CHECK.md#3-load-test)) | `uv run python -m scenarios.load_test` |
| Connect an AI agent ([guide](docs/PHASE_5_CHECK.md#3-connect-an-agent)) | `uv run saferun-mcp` |
| Check code style | `uv run ruff check .` |

### Problems
| Problem | Fix |
|---|---|
| `uv` is not recognized | Open a new terminal after step 1 |
| Port 8000 is already in use | Use `--port 8001` and change the addresses |
| `401` reply | Add the `X-API-Key` header |
| `429` reply | Rate limit reached (60 a minute); wait, or set `SAFERUN_RATE_LIMIT` |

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

## Resume bullet points

Written as "accomplished X, measured by Y, by doing Z". All numbers come from tests and
simulations with fake tools on one laptop, not from real users, so keep the words "simulated" and
"load test". Only use them for work you can explain.

- Eliminated duplicate charges (**178 to 0** across 1,000 simulated payments with lost responses)
  by building an idempotency ledger and crash recovery in **Python, FastAPI, SQLAlchemy and
  PostgreSQL**.
- Cut charges and reservations left behind by failed agent runs from **387 to 0** (288 failures in
  1,000 simulated runs) by designing saga-style undo, human approval for risky actions, and an
  **MCP server** that connects AI agents.
- Roughly tripled SQLite throughput (**10.6 to 30.1 requests/s**) and removed lock errors found by
  load testing, by enabling write-ahead logging; verified the system with **179 automated tests and
  97% coverage**.

Sources: [Testing](docs/TESTING.md) and [Benchmark](docs/BENCHMARK.md).
