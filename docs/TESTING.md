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
The tests delete the `actions` and `effects` tables. Never point it at your hosted demo database.

## Test cases

Result for all 179: passed on SQLite and on PostgreSQL (1 January 2027).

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
| S8 | refusal_before_effect_is_failed | tool refuses | `failed`, 0 charges (a resend now retries, see R6) |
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
| M3 | counts_stay_correct_at_the_largest_size | 1000 counted exactly, 0 left `unknown` after recovery |

M3 exists because of a real bug: the fake world kept only its last 1000 entries, so the first
benchmark under-counted duplicates.

### Recovery (`tests/test_recovery.py`)
| # | Test | Given / when | Expected |
|---|---|---|---|
| R1 | unknown_that_really_happened_becomes_succeeded | response lost, recover | `succeeded`, 1 charge |
| R2 | unknown_that_never_happened_becomes_failed_and_can_be_retried | timeout, nothing done | `failed`, then succeeds on attempt 2 |
| R3 | a_tool_that_cannot_be_asked_stays_unknown | email response lost | `unknown`, 1 email |
| R4 | lookup_that_fails_leaves_the_action_unknown | provider down | `unknown` |
| R5 | recent_actions_are_left_alone | age limit 60 s | nothing examined |
| R6 | a_refused_action_is_retried_on_the_next_request | refusal, resend | `succeeded`, attempt 2 |
| R7 | retries_stop_after_the_maximum | 3 refusals | stays `failed` |
| R8 | many_simultaneous_retries_run_the_tool_once | 20 threads | 1 charge |
| R9 | two_retries_that_both_saw_failed_run_the_tool_once | forced collision | tool called once |
| R10 | provider_ignores_a_second_call_with_the_same_key | same key twice | same result |
| R11 | slow_first_call_arriving_after_a_retry_does_not_charge_twice | recovery beats a slow call | 1 charge |
| R12 | a_late_refusal_cannot_overwrite_a_confirmed_success | late timeout | stays `succeeded` |
| R13 | killed_process_is_recovered_without_a_duplicate (after effect) | process killed | `succeeded`, 1 charge |
| R14 | killed_process_is_recovered_without_a_duplicate (before effect) | process killed | `failed`, retry, 1 charge |
| R15 | stuck_action_without_lookup_is_flagged_unknown | email interrupted | `unknown` |
| R16 | a_phase_1_database_is_upgraded | old table | new column added |
| R17 | recover_endpoint_reconciles | `POST /recover` | `succeeded` |
| R18 | background_job_reconciles_without_being_asked | timer | `succeeded` |
| R19 | outside_world_survives_a_restart | second app, same database | count kept |
| R20 | slow_fault_completes_after_its_delay | hang fault | returns normally |

### Do the tests catch a broken rule?
Each of these changes was made on purpose, and the tests failed:

| Sabotage | Tests that failed |
|---|---|
| Remove `unique=True` from `idempotency_key` (Phase 1) | 10 |
| Let any late result overwrite a success | 1 |
| Provider ignores idempotency keys | 7 |
| Let two retries claim the same action | 1 (R9) |

The last one was first caught by **no** test: the provider's duplicate protection hid it. R9 was
added to count tool calls directly. Lesson: one safety net can hide a hole in another.

### Approvals (`tests/test_approvals.py`)
| # | Test | Expected |
|---|---|---|
| P1 | amount_at_the_limit_runs_and_above_it_waits | 50000 runs, 50001 waits |
| P2 | resending_a_held_action_does_not_run_it | still waiting, no charge |
| P3 | approval_runs_the_action_once_and_records_who | 1 charge, approver named |
| P4 | rejection_is_final | cannot be approved later |
| P5 | approving_twice_is_refused | 1 charge |
| P6 | twenty_simultaneous_approvals_call_the_tool_once | 1 tool call |
| P7 | recovery_does_not_touch_actions_waiting_for_a_person | left alone |
| P8 | approved_action_with_a_lost_response_is_recovered | `succeeded`, 1 charge |
| P9 | retry_after_an_approved_refusal_keeps_the_same_approval | attempt 2 |
| P10 | a_changed_amount_cannot_ride_on_an_approval | conflict |
| P11 | whole_risk_levels_can_require_approval | email held |
| P12 | unknown_risk_level_is_a_configuration_error | error |
| P13 | one_agent_cannot_read_another_agents_result_by_reusing_ids | conflict |
| P14 | actions_can_be_filtered_by_status_and_owner | filtered |

