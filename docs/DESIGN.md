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

## Recovery rules (Phase 2)
| Situation | What SafeRun does |
|---|---|
| `failed` and the same request arrives again | run it again, at most 3 attempts in total |
| `pending` older than the age limit (a crash) | check with the tool |
| `unknown` older than the age limit | check with the tool |
| tool has a record of the key | `succeeded` |
| tool has no record of the key | `failed`, so a retry is allowed |
| tool cannot be asked (email) | `unknown`; it is never run again automatically |

A tool may offer `lookup` only if its answer is reliable **and** it ignores a second call with the
same key. This matters because "no record" can simply mean the first call has not arrived yet.

A confirmed success is never overwritten. Older, slower attempts cannot replace newer states.

## Approval and access rules (Phase 3)
| Rule | Reason |
|---|---|
| A held action is recorded as `awaiting_approval` before anything runs | same insert-first safety |
| Only `awaiting_approval` can move to `pending` or `rejected`, once | two clicks cannot run it twice |
| `agent` and `approver` are different keys | an agent must not approve itself |
| Arguments are part of the request hash | an approval cannot be reused for another amount |
| A refused, already approved action may be retried without asking again | it is the same request |
| No keys and not a demo: the server does not start | fail closed |

Approaches for the policy: Open Policy Agent (powerful, another service to run) or plain Python
rules (**chosen**: two rules do not justify a policy server).

## Undo rules (Phase 4)
| Rule | Reason |
|---|---|
| Newest started step first | later steps may depend on earlier ones |
| Stop at an unsettled step or failed undo | keeps that order; call again later |
| A tool with no undo is reported, not blocking | waiting would never end |
| Close the run, then read its steps; check closure just before a tool starts | no step slips between |
| One undo claim per step; the provider ignores repeats | no double refund |
| Order comes from a database counter | clocks can give two steps the same time |
| Agents undo only their own actions | run ids are shared names |

Approaches: undo inside the request (**chosen**: simple, the caller sees the result), a background
workflow queue (survives long undos, much more machinery), or a workflow engine such as Temporal
(powerful, another service to host).

## Agent access rules (Phase 5)
| Rule | Reason |
|---|---|
| The MCP server calls the HTTP API, never the database | one place enforces keys and rules |
| No approve or reject tool | an agent must not approve itself |
| The agent names `run_id` and `step_id` | only it knows whether this is a repeat or a new action |
| Amounts must be whole numbers, not coerced | `50.0` meant as 50.00 must not become 0.50 |
| Every error says whether it may have happened | a wrong "failed" invites a duplicate |
| `https` required except on localhost | the key travels in every request |

Approaches: a server using the database directly (bypasses keys), an MCP endpoint inside the web
app (no install for the user, but needs its own authentication), or a local stdio server that
calls the API (**chosen**).

A later correction to recovery: a call that ends `unknown` replaces a `failed` that recovery
wrote while the call was still running.

## Assistant rules (Phase 6)
| Rule | Reason |
|---|---|
| Three operations only; no approve, reject or new arguments | a wrong model cannot invent actions |
| Code checks each plan against the run | invalid ideas never reach a person as valid |
| Only an approver can run a plan, once | the model never acts |
| A plan for a changed run is refused | the person approved a different situation |
| The model gets step names, tools, statuses and counts only | customer data stays private |
| No model, or a bad answer: plain rules | the feature always works |

Approaches: a model that calls tools itself (no human check), a model that writes free text only
(nothing can be executed safely), or a model that picks from checked operations (**chosen**).

**Prompt injection:** step names come from the agent and reach the model. A hostile name could
steer the explanation or the choice. It cannot add operations, and a person still decides.

## History and tracing rules (Phase 7)
| Rule | Reason |
|---|---|
| An event is written in the same transaction as its change | history cannot disagree with state |
| Events are only added; a change that did not happen writes nothing | trustworthy record |
| No arguments or results in events or spans | customer data stays in one place |
| Agents see only their own events | same rule as for actions |
| The dashboard writes text, never HTML, under a strict content security policy | run ids come from agents |

Approaches: rebuild history from application logs (easy to lose, not transactional), database
triggers (differ between SQLite and PostgreSQL), or an event table written by the code
(**chosen**).

History answers "what happened to this run?" and is kept. Traces answer "where did the time go in
this request?" and are for operating the service.

## Operations rules (Phase 8)
| Rule | Reason |
|---|---|
| The schema changes only through migrations, at startup | every database ends up the same |
| A migration writes out its tables; it does not import the models | old migrations keep their meaning |
| PostgreSQL migrations take a lock | two servers cannot migrate at once |
| A test compares the migrated schema with the models | a forgotten migration fails the build |

Approaches: `create_all` plus hand-written column fixes (what we had; it had already lost an
index), SQL files run by hand (easy to forget), or Alembic at startup (**chosen**).

## Known limits after Phase 8
- One server process; the rate limit and fault injection live in its memory.
- Throughput is about 30 to 40 actions a second on the test laptop.
- No downgrade path: to go back, restore a database backup.
- The tools are fake. Nothing here guards real money yet.

## Known limits after Phase 7 (history)
- Runs created before 0.7.0 have no events.
- Events can be edited by someone with database access; they are not tamper-proof.
- Events are never deleted, so the table grows.
- The dashboard only reads: approve and undo through the API. It does not refresh by itself.
- Error text appears in event details; a real tool could put data in an error message.
- Spans were checked on the console, not against a real collector.

## Known limits after Phase 6 (history)
- The explanation is model-written and can be wrong. Check the facts in `GET /actions`.
- No real model has been scored yet.
- The 13 evaluation cases are small and written by the same hand as the rules.
- `recover` is global: it may also settle other runs.
- A server crash while executing leaves the plan `executing`; draft a new one.
- A public demo with a model key lets any visitor use your quota. Leave the model unset there.

## Known limits after Phase 5 (history)
- **An agent that picks a new `step_id` for a repeat causes a duplicate.** The instructions ask it
  not to; nothing can force it.
- Only the three fake tools. SafeRun does not yet wrap other MCP servers' tools.
- The MCP server runs on the agent's machine. Hosted MCP access is not offered.
- `SAFERUN_STALE_AFTER` should still be longer than the slowest tool call.

## Known limits after Phase 4 (history)
- A refund is not time travel: the customer may already have seen the charge.
- A run stays closed for good. Use a new `run_id`.
- An undo blocked by an unsettled step must be called again; nothing resumes it automatically.
- A step settled as `failed` whose request arrives very late needs another undo call.
- Undo needs no approval, and a failed undo has no attempt limit.

## Known limits after Phase 3 (history)
- **The amount limit can be bypassed** by splitting one payment into many small ones under new
  step ids. Daily totals per customer would be needed.
- One limit for all currencies.
- Approvals never expire.
- Keys are fixed in an environment variable: no rotation screen, expiry or audit of logins.
- The rate limit is per process and does not slow down guessing of wrong keys, so keys must be
  long and random.
- Demo keys are public: on a demo, any visitor can approve.

## Known limits after Phase 2 (history)
- Unresolvable `unknown` actions need a person (Phase 3).
- No login or rate limit (Phase 3). The public demo must never receive real data.
- The recovery job runs only while the server is awake.

## Known limits after Phase 1 (history)
- A server crash during a call leaves the record `pending` for ever (fixed in Phase 2).
- `unknown` records are not yet checked against the target system (Phase 2).
- No login or rate limit (Phase 3). The public demo must never receive real data.
- The fake outside world lives in memory and resets on restart.
