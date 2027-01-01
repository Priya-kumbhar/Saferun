# Architecture

## Parts
```
agent / browser
      |  HTTP
   api.py        translates requests and errors
      |
  service.py     the safety rules
    /      \
models.py   tools.py
 ledger      fake payment + email
(database)   ("the outside world")
```

| File | Responsibility |
|---|---|
| `main.py` | Reads environment variables, creates the app |
| `api.py` | Routes, request validation, status codes, home page |
| `service.py` | Idempotency, status transitions, approvals, undo |
| `policy.py` | Which actions need a person |
| `security.py` | API keys, roles, rate limit |
| `mcp_server.py` | MCP tools for agents; a client of the HTTP API |
| `assistant.py` | Recovery plans: rules, optional model, checks, approval |
| `history.py` | Writes and formats run events |
| `tracing.py` | OpenTelemetry spans and exporters |
| `static/` | The dashboard page, script and style |
| `db.py`, `migrations/` | Connection and Alembic schema versions |
| `models.py` | The `actions` table |
| `db.py` | Engine setup, URL normalisation |
| `tools.py` | Tool contract (`run`, `lookup`), fake providers, fault injection |
| `scenarios/run_scenarios.py` | Measurements |

## One request
1. Validate tool name and arguments. Invalid requests are not recorded.
2. Insert a `pending` row and commit.
3. If the insert violates the unique key: 409 if the request differs; retry if the stored state
   is `failed` and attempts remain; otherwise return the stored row.
4. Otherwise call the tool outside any database transaction.
5. Commit the outcome.

The tool is called outside a transaction on purpose: a transaction cannot undo a payment, and
holding one open during a slow call blocks the database.

## Data model: `actions`
| Column | Meaning |
|---|---|
| `id` | Public identifier |
| `idempotency_key` (unique) | SHA-256 of run and step |
| `request_hash` | SHA-256 of tool and validated arguments |
| `run_id`, `step_id`, `tool`, `args` | What was asked |
| `status` | `pending`, `succeeded`, `failed`, `unknown` |
| `attempts` | How many times the tool was started for this action |
| `client` | Which key name asked |
| `approval_reason`, `decided_by`, `decision_note` | Why it was held and who decided |
| `started_seq` | Order in which tools were started |
| `undo_status`, `undo_result`, `undo_error` | The reversal: `pending`, `done`, `failed` or `unknown` |

Two small tables support undo: `starts` (the ordering counter) and `closed_runs`.
| `result`, `error` | What came back |
| `created_at`, `updated_at` | Timestamps |

## States
```
awaiting_approval --approve--> pending          awaiting_approval --reject--> rejected (final)

            +--> succeeded  (final)
pending ----+--> failed ----(same request again, attempts < 3)----> pending
            +--> unknown --(recovery asks the tool)--> succeeded / failed
```

## Recovery
A background task in `api.py` calls `ActionService.recover` every few seconds (also available as
`POST /recover`). Updates are compare-and-set: a row changes only if its status and attempt number
are still what recovery read, so several servers can run it safely.

The `effects` table is the fake providers' own storage. It is separate from the ledger on purpose:
SafeRun only reaches it through the tool, as it would a real payment company.

## Decisions
- **The database enforces uniqueness**, not Python. It still works with several server processes.
- **Money is an integer** of the smallest unit, to avoid rounding errors.
- **Unknown is a first-class state.** Calling it failure invites a duplicate.
- **Tables are created at start-up**, and the one column added in Phase 2 is added to old
  databases. A migration tool arrives in Phase 8.

## Security (current state)
| Threat | Defence |
|---|---|
| Anonymous use | API key required; server will not start without keys outside demo mode |
| Agent approves its own request | separate roles |
| Agent reads another's results | actions are filtered by owner; reusing ids gives 409 |
| Key comparison leaks timing | hashed, constant-time comparison |
| Flooding | per-client rate limit (one process) |
| SQL injection, oversized input | ORM queries, length limits |

Not defended: splitting payments under the limit, guessing weak keys, theft of a key, a database
administrator editing rows. Demo mode is intentionally open; use fake tools and no real data there.

## Known limits
See [DESIGN.md](DESIGN.md#known-limits-after-phase-1).

## Agents (Phase 5)

    AI agent --MCP over stdio--> saferun-mcp --HTTPS + agent key--> SafeRun API --> tools

## Assistant (Phase 6)

    run facts --> model or rules --> checked plan (table `plans`) --approver--> recover/retry/undo

## History and tracing (Phase 7)

    every change --same transaction--> events table --/runs/{id}/timeline--> dashboard
    each request --spans--> console or OpenTelemetry collector
