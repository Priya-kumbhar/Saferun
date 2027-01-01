# SafeRun design

## Intent
AI agents call real tools (payments, email, record changes). Retries can repeat an action and
crashes can leave work half done. SafeRun sits between the agent and its tools so that each action
is recorded, is not repeated by a retry, and its outcome is never guessed.

Audience: developers putting agents into production, and recruiters reviewing this project.

## Goals
- A repeated request for the same run and step does not run the tool again.
- The intent to act is saved **before** the tool is called.
- A timeout is recorded as `unknown`, not as success or failure.
- Later phases add recovery, approvals, undo, an MCP proxy and an agent.

## Non-goals
- No "exactly once" promise for every tool. Without help from the target system this is impossible.
- No real payments or real email. Tools are fakes that record what they did.

## Approaches considered
| Approach | Trade-off | Decision |
|---|---|---|
| Own ledger in a SQL database | Small, every line is explainable, less resilient than a workflow engine | **Chosen** |
| Temporal from day one | Very robust, but hides the mechanics and needs a server to host | Revisit in Phase 8 |
| In-memory dictionary | Trivial, loses everything on restart | Rejected |

## Core rules (Phase 1)
Key = SHA-256 of (`run_id`, `step_id`). The tool name and arguments are stored beside it.

| Existing record for the key | What SafeRun does |
|---|---|
| none | save `pending`, call the tool, save the outcome |
| same tool and arguments | return the stored outcome with `replayed: true`; do not call the tool |
| different tool or arguments | reject (HTTP 409) |

| What the tool did | Saved status |
|---|---|
| returned normally | `succeeded` |
| raised `ToolError` (refused before doing anything) | `failed` |
| raised anything else (timeout, crash) | `unknown` |

A `unique` constraint on the key means two simultaneous requests cannot both insert.

## Known limits after Phase 1
- A server crash during a call leaves the record `pending` for ever (fixed in Phase 2).
- `unknown` records are not yet checked against the target system (Phase 2).
- No login or rate limit (Phase 3). The public demo must never receive real data.
- The fake outside world lives in memory and resets on restart.
