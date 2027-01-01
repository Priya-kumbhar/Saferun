# Check Phase 2 yourself

> Written for version 0.2.0. Since Phase 3 every request needs a key. Before running the commands,
> set `$PSDefaultParameterValues["Invoke-RestMethod:Headers"] = @{ "X-API-Key" = "demo-agent-key" }`
> and use `demo-approver-key` for `/recover`.

Open PowerShell in `C:\Users\prash\Desktop\Ai agents`. Your existing `saferun.db` is upgraded
automatically.

## 1. Tests
```powershell
uv sync
```
```powershell
uv run pytest -v
```
Expected last line: `53 passed`. To see only the real-crash tests:
```powershell
uv run pytest -v -k "killed_process"
```

## 2. Start the server with short timers (window 1)
```powershell
$env:SAFERUN_STALE_AFTER = "10"; $env:SAFERUN_RECOVERY_INTERVAL = "0"; uv run uvicorn saferun.main:app --port 8000
```
Interval `0` turns the background job off so that you can run recovery by hand and watch it.

## 3. Lost response, then reconcile (window 2)
```powershell
$body = @{ run_id = "p2-$(Get-Random)"; step_id = "s1"; tool = "payment"; args = @{ customer_id = "c1"; amount_minor = 5000; currency = "AED" } } | ConvertTo-Json
```
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/demo/faults -ContentType application/json -Body '{"tool":"payment","mode":"after_effect"}'
```
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/actions -ContentType application/json -Body $body
```
Expected: `status : unknown`. Wait 10 seconds, then:
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/recover
```
Expected: `succeeded : 1` (more if older unfinished actions exist).
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/actions -ContentType application/json -Body $body
```
Expected: `status : succeeded`, `replayed : True`.

## 4. A refusal, then a safe retry
```powershell
$retry = $body -replace '"s1"', '"s2"'
```
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/demo/faults -ContentType application/json -Body '{"tool":"payment","mode":"before_effect"}'
```
Run the next line twice:
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/actions -ContentType application/json -Body $retry
```
Expected: first `failed`, `attempts : 1`; then `succeeded`, `attempts : 2`.

## 5. Kill the server in the middle of a payment
```powershell
$before = (Invoke-RestMethod http://127.0.0.1:8000/demo/world).charges_count
```
```powershell
$crash = $body -replace '"s1"', '"s3"'
```
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/demo/faults -ContentType application/json -Body '{"tool":"payment","mode":"hang_after_effect"}'
```
This request hangs for 30 seconds:
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/actions -ContentType application/json -Body $crash
```
Within those 30 seconds, in a **third** window, pull the plug:
```powershell
Stop-Process -Id (Get-NetTCPConnection -LocalPort 8000 -State Listen).OwningProcess -Force
```
Window 2 shows a connection error. Start the server again (step 2), wait 10 seconds, then:
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/recover
```
```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/actions -ContentType application/json -Body $crash
```
Expected: `succeeded`, `replayed : True`.
```powershell
(Invoke-RestMethod http://127.0.0.1:8000/demo/world).charges_count - $before
```
Expected: `1`. The payment happened once although the server died during it.

## 6. The background job
Stop the server and start it with the job on:
```powershell
$env:SAFERUN_RECOVERY_INTERVAL = "5"; uv run uvicorn saferun.main:app --port 8000
```
Repeat step 3 with a new `$body`, but do not call `/recover`. After about 15 seconds,
`GET http://127.0.0.1:8000/actions` shows it as `succeeded`.

## 7. Measure
```powershell
uv run python -m scenarios.run_scenarios
```
Expected for SafeRun: `duplicate_charges 0`, `unknown 178`, `unknown_after_recovery 0`.

When finished, clear the timers:
```powershell
Remove-Item Env:SAFERUN_STALE_AFTER, Env:SAFERUN_RECOVERY_INTERVAL
```

## Done when
- [ ] 53 tests pass
- [ ] `unknown` becomes `succeeded` after recovery, with no second charge
- [ ] A refused payment succeeds on the second request
- [ ] After killing the server mid-payment there is exactly one charge
- [ ] You can explain why email stays `unknown` ([UNDERSTAND.md](UNDERSTAND.md#phase-2-recovery))
