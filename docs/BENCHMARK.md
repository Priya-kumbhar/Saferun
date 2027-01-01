# Benchmark report

Measured on 1 January 2027 on the development laptop (Windows 11), one server process, fake tools.
Client and server ran on the same machine. Your numbers will differ.

## 1. Safety under load
1000 new payments plus 100 repeats sent at the same moment as the original.

| Setup | Concurrency | Errors | Duplicate charges | Requests/s | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|---|---|---|
| SQLite, before the fix | 20 | 0 | 0 | 10.6 | 1483 | 4528 | 7052 |
| SQLite, before the fix | 100 | **3** | 0 | 12.1 | 8180 | 13258 | 16832 |
| SQLite, after | 20 | 0 | 0 | 30.1 | 314 | 2580 | 6153 |
| SQLite, after | 100 | 0 | 0 | 28.5 | 3061 | 5900 | 8576 |
| PostgreSQL, local | 20 | 0 | 0 | 37.8 | 522 | 1089 | 1586 |
| PostgreSQL, local | 100 | 0 | 0 | 39.3 | 2385 | 3835 | 4905 |

**What the load test found:** at 100 concurrent requests SQLite returned `database is locked`.
Write-ahead logging and a 30 second wait fixed it and roughly tripled throughput.

Throughput stays flat as concurrency rises, so extra requests only wait longer. One process on
this laptop does about 30 to 40 actions a second.

## 2. Distance to the database
A small run against Neon in Oregon (`us-west-2`) from the laptop, 50 payments, concurrency 10:

| Round trip | One payment alone | Requests/s | Client timeouts (60 s) | Duplicate charges |
|---|---|---|---|---|
| about 600 ms | 15 to 20 s | 0.3 | 3 of 55 | 0 |

One payment runs 14 SQL statements, plus transaction and connection checks. With a long round
trip that dominates everything. **Put the app in the same region as the database.** The hosted
setup has not been measured yet.

Possible improvements, not done: fewer transactions per action, and removing the lock that the
fake provider holds while it talks to the database.

## 3. Recovery planners
13 labelled situations ([scenarios/eval_assistant.py](../scenarios/eval_assistant.py)):

| Planner | Usable and allowed | Sensible |
|---|---|---|
| `openai/gpt-oss-20b` (Groq), first prompt | 8 | 7 |
| `gemini-3.5-flash-lite`, first prompt | 7 | 7 |
| Both, after telling them the allowed operations | 13 | 13 |
| Built-in rules | 13 | 13 |

Read with care: the prompt was improved using these same 13 cases, and the cases were written with
the rules. This shows the models can follow the task, not that they beat the rules. Some of the
first run's Groq failures were HTTP errors, probably rate limits.

## Reproduce
Start the server with the rate limit off:
```powershell
$env:SAFERUN_RATE_LIMIT = "0"; uv run uvicorn saferun.main:app --port 8000 --log-level warning
```
In a second window:
```powershell
uv run python -m scenarios.load_test --requests 1000 --concurrency 20
```
```powershell
uv run --env-file .env python -m scenarios.eval_assistant --pause 8
```
