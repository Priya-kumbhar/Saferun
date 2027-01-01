# Check Phase 8 yourself

## 1. Tests
```powershell
uv sync
```
```powershell
uv run pytest -v
```
Expected last line: `179 passed`.

## 2. Migrations
Your existing `saferun.db` is adopted on the next start, and its data is kept. With `DATABASE_URL`
blank in `.env`:
```powershell
uv run uvicorn saferun.main:app --port 8000 --env-file .env
```
Then open http://127.0.0.1:8000/dashboard. Older runs are still there.

In Neon's **SQL Editor**, this shows `0001`:
```sql
select * from alembic_version;
```

## 3. Load test
Stop the server, then start it with the rate limit off:
```powershell
$env:SAFERUN_RATE_LIMIT = "0"; uv run uvicorn saferun.main:app --port 8000 --log-level warning
```
In a second window:
```powershell
uv run python -m scenarios.load_test --requests 300 --concurrency 20
```
Expected: `errors 0`, `duplicate_charges 0`, `repeats_recognised 30`. Afterwards:
```powershell
Remove-Item Env:SAFERUN_RATE_LIMIT
```
Use a blank `DATABASE_URL` for this. Against Neon from your computer it is very slow
([BENCHMARK.md](BENCHMARK.md#2-distance-to-the-database)).

## 4. Docker
Docker is not installed on the development computer, so CI checks it. Open
[Actions](https://github.com/Priya-kumbhar/Saferun/actions): the `docker` job builds the image and
calls it. It first passed on 1 January 2027, with the tests on SQLite and PostgreSQL.

## 5. Live demo
Follow [DEPLOYMENT.md](DEPLOYMENT.md).

## Done when
- [ ] 179 tests pass
- [ ] The load test shows no errors and no duplicate charges
- [ ] All CI jobs are green on GitHub
- [ ] The live link works in a private browser window
- [ ] You can explain what a migration is ([UNDERSTAND.md](UNDERSTAND.md#phase-8-production-polish))
