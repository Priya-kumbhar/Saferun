# Testing

```powershell
uv run pytest -v
```

```powershell
uv run pytest --cov=saferun --cov-report=term-missing
```

```powershell
uv run ruff check .
```

To run the same tests on PostgreSQL, set `TEST_DATABASE_URL` to an **empty, disposable** database.
The tests delete the `actions` table. Never point it at your hosted demo database.

## Test cases

Result for all: passed on SQLite and on PostgreSQL (1 January 2027).

### Safety rules (`tests/test_service.py`)
| # | Test (without `test_`) | Given / when | Expected |
|---|---|---|---|
| S1 | successful_action_runs_once_and_is_recorded | new payment | `succeeded`, 1 charge |
| S2 | retry_returns_stored_result_without_running_again | same request twice | `replayed`, 1 charge |
| S3 | different_steps_are_different_actions | two step ids | 2 charges |
| S4 | ids_cannot_collide_by_joining | (`a:b`,`c`) and (`a`,`b:c`) | 2 charges |
| S5 | same_step_with_different_arguments_is_rejected | amount changed | conflict, 1 charge |
| S6 | same_step_with_different_tool_is_rejected | tool changed | conflict, no email |
| S7 | lost_response_is_unknown_and_retry_does_not_charge_again | response lost | `unknown`, 1 charge |
| S8 | refusal_before_effect_is_failed | tool refuses | `failed`, 0 charges |
| S9 | unknown_tool_is_rejected | `launch_rocket` | error |
| S10 | invalid_amount_is_rejected_and_nothing_is_recorded (4 values) | 0, -1, 10.5, "5000" | error, empty ledger |
| S11 | intent_is_saved_before_the_tool_is_called | look inside the tool | record already `pending` |
| S12 | ledger_survives_a_restart | new service, same database | `replayed`, 1 charge |
| S13 | duplicate_arriving_while_first_is_still_running_does_not_run | overlap | `pending`, 1 charge |
| S14 | twenty_simultaneous_requests_charge_once | 20 threads | 1 charge |
| S15 | hosted_database_urls_are_normalised (3 values) | provider URLs | driver added |
| S16 | email_is_also_sent_only_once | same email twice | 1 email |

### API (`tests/test_api.py`)
| # | Test | Expected |
|---|---|---|
| A1 | health | `{"status":"ok"}` |
| A2 | home_page_introduces_the_project | page links to `/docs` |
| A3 | execute_then_replay | second call replayed, 1 charge |
| A4 | conflicting_reuse_returns_409 | 409 |
| A5 | unknown_outcome_returns_202 | 202 `unknown` |
| A6 | unknown_tool_returns_404 | 404 |
| A7 | bad_arguments_return_422 | 422 |
| A8 | empty_or_huge_ids_are_rejected | 422 |
| A9 | actions_can_be_listed_and_fetched | list, fetch, 404 |
| A10 | demo_controls_are_off_unless_enabled | 404 when demo is off |

### Measurements (`tests/test_scenarios.py`)
| # | Test | Expected |
|---|---|---|
| M1 | safe_run_never_duplicates_while_naive_retry_does | naive > 0, SafeRun 0 |
| M2 | both_sides_face_the_same_faults_and_the_seed_repeats_them | same numbers twice |
| M3 | counts_stay_correct_at_the_largest_size | 1000 counted exactly |

M3 exists because of a real bug: the fake world kept only its last 1000 entries, so the first
benchmark under-counted duplicates.

### Do the tests catch a broken rule?
Remove `unique=True` from `models.py`, run the tests and see 10 fail. Put it back.

## How to design a test scenario

Google's resume advice (the XYZ formula, popularised by Laszlo Bock) is:
**"Accomplished [X], as measured by [Y], by doing [Z]."**
Your scenarios exist to produce an honest **Y**.

1. **Claim (X):** what should improve? "No duplicate payments on retry."
2. **Measure (Y):** a number you can count. "Duplicate charges per 1000 requests."
3. **Baseline:** what happens without your work? "Call the tool again after any error."
4. **Conditions:** how many requests, which faults, how often, how many attempts.
5. **Fairness:** same faults on both sides, fixed random seed, change one thing at a time.
6. **Expect first:** write the expected result before running. With 178 lost responses the naive
   loop should create 178 duplicates. If the number differs, the test harness may be wrong.
7. **Repeat** at least 3 times and with several seeds. Record the range for timings.
8. **Report the cost too** (latency, unresolved `unknown` results).
9. **Z:** name the technique that caused the result.

### Template
| Field | Your entry |
|---|---|
| Claim | |
| Metric and unit | |
| Baseline | |
| Load and faults | |
| Command | |
| Expected | |
| Actual (3 runs) | |
| What it does not prove | |

### Scenarios to run now
```powershell
uv run python -m scenarios.run_scenarios
```
```powershell
uv run python -m scenarios.run_scenarios --lost-rate 0.4
```
```powershell
uv run python -m scenarios.run_scenarios --lost-rate 0 --refusal-rate 0
```
```powershell
uv run python -m scenarios.run_scenarios --seed 7
```

Measured on the development laptop, SQLite, seed 42:

| Scenario | Lost responses | Naive duplicates | SafeRun duplicates |
|---|---|---|---|
| default (20% lost, 5% refused) | 178 | 178 | 0 |
| 40% lost | 374 | 374 | 0 |
| no faults | 0 | 0 | 0 |

Latency: SafeRun took about 28-32 ms per action at the median (p95 about 34-41 ms), because it
writes to disk twice. The in-memory baseline takes microseconds, but it is not a real network
call, so do **not** claim "X times slower". Your numbers will differ with your disk and database.

### Resume bullet you can support today
> Eliminated duplicate side effects (178 to 0 across 1000 simulated payments with 18% lost
> responses) by building an idempotent SQL action ledger (FastAPI, SQLite and PostgreSQL) that records intent
> before execution.

The numbers come from a SQLite run with fake tools. Keep the word "simulated", and quote the
output from your own machine.
