# Check Phase 1 yourself

> Written for version 0.1.0. Since Phase 2 there are more tests, and a lost response is settled
> automatically after about 30 seconds. Use [PHASE_2_CHECK.md](PHASE_2_CHECK.md) for the current version.

Open PowerShell in `C:\Users\prash\Desktop\Ai agents`.

## 1. Install and test
```powershell
uv sync
```
```powershell
uv run pytest -v
```
Expected last line: `34 passed`.

## 2. Start the server (leave this window open)
```powershell
uv run uvicorn saferun.main:app --port 8000
```
Expected: `Uvicorn running on http://127.0.0.1:8000`.

## 3. In a second PowerShell window
Create a request:
```powershell
$body = @{ run_id = "check-$(Get-Random)"; step_id = "s1"; tool = "payment"; args = @{ customer_id = "c1"; amount_minor = 5000; currency = "AED" } } | ConvertTo-Json
```
Send it:
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/actions -ContentType application/json -Body $body
```
Expected: `status : succeeded`, `replayed : False`.

Send exactly the same again:
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/actions -ContentType application/json -Body $body
```
Expected: same `charge_id`, `replayed : True`.

See what the outside world did:
```powershell
Invoke-RestMethod http://127.0.0.1:8000/demo/world
```
Expected: `charges_count : 1` (on a freshly started server).

## 4. The dangerous case: a lost response
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/demo/faults -ContentType application/json -Body '{"tool":"payment","mode":"after_effect"}'
```
```powershell
$lost = $body -replace '"s1"', '"s2"'
```
Run this line twice:
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/actions -ContentType application/json -Body $lost
```
Expected: `status : unknown` both times, second with `replayed : True`.
```powershell
(Invoke-RestMethod http://127.0.0.1:8000/demo/world).charges_count
```
Expected: `2` (one from step 3, one from this step, no duplicate).

## 5. Reusing an id for a different amount
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/actions -ContentType application/json -Body ($body -replace '5000', '9999')
```
Expected: an error containing `409` or "used for a different request".

## 6. Restart memory
Stop the server (Ctrl+C), start it again, and send `$body` once more.
Expected: `replayed : True`, because the ledger is on disk (`saferun.db`).

## 7. Look in a browser
- http://127.0.0.1:8000 (home page)
- http://127.0.0.1:8000/docs (try the API by clicking)

## 8. Measure
Stop the server, then:
```powershell
uv run python -m scenarios.run_scenarios
```
Expected: duplicate_charges `178` for naive retry and `0` for SafeRun.

## Done when
- [ ] 34 tests pass
- [ ] A repeated request shows `replayed : True`
- [ ] A lost response shows `unknown` and no second charge
- [ ] You can explain why SafeRun inserts before calling the tool ([UNDERSTAND.md](UNDERSTAND.md))
