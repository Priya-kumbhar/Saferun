# Check Phase 7 yourself

## 1. Tests
```powershell
uv sync
```
```powershell
uv run pytest -v
```
Expected last line: `171 passed`.

## 2. Start the server with tracing printed
```powershell
$env:SAFERUN_DEMO = "true"; $env:SAFERUN_TRACE_CONSOLE = "true"; Remove-Item Env:SAFERUN_API_KEYS -ErrorAction SilentlyContinue; uv run uvicorn saferun.main:app --port 8000
```

## 3. Open the dashboard
Go to http://127.0.0.1:8000/dashboard, type `demo-agent-key`, then press
**Create a sample run (demo)**.

Expected: a run with three steps.

| Step | Status | What happened |
|---|---|---|
| reserve | `succeeded` | normal |
| charge | `unknown` | the reply was lost; the repeat shows as `duplicate_blocked` |
| confirm | `failed` | the email service refused |

## 4. Watch recovery
Wait about 40 seconds and click the run again. `charge` is now `succeeded`, and the history ends
with `succeeded` by `recovery`.

## 5. Check the traces
Window 1 prints blocks named `saferun.execute` and `saferun.tool`. The blocked repeat has no
`saferun.tool` block, because the tool was never called. Search the output for
`guest@example.com`: it must not be there.

## 6. Roles
Type `demo-approver-key` and press **Show runs**: you see every run. An agent key shows only that
agent's runs.

Afterwards:
```powershell
Remove-Item Env:SAFERUN_DEMO, Env:SAFERUN_TRACE_CONSOLE -ErrorAction SilentlyContinue
```

## Optional: send traces to a viewer
Any OpenTelemetry collector works. Set its address before starting the server:
```powershell
$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://localhost:4318"
```
This path has not been tried against a real collector.

## Done when
- [ ] 171 tests pass
- [ ] One click shows a run's history
- [ ] The history shows the blocked duplicate and the recovery
- [ ] You can explain the difference between the history and a trace
      ([UNDERSTAND.md](UNDERSTAND.md#phase-7-history-dashboard-and-traces))
