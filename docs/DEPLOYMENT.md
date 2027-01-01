# Free hosting

Terms were read from the providers' pages on 1 January 2027. Check them again before relying on them.

## Recommended: Render (app) + Neon (database)

Why: both have a $0 plan, Render detects `uv.lock`, and the ledger survives restarts because it is
in Neon. Avoid Render's free PostgreSQL: it expires after 30 days.

### Step 1: put the code on GitHub
Check your Git identity first. It is published with every commit.
```powershell
git config user.name
```
```powershell
git config user.email
```
To change it for this project only:
```powershell
git config user.name "Your Name"
```
```powershell
git config user.email "your-github-noreply-address"
```
GitHub shows your private no-reply address under Settings, Emails. Then:
```powershell
git add .
```
```powershell
git commit -m "Phase 1: safe execution core"
```
Create an empty **public** repository named `saferun` at https://github.com/new, then:
```powershell
git remote add origin https://github.com/YOUR-USERNAME/saferun.git
```
```powershell
git push -u origin main
```
Open the **Actions** tab and wait for both test jobs to turn green.

### Step 2: create the database (Neon)
1. Sign up at https://neon.com and create a project.
2. Click **Connect**, keep connection pooling on, and copy the connection string.
3. Treat it as a password. Never put it in a file you commit.

### Step 3: create the web service (Render)
1. Sign up at https://render.com with GitHub.
2. Choose **New, Blueprint** and select your repository. Render reads `render.yaml`.
3. When asked for `DATABASE_URL`, paste the Neon string.
4. Confirm the plan says **Free**, then deploy.

Without the Blueprint: **New, Web Service**, language Python 3,
build `uv sync --frozen --no-dev`,
start `uv run --no-sync uvicorn saferun.main:app --host 0.0.0.0 --port $PORT`,
environment variables `DATABASE_URL` and `SAFERUN_DEMO=true`.

If Render asks for a payment card, stop and decide whether you want to add one.

### Keys for the public demo
With `SAFERUN_DEMO=true` and no `SAFERUN_API_KEYS`, the home page shows the demo keys so that
recruiters can try it. Anyone can then submit and approve, which is fine only because the tools are
fake. For anything else set `SAFERUN_DEMO=false` and your own `SAFERUN_API_KEYS` in the dashboard.

### Connecting an agent to the hosted site
The MCP server stays on your computer. Set `SAFERUN_URL` to your `https://` address and use an
agent key. See [PHASE_5_CHECK.md](PHASE_5_CHECK.md#3-connect-an-agent).

### Step 4: verify the public site
Replace the address with yours.
```powershell
Invoke-RestMethod https://YOUR-APP.onrender.com/health
```
Open the address in a browser and follow the three steps on the home page.

### Free limits to know
| Limit | Effect |
|---|---|
| Sleeps after 15 minutes without traffic | First visit takes about a minute |
| 750 instance hours per month | Enough for one service |
| 0.1 CPU, 512 MB | Slow, fine for a demo |
| Local files are lost on restart | Why the ledger is in Neon; the fake world counts reset |
| Neon: 1 GB storage, 100 compute hours | Plenty here |

## For recruiters
Put these in your resume and at the top of the README:
1. **Live demo** link (home page explains what to click).
2. **GitHub** link.
3. A 2-minute screen recording, in case the free server is asleep or down.

Next to the live link write: "free tier, first load can take a minute". Open the site yourself a
few minutes before an interview.

## Alternatives

| Platform | Free? | Notes | Fit |
|---|---|---|---|
| **FastAPI Cloud** (Hobby) | Yes, no card | 3 apps, 0.1 CPU, 500 MiB, 180 replica-hours a month, scales to zero. Bring the Neon database | Good second choice |
| **Vercel** (Hobby) + Neon | Personal use | `pyproject.toml` already sets the entry point. Serverless: several instances, so `/demo/world` and fault injection behave inconsistently. Set `DATABASE_URL` (no writable disk) | Ledger works; demo weaker |
| **PythonAnywhere** (Beginner) | Yes | FastAPI support is not stated on the pricing page; outbound access is restricted, so Neon may not be reachable | Not recommended |
| **Fly.io** | Trial credit, then a card | Uses the `Dockerfile` | If you have a card |
| **Oracle Cloud Always Free** VM | Yes, sign-up usually asks for a card | Runs all the time; you manage Linux, HTTPS and updates | Best learning, most work |
| **Hugging Face Spaces** | Docker Spaces need a paid plan | Static pages only for free | No |
| **Koyeb, Railway** | Not checked | Their pricing pages could not be read | Check yourself |
| **Cloudflare quick tunnel** | Yes, no account | Temporary public link to your laptop | Live interview only |

Only the Render path is prepared with a config file. None of these deployments has been tried from
this project yet, and the `Dockerfile` has not been built (Docker is not installed on the
development machine).

### Temporary link for a call
```powershell
winget install --id Cloudflare.cloudflared
```
```powershell
uv run uvicorn saferun.main:app
```
In a second terminal:
```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

### FastAPI Cloud and Vercel
Follow https://fastapicloud.com and https://vercel.com/docs/frameworks/backend/fastapi. In both,
set `DATABASE_URL` in the dashboard.
