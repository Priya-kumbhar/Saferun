# API

Interactive version: `/docs` on a running server.

## Authentication
Send `X-API-Key: <key>`. In `/docs`, press **Authorize**.

| Role | May call |
|---|---|
| `agent` | `POST /actions`, read and undo its own actions, `/demo/faults` |
| `approver` | read all actions, `approve`, `reject`, undo any run, `POST /recover`, `/demo/faults` |

No key needed: `/`, `/health`, `/docs`, and `/demo/world` in demo mode.
Demo keys (demo mode with no configured keys): `demo-agent-key`, `demo-approver-key`.

## POST /runs/{run_id}/undo
Reverses the run's finished steps, newest first, and closes the run. No body. Call it again after
fixing whatever blocked it. An agent key affects only its own actions; 404 if it has none there.

```json
{"run_id": "r1", "status": "incomplete",
 "undone": [{"action_id": "...", "step_id": "charge", "tool": "payment"}],
 "cannot_undo": [{"action_id": "...", "step_id": "mail", "tool": "email"}],
 "blocked_by": null}
```
`status` is `undone` only if nothing is left over. `blocked_by` gives the step and reason where
the walk stopped. Tools: `payment` (refunded), `reservation` with `item_id` and `quantity`
(released), `email` (cannot be undone). Fault injection also accepts `refund` and `release`.

## Runs and history
| Endpoint | Purpose |
|---|---|
| `GET /dashboard` | Web page; enter a key to view runs |
| `GET /runs` | Latest 50 runs with counts per status |
| `GET /runs/{run_id}/timeline` | Actions and events of one run |
| `POST /demo/sample-run` | Demo only: create an example run |

An agent key sees only its own actions and events. Plan events are visible to approvers.

Settings: `SAFERUN_TRACE_CONSOLE=true` prints spans; `OTEL_EXPORTER_OTLP_ENDPOINT` sends them.

## Recovery plans (approver key only)
| Endpoint | Purpose |
|---|---|
| `POST /runs/{run_id}/plan` | Draft an explanation and steps; changes nothing |
| `GET /plans/{plan_id}` | Read a plan |
| `POST /plans/{plan_id}/approve` | Run it once; 409 if decided or out of date |
| `POST /plans/{plan_id}/reject` | Discard it |

Steps are `recover`, `retry` (with `step_id`) or `undo_run`. `status` is `proposed`, `executing`,
`executed`, `failed` (stopped at the first problem, see `results`), `rejected` or `stale`.
`source` is `rules` or the model's name.

Model settings (all optional): `GROQ_API_KEY`, `GEMINI_API_KEY`, `SAFERUN_LLM_PROVIDER` (`groq` or
`gemini`, asked first), `GROQ_MODEL`, `GEMINI_MODEL`. Or a custom endpoint with
`SAFERUN_LLM_URL`, `SAFERUN_LLM_MODEL`, `SAFERUN_LLM_API_KEY`.

## POST /actions
```json
{"run_id": "run-1", "step_id": "step-1", "tool": "payment",
 "args": {"customer_id": "c1", "amount_minor": 5000, "currency": "AED"}}
```
Tools:
- `payment`: `customer_id`, `amount_minor` (whole number above 0), `currency` (3 capital letters)
- `email`: `to`, `subject`, `body` (up to 2000 characters)

Response:
```json
{"action_id": "...", "run_id": "run-1", "step_id": "step-1", "tool": "payment",
 "status": "succeeded", "result": {"charge_id": "ch_..."}, "error": null, "replayed": false,
 "attempts": 1}
```

| Code | Meaning |
|---|---|
| 200 | `succeeded` or `failed`; read `status`. Resending a `failed` request retries it (3 attempts at most) |
| 202 | `awaiting_approval`, `pending` or `unknown`; **do not** send it again under a new `step_id` |
| 401 / 403 | missing or wrong key / role not allowed |
| 429 | rate limit; wait `Retry-After` seconds |
| 404 | unknown tool |
| 409 | this run and step were used for a different request |
| 422 | invalid input |

## Other endpoints
| Endpoint | Purpose |
|---|---|
| `GET /` | Home page |
| `GET /health` | Health check |
| `POST /recover` | Check old `pending` and `unknown` actions; returns `examined`, `succeeded`, `failed`, `unknown` |
| `GET /actions?status=awaiting_approval` | Latest 50 actions, optionally by status |
| `POST /actions/{action_id}/approve` | Run a held action (409 if already decided) |
| `POST /actions/{action_id}/reject` | Refuse it; optional body `{"note": "..."}` |
| `GET /actions/{action_id}` | One action |
| `POST /demo/faults` | `{"tool":"payment","mode":"after_effect"}`, `before_effect`, `hang_before_effect` or `hang_after_effect` (30 s); affects the next call |
| `GET /demo/world` | What the fake outside world did (stored in the database) |

## Settings
| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | local SQLite file | Where the ledger is stored |
| `SAFERUN_DEMO` | `true` | Enables the `/demo` endpoints and, with no keys set, the demo keys |
| `SAFERUN_API_KEYS` | none | `name:role:key,...`; required when demo is `false` |
| `SAFERUN_RATE_LIMIT` | `60` | Requests per minute per client name; `0` turns it off |
| `SAFERUN_APPROVAL_LIMIT` | `50000` | Amounts above this (smallest unit) need approval |
| `SAFERUN_APPROVAL_RISKS` | none | e.g. `irreversible`, to hold every email |
| `SAFERUN_STALE_AFTER` | `30` | Age in seconds before an unfinished action is checked |
| `SAFERUN_RECOVERY_INTERVAL` | `10` | Seconds between background checks; `0` turns them off |

Set the age limit well above the slowest normal tool call.
