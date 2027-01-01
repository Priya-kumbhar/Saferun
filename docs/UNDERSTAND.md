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

## Interview questions
**Is this exactly-once?** No. SafeRun does not repeat a call for a recorded key, but after a lost
response it cannot know the outcome without asking the target system (Phase 2).

**What if the server dies after charging?** The row stays `pending`, so retries are blocked. Phase 2
finds stale rows and reconciles them.

**What if the agent uses a new step id for the same intent?** SafeRun treats it as a new action.
The agent must keep step ids stable; this is a real limit.

**Why not a lock in Python?** It only protects one process. The database protects all of them.

**Why no transaction around the tool call?** A rollback cannot take back a payment.
