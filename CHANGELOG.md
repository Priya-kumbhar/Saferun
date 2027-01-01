# Changelog

## 0.2.0 (Phase 2, 2027-01-01)
- Recovery of stuck `pending` and `unknown` actions, on a timer and through `POST /recover`.
- Safe retry of actions that certainly did not happen (3 attempts); behaviour change from 0.1.0,
  where `failed` was only replayed.
- Tools now receive an idempotency key and may offer `lookup`.
- Fake providers keep their records in the database; new `hang_*` faults for crash practice.
- Databases from 0.1.0 gain the `attempts` column automatically.

## 0.1.0 (Phase 1, 2027-01-01)
- Action ledger with idempotent execution (SQLite and PostgreSQL).
- Fake payment and email tools with fault injection.
- REST API, demo home page, scenario runner, CI workflow.
