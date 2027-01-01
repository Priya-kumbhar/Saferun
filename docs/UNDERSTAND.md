# Understand SafeRun (start here if you are learning)

## The story
You ask a friend to buy one ice cream. You call to check, and the line cuts off. Did they buy it?
If you say "buy it" again, you might get two. SafeRun is the friend with a notebook: before buying,
they write "order 7: buying". If you ask for order 7 again, they read the notebook and do not buy
a second one. If they dropped their phone and do not know whether the shop took the money, they
say "I am not sure" instead of guessing.

## Words
| Word | Meaning |
|---|---|
| API | The doorway other programs use |
| Endpoint | One door, such as `POST /actions` |
| Side effect | A change in the world: money moved, email sent |
| Idempotent | Doing it twice has the effect of doing it once |
| Idempotency key | The ticket number that identifies "the same request" |
| Ledger | The notebook (a database table) |
| Commit | Save for good |
| Race condition | Two things happen at once and the order changes the result |
| Unique constraint | The database refuses a second row with the same value |
| Fault injection | Breaking things on purpose to test them |

## Read the code in this order (about 45 minutes)
1. `tests/test_service.py`: what the system promises.
2. `src/saferun/service.py`: how `execute` keeps the promises.
3. `models.py`: the notebook's columns.
4. `tools.py`: the fake payment company that can lose its reply.
5. `api.py`: how HTTP reaches the service.
6. `scenarios/run_scenarios.py`: how the numbers are measured.

## Why not just check "did I already do this?" first
Two requests can both check, both see "no", and both charge. That is a race condition. SafeRun
skips the check: it **inserts first**. The database allows only one insert with that key.

## Why save before acting
If you act first and crash before saving, there is no trace, and a retry charges again. If you save
first and crash, you find `pending` and know to investigate.

## Why "unknown"
A timeout means "I did not hear back", not "it did not happen".

## Exercises
1. Charge 50 AED twice with the same ids. Predict the response first.
2. Change the amount and send again. Why 409?
3. Inject `after_effect`, send, send again. Count the charges.
4. Remove `unique=True`, run the tests, read the failures, put it back.
5. Add a third tool, `refund`, test first.

## Phase 2: recovery
Back to the ice cream. The notebook says "order 7: buying" and your friend fainted before writing
more. When they wake up they do not buy again. They **ask the shop**: "Do you have order 7?" The
shop keeps order numbers, so it can answer, and if the same order arrives twice it serves once.

Some shops (like email) keep no order numbers. Then the honest answer stays "I don't know".

| Word | Meaning |
|---|---|
| Reconcile | Compare your notes with what really happened |
| Stale | Unfinished for so long that something is probably wrong |
| Compare-and-set | "Change this only if it still looks as I last saw it" |
| Background job | Work the server does on its own, on a timer |

Read `recover`, `_record` and `_claim_retry` in `service.py`, then
`test_slow_first_call_arriving_after_a_retry_does_not_charge_twice`, the most interesting test:
recovery decides a payment never happened while it is still on its way. The retry charges, the
late original arrives with the same key, and the provider returns the first charge.

## Phase 3: approvals and keys
A child may buy sweets alone but must ask before buying a bicycle. SafeRun is the same: small
payments run, large ones wait for a grown-up. The child cannot sign their own permission slip,
because agents and approvers hold different keys.

| Word | Meaning |
|---|---|
| Authentication | Proving who you are (the key) |
| Authorisation | What you are allowed to do (the role) |
| Separation of duties | The one who asks is not the one who approves |
| Rate limit | A maximum number of requests per minute |
| Fail closed | When unsure or unconfigured, refuse |
| Policy | Written rules that decide what needs approval |

Read `policy.py`, then `_decide` in `service.py`, then `security.py`.

**How could this be cheated?** Send ten payments of 500 instead of one of 5000. Each passes. A
daily total per customer would catch it. Knowing your system's holes is a strength in interviews.

## Phase 4: undo
You build a tower of blocks and the last one will not fit. You take blocks off from the top, not
the bottom. SafeRun does the same: if booking a room works, payment works, and the email fails, it
refunds the payment first and then frees the room.

| Word | Meaning |
|---|---|
| Saga | A chain of steps, each with its own "reverse" step |
| Compensation | The reverse step: refund for charge, release for reservation |
| Irreversible | Cannot be reversed, like a sent email |
| Closed run | A run that was undone and accepts nothing new |

Why not one database transaction? The payment company and the mail server are not inside your
database, so nothing can "roll them back". You have to ask each one to reverse its own work.

**What undo cannot do:** unsend an email, or hide that money moved and came back. That is why
risky actions need approval *before* they run.

Read `undo_run`, then `_compensate` in `service.py`, then `tests/test_undo.py`.

## Phase 5: MCP
MCP is a common plug shape for AI tools, like USB. Any agent that speaks it can plug in SafeRun
without special code. SafeRun's plug offers five buttons: charge, reserve, email, check, undo.
There is no "approve" button, because that belongs to a person.

