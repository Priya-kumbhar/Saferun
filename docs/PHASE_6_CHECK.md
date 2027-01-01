# Check Phase 6 yourself

The assistant explains a run and proposes what to do. It works without a language model; adding
one is optional.

## 1. Tests
```powershell
uv sync
```
```powershell
uv run pytest -v
```
Expected last line: `171 passed`.

## 2. Start the server (window 1)
```powershell
$env:SAFERUN_DEMO = "true"; Remove-Item Env:SAFERUN_API_KEYS -ErrorAction SilentlyContinue; uv run uvicorn saferun.main:app --port 8000
```

## 3. Make a run that goes wrong (window 2)
```powershell
$u = "http://127.0.0.1:8000"; $agent = @{ "X-API-Key" = "demo-agent-key" }; $boss = @{ "X-API-Key" = "demo-approver-key" }; $run = "p6-$(Get-Random)"
```
```powershell
Invoke-RestMethod -Method Post -Uri "$u/demo/faults" -Headers $agent -ContentType application/json -Body '{"tool":"payment","mode":"before_effect"}'
```
```powershell
Invoke-RestMethod -Method Post -Uri "$u/actions" -Headers $agent -ContentType application/json -Body (@{ run_id = $run; step_id = "charge"; tool = "payment"; args = @{ customer_id = "c1"; amount_minor = 5000; currency = "AED" } } | ConvertTo-Json)
```
Expected: `status : failed`.

## 4. Ask for a plan
```powershell
$plan = Invoke-RestMethod -Method Post -Uri "$u/runs/$run/plan" -Headers $boss; $plan | ConvertTo-Json -Depth 4
```
Expected: `status` `proposed`, `source` `rules`, one step: retry `charge`. Nothing has run yet.

## 5. The agent cannot run it
```powershell
Invoke-RestMethod -Method Post -Uri "$u/plans/$($plan.plan_id)/approve" -Headers $agent
```
Expected: error `403`.

## 6. You run it, once
```powershell
Invoke-RestMethod -Method Post -Uri "$u/plans/$($plan.plan_id)/approve" -Headers $boss | ConvertTo-Json -Depth 4
```
Expected: `executed`, with the retry `succeeded`. Run it again: error `409`.

## 7. Score the planner
```powershell
uv run python -m scenarios.eval_assistant
```
Expected: `rules`, 13 cases, 13 valid, 13 acceptable. The cases were written alongside the rules,
so this only shows the rules do what was intended. The score means something for a model.

## 8. Optional: use Groq or Gemini
Open `.env` in the project folder and paste a key after `GROQ_API_KEY=`, `GEMINI_API_KEY=` or
both. Where to get them: [DEPLOYMENT.md](DEPLOYMENT.md#step-3-get-the-model-keys-optional).
With both, Groq is asked first and Gemini if Groq fails.

Stop the server, then score your providers:
```powershell
uv run --env-file .env python -m scenarios.eval_assistant
```
Start the server with the same file:
```powershell
uv run uvicorn saferun.main:app --port 8000 --env-file .env
```
A plan's `source` shows the model that answered. If it says `rules`, `note` says why. No real
provider has been tried with this code yet.

For a model on your own computer instead, set `SAFERUN_LLM_URL` and `SAFERUN_LLM_MODEL` (Ollama:
`http://localhost:11434/v1`).

## Done when
- [ ] 171 tests pass
- [ ] Drafting a plan changes nothing
- [ ] Only the approver can run a plan, and only once
- [ ] You can explain why the model cannot do harm by itself
      ([UNDERSTAND.md](UNDERSTAND.md#phase-6-the-assistant))
