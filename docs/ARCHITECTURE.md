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
| `service.py` | Idempotency, status transitions |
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
| `result`, `error` | What came back |
| `created_at`, `updated_at` | Timestamps |

## States
```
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
Done: input validation and length limits, database access through an ORM (no string-built SQL),
secrets only in environment variables, non-root container user.

Not done yet (Phase 3): login, rate limiting, per-user separation. Anyone who can reach the server
can create and read actions and inject demo faults. Host it only with fake tools and no real data.
Set `SAFERUN_DEMO=false` to remove the `/demo` endpoints.

## Known limits
See [DESIGN.md](DESIGN.md#known-limits-after-phase-1).