### Security (`tests/test_security.py`)
| # | Test | Expected |
|---|---|---|
| K1 | no_key_or_a_wrong_key_is_refused (6 routes) | 401 |
| K2 | health_and_home_page_need_no_key | 200 |
| K3 | agent_cannot_approve_its_own_request | 403 |
| K4 | approver_cannot_submit_actions | 403 |
| K5 | approver_approves_and_a_second_decision_conflicts | 200 then 409 |
| K6 | reject_through_the_api | `rejected` |
| K7 | deciding_on_a_missing_action_is_404 | 404 |
| K8 | agents_only_see_their_own_actions | empty list, 404 |
| K9 | production_without_keys_refuses_to_start | error |
| K10 | demo_without_keys_publishes_demo_keys | shown and working |
| K11 | real_keys_are_never_shown | not on the page |
| K12 | unsafe_key_settings_are_rejected_without_printing_the_key (4 values) | error |
| K13 | too_many_requests_get_429_per_client | 429 with `Retry-After` |
| K14 | the_limit_resets_after_a_minute | allowed again |

`tests/test_scenarios.py` also has M4, nothing_above_the_limit_runs_without_approval.

### Undo (`tests/test_undo.py`)
| # | Test | Expected |
|---|---|---|
| U1 | half_finished_run_is_undone_newest_first | refund, then release |
| U2 | order_follows_when_steps_ran_not_their_names | c, b, a |
| U3 | what_cannot_be_undone_is_reported_and_the_rest_is_undone | `incomplete` |
| U4 | undoing_twice_refunds_once | 1 refund |
| U5 | twenty_simultaneous_undos_call_the_provider_once | 1 call |
| U6 | a_failed_refund_stops_the_walk_and_can_be_repeated | room still held, then undone |
| U7 | a_lost_refund_reply_is_settled_by_recovery | 1 refund |
| U8 | a_crash_during_undo_is_recovered | 1 refund |
| U9 | an_unknown_payment_blocks_undo_until_it_is_settled | blocked, then undone |
| U10 | undoing_while_a_step_is_still_running | second call refunds |
| U11 | nothing_new_runs_in_an_undone_run | `rejected` |
| U12 | a_failed_step_is_not_retried_after_undo | `rejected` |
| U13 | undo_cancels_actions_still_waiting_for_approval | cannot be approved |
| U14 | an_agent_undoes_only_its_own_actions | other agent untouched |
| U15 | a_run_with_nothing_of_yours_is_not_found | error |
| U16 | undo_through_the_api | 401, 404, `undone` |

`tests/test_scenarios.py` also has M5, undo_leaves_nothing_behind_in_failed_runs.

Deliberately broken rules, and how many undo tests failed:

| Sabotage | Failed |
|---|---|
| Closed run not checked before a tool starts | 2 |
| Oldest step undone first | 4 |
| Two undos may claim one step | 2 |
| Walk continues past a failed undo | 1 |
| Agent undo touches everyone | 3 |

Undo measurement (seed 42, 1000 runs, 288 failed): 387 charges and reservations left behind
without undo, 0 with SafeRun. The 30% failure chance is chosen by the scenario, so quote the
result as a simulation. A resume line: "Reversed all 387 orphaned charges and reservations across
288 failed runs (1000 simulated) by building saga-style compensation in reverse order."

### MCP (`tests/test_mcp.py`)
| # | Test | Expected |
|---|---|---|
| A1 | the_agent_is_offered_no_way_to_approve | exactly five tools |
| A2 | repeating_a_call_charges_once | 1 charge |
| A3 | a_large_payment_waits_and_the_agent_is_told_not_to_resend | held |
| A4 | a_lost_reply_tells_the_agent_to_keep_the_same_ids | `unknown` with advice |
| A5 | unclear_amounts_and_unsafe_ids_are_refused (4 values) | error, no charge |
| A6 | the_agent_can_check_and_undo_its_work | refund and release |
| A7 | unreachable_saferun_says_nothing_was_sent | says so |
| A8 | no_clear_answer_is_never_reported_as_failure (timeout, 500) | "may have happened" |
| A9 | a_wrong_key_is_explained_without_printing_it | key absent |
| A10 | rate_limit_says_how_long_to_wait | seconds given |
| A11 | the_key_is_required_and_only_sent_safely | `https` enforced |
| A12 | a_real_mcp_client_over_stdio | 1 charge through a real process |

`tests/test_recovery.py` gained R21, recovery_during_a_call_cannot_hide_a_payment_that_then_happens.

