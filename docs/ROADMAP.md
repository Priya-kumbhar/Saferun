# Roadmap

Each phase ends with passing tests and a "check it yourself" guide.

| Phase | Delivers | Skills shown | Done when |
|---|---|---|---|
| 1. Safe execution core (done) | Action ledger, idempotency, fake tools, REST API, demo page, scenarios | API design, transactions, testing | A retry does not repeat an action |
| 2. Recovery (done) | Stuck `pending` detection, reconcile `unknown` with the tool, safe retry | Failure handling, background jobs | Killing the server mid-call causes no duplicate |
| 3. Policy and approvals (done) | Risk labels, rules, human approval queue, API keys, rate limit | Security, state machines | A risky call waits for a person |
| 4. Undo (saga) (done) | Compensation actions run in reverse order | Distributed transactions | A half-finished run is undone |
| 5. MCP proxy (done) | Agents connect to SafeRun as an MCP server | Protocols | A real agent client uses it |
| 6. Agent assistant (done) | LLM explains runs and drafts recovery plans for approval | Agentic AI, evaluation | Plans are never executed without approval |
| 7. Dashboard and tracing (done) | Run timeline, OpenTelemetry | Observability | One click shows a run's history |
| 8. Production polish (done except the live demo) | PostgreSQL migrations, Docker, load test, benchmark report | Deployment | Published results and a live demo |