| Word | Meaning |
|---|---|
| MCP | Model Context Protocol, a standard way for agents to call tools |
| MCP server | A program that offers tools (here `saferun-mcp`) |
| MCP client | The agent app that uses them |
| stdio | The two programs talk through their text input and output |

**The weak point:** the agent chooses `step_id`. If it repeats a charge with a new name, SafeRun
sees a new charge. SafeRun can make retries safe; it cannot read the agent's mind.

**A bug worth telling in interviews:** recovery could look at a payment while it was still in
progress, find nothing and call it `failed`, and then the payment went through. A test that
sometimes failed exposed it. The fix: "I don't know" from the caller beats that early "no".

Read `mcp_server.py`, then `tests/test_mcp.py`.

## Phase 6: the assistant
A junior helper looks at a problem and writes a suggestion on a note. The manager reads it and
says yes or no. The helper cannot do anything alone, and the note can only say "check", "try
again" or "reverse it".

| Word | Meaning |
|---|---|
| LLM | Large language model, the program that reads and writes text |
| Human in the loop | A person decides before anything happens |
| Guardrail | Code that limits what a model's answer can do |
| Prompt injection | Text in the data that tries to give the model orders |
| Evaluation | Scoring answers on known cases instead of trusting them |
| Baseline | A simple method the model must beat (here, the rules) |

**Why have a model at all if rules work?** For three operations, rules are enough, and saying so
is a good answer. The model's possible value is clearer explanations and messier cases. Measure
before claiming it helps.

Read `rules_plan` and `check_plan`, then `approve` in `assistant.py`.

## Phase 7: history, dashboard and traces
A ship keeps a logbook: every event, in order, with who did it. SafeRun keeps one per run. The
dashboard is the page where you read it. A trace is a stopwatch for one request, showing how long
each part took.

| Word | Meaning |
|---|---|
| Event log | A list that is only added to |
| Audit trail | A record of who did what and when |
| Transaction | Changes saved all together or not at all |
| Span, trace | One timed piece of work, and the pieces of one request |
| OpenTelemetry | A common standard for sending traces |
| XSS | Text that a web page wrongly runs as code |
| Content security policy | A rule telling the browser which scripts may run |

**Why not just use log files?** A crash between saving the change and writing the log would leave
them disagreeing. Saving both in one transaction prevents that.

Read `history.py`, then `_change` in `service.py`, then `static/dashboard.js`.

## Phase 8: production polish
When you add a room to a house, you follow a plan that starts from the house as it is. A
**migration** is that plan for a database: each file changes it from one version to the next, so a
database with real data is upgraded instead of rebuilt.

| Word | Meaning |
|---|---|
| Migration | A versioned change to the database structure |
| Load test | Sending many requests at once to find where things break |
| Throughput | Requests handled per second |
| p95 | 95 of 100 requests were at least this fast |
| Latency | Waiting time, often mostly distance |
| Write-ahead log | SQLite mode where readers do not block the writer |

**Two stories for interviews.** The load test showed SQLite failing with `database is locked`
although every unit test passed. And against a database 600 ms away, one payment took 15 seconds,
because it needs many round trips. Put computing next to data.

## Interview questions
**What would you change for a thousand requests a second?** PostgreSQL, fewer transactions per
action, several server processes with the rate limit and fault state moved out of memory, and
recovery run by one worker.

**How do you know the history is complete?** Every status change goes through one function that
records an event only when a row really changed.

**Can the model charge a customer?** No. It can suggest retrying a stored request, code checks
the suggestion, and a person must approve. It cannot change the amount.

**Why does the MCP server not use the database directly?** Then the key checks and approval rules
would have to be written twice, and one copy would fall behind.

**Why newest first?** Later steps often depend on earlier ones: you charge for a room you hold.

**What if the refund's reply is lost?** Same problem as a lost payment reply: mark it `unknown`,
ask the provider, and only then continue.

**Two managers click approve at the same moment?** The update says "change to pending only if
still awaiting approval". The database lets one win; the other gets 409.

**If the provider supports idempotency keys, why do you need SafeRun?** For that one provider a
careful client can manage alone. SafeRun adds one record and one rule set across all tools,
blocks repeats for tools without keys, and recovers after the agent itself has crashed.

**Is this exactly-once?** No. SafeRun does not repeat a call for a recorded key, but after a lost
response it must ask the target system, and some systems cannot be asked.

**What if the server dies after charging?** The row stays `pending`, which blocks retries until
recovery asks the provider and marks it `succeeded` or `failed`.

**What if the agent uses a new step id for the same intent?** SafeRun treats it as a new action.
The agent must keep step ids stable; this is a real limit.

**Why not a lock in Python?** It only protects one process. The database protects all of them.

**Why no transaction around the tool call?** A rollback cannot take back a payment.
