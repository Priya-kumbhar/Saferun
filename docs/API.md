# API

Interactive version: `/docs` on a running server.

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
| 202 | `pending` or `unknown`; **do not** send it again under a new `step_id` |
| 404 | unknown tool |
| 409 | this run and step were used for a different request |
| 422 | invalid input |

## Other endpoints
| Endpoint | Purpose |
|---|---|
| `GET /` | Home page |
| `GET /health` | Health check |
| `POST /recover` | Check old `pending` and `unknown` actions; returns `examined`, `succeeded`, `failed`, `unknown` |
| `GET /actions` | Latest 50 actions |
| `GET /actions/{action_id}` | One action |
| `POST /demo/faults` | `{"tool":"payment","mode":"after_effect"}`, `before_effect`, `hang_before_effect` or `hang_after_effect` (30 s); affects the next call |
| `GET /demo/world` | What the fake outside world did (stored in the database) |

## Settings
| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | local SQLite file | Where the ledger is stored |
| `SAFERUN_DEMO` | `true` | Enables the `/demo` endpoints |
| `SAFERUN_STALE_AFTER` | `30` | Age in seconds before an unfinished action is checked |
| `SAFERUN_RECOVERY_INTERVAL` | `10` | Seconds between background checks; `0` turns them off |

Set the age limit well above the slowest normal tool call.
