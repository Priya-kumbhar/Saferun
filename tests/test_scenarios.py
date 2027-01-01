from scenarios.run_scenarios import (
    run_approval_scenario,
    run_fault_scenario,
    run_undo_scenario,
)


def test_safe_run_never_duplicates_while_naive_retry_does(database_url):
    report = run_fault_scenario(database_url, requests=100, lost_rate=0.3, refusal_rate=0.1, seed=7)

    assert report["naive"]["duplicate_charges"] > 0
    assert report["saferun"]["duplicate_charges"] == 0


def test_both_sides_face_the_same_faults_and_the_seed_repeats_them(tmp_path):
    first, second = (
        run_fault_scenario(
            f"sqlite:///{(tmp_path / name).as_posix()}",
            requests=50,
            lost_rate=0.3,
            refusal_rate=0.1,
            seed=1,
        )
        for name in ("a.db", "b.db")
    )
    assert first["naive"]["duplicate_charges"] == second["naive"]["duplicate_charges"]
    assert first["saferun"]["unknown"] == second["saferun"]["unknown"]


def test_counts_stay_correct_at_the_largest_size(database_url):
    # Regression: the fake world once trimmed its log and under-counted duplicates.
    report = run_fault_scenario(database_url, 1000, lost_rate=0.2, refusal_rate=0.05, seed=42)

    assert report["naive"]["charged_customers"] == 1000
    assert report["naive"]["duplicate_charges"] == report["lost_responses"]
    # Phase 2: refused payments are retried, and lost responses are reconciled.
    assert report["saferun"]["charged_customers"] == 1000
    assert report["saferun"]["duplicate_charges"] == 0
    assert report["saferun"]["unknown"] == report["lost_responses"]
    assert report["saferun"]["unknown_after_recovery"] == 0


def test_nothing_above_the_limit_runs_without_approval(database_url):
    report = run_approval_scenario(database_url, requests=100, seed=3)

    assert report["held"] > 0
    assert report["ran_without_approval_above_limit"] == 0
    assert report["charges_after_approving_all"] == 100


def test_undo_leaves_nothing_behind_in_failed_runs(database_url):
    report = run_undo_scenario(database_url, requests=100, seed=5)

    assert report["failed_runs"] > 0
    assert report["left_without_undo"] > 0
    assert report["left_with_saferun"] == 0
    assert report["completed_runs_kept"] == 100 - report["failed_runs"]
