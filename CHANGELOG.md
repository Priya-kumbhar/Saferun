# Changelog

## 0.8.0 (Phase 8, 2027-01-01)
- Alembic migrations; databases made by earlier versions are adopted with their data.
- **Fixed:** SQLite returned `database is locked` under load; it now uses write-ahead logging and
  waits up to 30 seconds.
- `scenarios/load_test.py`, a benchmark report and a Docker job in CI.
- Models are told which operations are allowed; `eval_assistant` has `--pause`.

## 0.7.0 (Phase 7, 2027-01-01)
- Groq and Gemini support through `GROQ_API_KEY` and `GEMINI_API_KEY`, one falling back to the
  other. Blank `.env` values use defaults. PostgreSQL works through connection poolers.
- Every change to a run is recorded in an `events` table, in the same transaction.
- `/dashboard`, `GET /runs` and `GET /runs/{run_id}/timeline`; agents see only their own.
- `POST /demo/sample-run` makes an example to look at.
- OpenTelemetry spans for requests, tool calls and undo, without arguments or results.

## 0.6.0 (Phase 6, 2027-01-01)
- `POST /runs/{run_id}/plan` explains a run and proposes recover, retry or undo steps.
- `POST /plans/{id}/approve` or `/reject`, approver only; a plan runs once, and not if the run
  changed after it was drafted.
- Optional language model through any OpenAI-style endpoint; built-in rules otherwise.
- `scenarios/eval_assistant.py` scores a planner on 13 situations.

## 0.5.0 (Phase 5, 2027-01-01)
- MCP server (`saferun-mcp`) over stdio with `charge_payment`, `reserve_item`, `send_email`,
  `get_action` and `undo_run`. It calls the HTTP API, so the same rules apply.
- Errors tell the agent whether the action may have happened. Plain `http` is refused for
  remote servers.
- **Fixed:** recovery running during a slow call could leave a performed action marked `failed`.
  It is now marked `unknown` and reconciled.

## 0.4.0 (Phase 4, 2027-01-01)
- `POST /runs/{run_id}/undo` reverses finished steps newest first; safe to call again.
- New fake `reservation` tool; payments are undone by refund; email cannot be undone.
- An undone run is closed: later steps, retries and approvals in it do not run.
- Recovery also settles interrupted undos; `/recover` replies include `undos`.
- Actions report `undo_status` and `undo_error`. Older databases upgrade automatically.

## 0.3.0 (Phase 3, 2027-01-01)
- **Breaking:** all `/actions`, `/recover` and `/demo/faults` calls need an `X-API-Key` header.
- Approval policy: amount limit and optional risk levels; `awaiting_approval` and `rejected` states.
- `POST /actions/{id}/approve` and `/reject` for approver keys only.
- Agents see only their own actions; per-client rate limit; refuses to start without keys
  unless it is a demo.
- Older databases gain the new columns automatically.

## 0.2.0 (Phase 2, 2027-01-01)
- Recovery of stuck `pending` and `unknown` actions, on a timer and through `POST /recover`.
- Safe retry of actions that certainly did not happen (3 attempts); behaviour change from 0.1.0,
  where `failed` was only replayed.
- Tools now receive an idempotency key and may offer `lookup`.
- Fake providers keep their records in the database; new `hang_*` faults for crash practice.
- Databases from 0.1.0 gain the `attempts` column automatically.

## 0.1.0 (Phase 1, 2027-01-01)
- Action ledger with idempotent execution (SQLite and PostgreSQL).
- Fake payment and email tools with fault injection.
- REST API, demo home page, scenario runner, CI workflow.
