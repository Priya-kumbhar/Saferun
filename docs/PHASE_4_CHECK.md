# Check Phase 4 yourself

Open PowerShell in `C:\Users\prash\Desktop\Ai agents`. Your existing `saferun.db` is upgraded
automatically.

## 1. Tests
```powershell
uv sync
```
```powershell
uv run pytest -v
```
Expected last line: `108 passed`.

## 2. Start the server (window 1)
```powershell
$env:SAFERUN_DEMO = "true"; $env:SAFERUN_STALE_AFTER = "5"; Remove-Item Env:SAFERUN_API_KEYS -ErrorAction SilentlyContinue; uv run uvicorn saferun.main:app --port 8000
```

## 3. Set up (window 2)
```powershell
$u = "http://127.0.0.1:8000"; $agent = @{ "X-API-Key" = "demo-agent-key" }; $boss = @{ "X-API-Key" = "demo-approver-key" }; $run = "p4-$(Get-Random)"
```
```powershell
function Send-Step($step, $tool, $a) { Invoke-RestMethod -Method Post -Uri "$u/actions" -Headers $agent -ContentType application/json -Body (@{ run_id = $run; step_id = $step; tool = $tool; args = $a } | ConvertTo-Json) }
```
```powershell
function Set-Fault($tool, $mode) { Invoke-RestMethod -Method Post -Uri "$u/demo/faults" -Headers $agent -ContentType application/json -Body (@{ tool = $tool; mode = $mode } | ConvertTo-Json) }
```

## 4. A run that fails halfway
```powershell
Send-Step reserve reservation @{ item_id = "room-7"; quantity = 1 }
```
```powershell
Send-Step charge payment @{ customer_id = "c1"; amount_minor = 5000; currency = "AED" }
```
```powershell
Set-Fault email before_effect; Send-Step mail email @{ to = "a@example.com"; subject = "Booked"; body = "See you" }
```
Expected: `succeeded`, `succeeded`, `failed`. The customer has paid and heard nothing.

## 5. Make the refund reply go missing, then undo
```powershell
Set-Fault refund after_effect; Invoke-RestMethod -Method Post -Uri "$u/runs/$run/undo" -Headers $agent | ConvertTo-Json -Depth 4
```
Expected: `status` is `incomplete`, blocked by `charge` because `the undo is unknown`.
The reservation is **not** released yet: older steps wait for newer ones.

## 6. Recover, then finish the undo
```powershell
Invoke-RestMethod -Method Post -Uri "$u/recover" -Headers $boss
```
`undos` should be `1` (or `0` if the background job got there first). Wait 5 seconds after step 5.
```powershell
Invoke-RestMethod -Method Post -Uri "$u/runs/$run/undo" -Headers $agent | ConvertTo-Json -Depth 4
```
Expected: `status` is `undone`, with `charge` then `reserve`.

## 7. Exactly one refund and one release
```powershell
Invoke-RestMethod "$u/demo/world"
```
On a fresh database the four counts are 1. With an old database, compare before and after.

## 8. The run is closed
```powershell
Send-Step late payment @{ customer_id = "c1"; amount_minor = 5000; currency = "AED" }
```
Expected: `status : rejected`, `decision_note : the run was undone`.

## 9. Email cannot be unsent
```powershell
$run = "p4b-$(Get-Random)"; Send-Step mail email @{ to = "a@example.com"; subject = "Hi"; body = "x" }; Invoke-RestMethod -Method Post -Uri "$u/runs/$run/undo" -Headers $agent | ConvertTo-Json -Depth 4
```
Expected: `incomplete`, with the email listed under `cannot_undo`.

## 10. Measure
```powershell
uv run python -m scenarios.run_scenarios --undo
```
Expected: `left_without_undo 387`, `left_with_saferun 0`.

Afterwards:
```powershell
Remove-Item Env:SAFERUN_DEMO, Env:SAFERUN_STALE_AFTER -ErrorAction SilentlyContinue
```

## Done when
- [ ] 108 tests pass
- [ ] A half-finished run is undone, newest step first
- [ ] One refund per charge, even after calling undo twice
- [ ] Nothing new runs in an undone run
- [ ] You can explain what undo cannot do ([UNDERSTAND.md](UNDERSTAND.md#phase-4-undo))