Deliberately broken rules (all caught): coerced amounts (2 tests failed), server error shown as a
refusal (1), timeout shown as "nothing sent" (1), key sent over plain http (1), any text as an
id (2).

### A lesson from a flaky test
`background_job_reconciles_without_being_asked` failed about once in six runs. Rerunning until it
passed would have hidden a real race. Find why a test is flaky, write a test that fails every
time for that reason, then fix the code.

### Assistant (`tests/test_assistant.py`)
| # | Test | Expected |
|---|---|---|
| G1 | drafting_a_plan_changes_nothing | no charge |
| G2 | an_approved_plan_runs_once | 1 charge |
| G3 | simultaneous_approvals_execute_one_time | 1 charge |
| G4 | a_rejected_plan_never_runs | refused |
| G5 | a_plan_for_a_run_that_has_changed_is_refused | `stale` |
| G6 | lost_reply_is_planned_as_recover_not_retry | 1 charge |
| G7 | when_retries_are_used_up_the_plan_is_to_undo | release |
| G8 | execution_stops_at_the_first_problem | `failed` |
| G9 | a_good_model_answer_is_used | model's plan |
| G10 | a_bad_model_answer_falls_back_to_the_rules (10 answers) | rules plan |
| G11 | the_model_never_sees_arguments_or_results | absent |
| G12 | a_missing_run_has_no_plan | error |
| G13 | only_a_person_can_use_plans_through_the_api | 403, 409, 404 |
| G14 | the_evaluation_scores_valid_and_acceptable_answers | scores |

Deliberately broken rules (all caught): model plan not checked (5 tests failed), a plan decided
twice (4), stale plans run (1), execution continues after a failure (1), agents approve plans (1).

### History, dashboard and tracing (`tests/test_timeline.py`)
| # | Test | Expected |
|---|---|---|
| H1 | a_successful_action_tells_its_story | requested, started, succeeded |
| H2 | a_blocked_duplicate_is_visible | `duplicate_blocked` |
| H3 | approval_shows_who_decided | approver named |
| H4 | only_a_change_that_happens_is_recorded | no false events |
| H5 | lost_reply_and_recovery_are_recorded | by `recovery` |
| H6 | retry_and_undo_are_recorded | in order |
| H7 | plans_are_recorded | drafted, approved, executed |
| H8 | history_holds_no_arguments_or_results | absent |
| H9 | each_caller_sees_only_what_they_may | 401, 404 |
| H10 | in_a_shared_run_an_agent_sees_only_its_own_events | own only |
| H11 | the_run_list_summarises_states | counts |
| H12 | the_dashboard_cannot_run_injected_script | strict policy |
| H13 | a_demo_visitor_can_create_something_to_look_at | demo only |
| H14 | actions_are_traced_without_their_contents | spans linked |

Deliberately broken rules (all caught): agents see others' events (1 test failed), agents list
others' runs (1), duplicates not recorded (2), inline script allowed (1), arguments on spans (1).

### Settings (`tests/test_settings.py`)
Nine tests: no key means rules; each key turns on its own provider and goes nowhere else; order
and model names can be changed; a failed provider falls back to the next; blank `.env` values use
defaults; PostgreSQL works through a pooler.

### Migrations, locking and load (`tests/test_migrations.py`, `tests/test_load.py`)
Seven tests: a new database matches the models; starting again changes nothing; an older database
is adopted with its data; missing tables, columns and indexes are added; a writer waits for a busy
SQLite; the load test counts every request and finds no duplicate; failures are reported.

The load test and model evaluation results are in [BENCHMARK.md](BENCHMARK.md). A resume line:
"Load-tested 1000 payments with 100 simultaneous repeats on PostgreSQL: 0 duplicate charges, about
39 requests a second."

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

Measured on the development laptop, SQLite, seed 42, default settings:

| Measure | Naive retry | SafeRun |
|---|---|---|
| Duplicate charges | 178 | 0 |
| Customers charged | 1000 | 1000 |
| `unknown` during the run | 0 | 178 |
| Still `unknown` after recovery | not tracked | 0 |

SafeRun took about 27 ms per action at the median (p95 about 31 ms) because it writes to disk
more than once. The in-memory baseline is not a real network call, so do **not** claim
"X times slower". Your numbers will differ with your disk and database.

### Resume bullet you can support today
> Eliminated duplicate side effects (178 to 0 in 1000 simulated payments) and automatically
> resolved all 178 unknown outcomes by building an idempotent action ledger with crash recovery
> and safe retry in FastAPI and SQL.

The numbers come from a SQLite run with fake tools. Keep the word "simulated", and quote the
output from your own machine.
