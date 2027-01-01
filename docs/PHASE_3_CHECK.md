# Check Phase 3 yourself

Open PowerShell in `C:\Users\prash\Desktop\Ai agents`. Your existing `saferun.db` is upgraded
automatically.

## 1. Tests
```powershell
uv sync
```
```powershell
uv run pytest -v
```
Expected last line: `91 passed`.

## 2. Start the server with the demo keys (window 1)
```powershell
$env:SAFERUN_DEMO = "true"; Remove-Item Env:SAFERUN_API_KEYS -ErrorAction SilentlyContinue; uv run uvicorn saferun.main:app --port 8000
```

## 3. Set up two identities (window 2)
```powershell
$u = "http://127.0.0.1:8000"; $agent = @{ "X-API-Key" = "demo-agent-key" }; $boss = @{ "X-API-Key" = "demo-approver-key" }
```
```powershell
$body = @{ run_id = "p3-$(Get-Random)"; step_id = "s1"; tool = "payment"; args = @{ customer_id = "c1"; amount_minor = 90000; currency = "AED" } } | ConvertTo-Json
```

## 4. Without a key nothing works
```powershell
Invoke-RestMethod -Method Post -Uri "$u/actions" -ContentType application/json -Body $body
```
Expected: error `401`.

## 5. A large payment waits
```powershell
$held = Invoke-RestMethod -Method Post -Uri "$u/actions" -ContentType application/json -Body $body -Headers $agent; $held
```
Expected: `status : awaiting_approval`, with the reason `amount 90000 is above the limit 50000`.

## 6. The agent cannot approve itself
```powershell
Invoke-RestMethod -Method Post -Uri "$u/actions/$($held.action_id)/approve" -Headers $agent
```
Expected: error `403`.

## 7. A person approves, once
```powershell
Invoke-RestMethod -Method Post -Uri "$u/actions/$($held.action_id)/approve" -Headers $boss
```
Expected: `status : succeeded`, `decided_by : demo-approver`. Run the same line again.
Expected: error `409`.

## 8. Rejection
```powershell
$second = Invoke-RestMethod -Method Post -Uri "$u/actions" -ContentType application/json -Body ($body -replace '"s1"', '"s2"') -Headers $agent
```
```powershell
Invoke-RestMethod -Method Post -Uri "$u/actions/$($second.action_id)/reject" -Headers $boss -ContentType application/json -Body '{"note":"wrong customer"}'
```
Expected: `status : rejected`. No charge is made.

## 9. A small payment still runs at once
```powershell
Invoke-RestMethod -Method Post -Uri "$u/actions" -ContentType application/json -Headers $agent -Body ($body -replace '90000', '100' -replace '"s1"', '"s3"')
```
Expected: `status : succeeded`.

## 10. Rate limit
```powershell
1..65 | ForEach-Object { try { Invoke-RestMethod -Uri "$u/actions" -Headers $agent | Out-Null; "ok" } catch { $_.Exception.Response.StatusCode.value__ } } | Group-Object | Format-Table Count, Name
```
Expected: mostly `ok`, then some `429`. Wait a minute before doing more.

## 11. Real keys, and refusing to start without them
Stop the server, then:
```powershell
$env:SAFERUN_DEMO = "false"; uv run uvicorn saferun.main:app --port 8000
```
Expected: it fails with `set SAFERUN_API_KEYS`. Now make two keys:
```powershell
$a = uv run python -c "import secrets; print(secrets.token_urlsafe(32))"; $b = uv run python -c "import secrets; print(secrets.token_urlsafe(32))"; $env:SAFERUN_API_KEYS = "bot:agent:$a,me:approver:$b"; uv run uvicorn saferun.main:app --port 8000
```
Expected: it starts, the home page shows no keys, and `/demo/world` is `404`.

Clean up afterwards:
```powershell
Remove-Item Env:SAFERUN_DEMO, Env:SAFERUN_API_KEYS -ErrorAction SilentlyContinue
```

## 12. Measure
```powershell
uv run python -m scenarios.run_scenarios --approvals
```
Expected: `ran_without_approval_above_limit 0`.

## Done when
- [ ] 91 tests pass
- [ ] A large payment waits and no charge exists until it is approved
- [ ] The agent key gets `403` on approve
- [ ] A second decision gets `409`
- [ ] You can explain how the limit could be bypassed ([UNDERSTAND.md](UNDERSTAND.md#phase-3-approvals-and-keys))
