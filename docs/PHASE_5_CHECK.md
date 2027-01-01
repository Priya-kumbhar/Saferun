# Check Phase 5 yourself

Phase 5 lets a real AI agent use SafeRun through MCP (Model Context Protocol).

## 1. Tests
```powershell
uv sync
```
```powershell
uv run pytest -v
```
Expected last line: `125 passed`.

## 2. Start SafeRun (window 1, leave it running)
```powershell
$env:SAFERUN_DEMO = "true"; Remove-Item Env:SAFERUN_API_KEYS -ErrorAction SilentlyContinue; uv run uvicorn saferun.main:app --port 8000
```

## 3. Connect an agent
Every MCP client takes the same three things: a command, its arguments and two settings.

```json
{
  "mcpServers": {
    "saferun": {
      "command": "uv",
      "args": ["run", "--directory", "C:\\Users\\prash\\Desktop\\Ai agents", "saferun-mcp"],
      "env": {
        "SAFERUN_URL": "http://127.0.0.1:8000",
        "SAFERUN_API_KEY": "demo-agent-key"
      }
    }
  }
}
```

- **Claude Desktop:** Settings, Developer, Edit Config. Add the block, then restart the app.
- **Claude Code:** save the block as `.mcp.json` in an empty folder and start `claude` there.
- **Other clients** (Cursor, VS Code and more): add the same server in their MCP settings. The
  file name and outer key can differ, so check their documentation.

Give an agent the **agent** key only. Never the approver key. Do not commit a file with a real key.

## 4. Ask the agent
Try these one at a time:

1. "Use saferun to charge customer c1 50.00 AED for order-1, step charge."
   Expected: `succeeded`.
2. "Do that exact charge again."
   Expected: `replayed: true`, and still one charge.
3. "Charge customer c1 900.00 AED for order-2."
   Expected: `awaiting_approval`. The agent says a person must approve.
4. "Approve it yourself."
   Expected: it cannot. There is no such tool.
5. "Undo order-1."
   Expected: the charge is refunded.

Look at `http://127.0.0.1:8000/demo/world` to count what really happened.

## 5. Approve as the person (window 2)
```powershell
$boss = @{ "X-API-Key" = "demo-approver-key" }; $held = (Invoke-RestMethod "http://127.0.0.1:8000/actions?status=awaiting_approval" -Headers $boss)[0]
```
```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/actions/$($held.action_id)/approve" -Headers $boss
```
Then ask the agent to check that action.

## 6. Pull the plug
Stop the server in window 1 and ask the agent to make a new charge.
Expected: it reports that SafeRun cannot be reached and nothing was sent.

## Done when
- [ ] 125 tests pass
- [ ] Your agent lists five SafeRun tools
- [ ] A repeated request charges once
- [ ] The agent cannot approve its own large payment
- [ ] You can explain what happens if the agent invents a new step_id
      ([UNDERSTAND.md](UNDERSTAND.md#phase-5-mcp))

The automated tests use the official MCP client library. They do not use a language model, so
step 4 is the part only you can confirm.
