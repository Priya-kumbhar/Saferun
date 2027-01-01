# Free hosting

Terms were read from the providers' pages on 1 January 2027. None of this has been deployed yet. Check them again before relying on them.

## Recommended: Render (app) + Neon (database)

Everything after step 1 is done in a web browser. The app builds and runs on Render's servers, so
nothing has to be installed or kept running on your computer.

Why these two: both have a $0 plan, and the ledger survives restarts because it is in Neon. Avoid
Render's free PostgreSQL: it expires after 30 days.

### Step 1: put the code on GitHub
This is the only step that needs the computer holding the code.

1. Check your Git identity, which is published with every commit: `git config user.name` and
   `git config user.email`. Change them if needed (GitHub shows a private no-reply address under
   Settings, Emails).
2. At https://github.com/new create an empty **public** repository named `saferun`.
3. Commit and push:

```powershell
git add .
```
```powershell
git commit -m "Prepare for deployment"
```
```powershell
git remote add origin https://github.com/YOUR-USERNAME/saferun.git
```
```powershell
git push -u origin main
```
4. Check that `.env` is **not** listed among the files on GitHub.

### Step 2: create the database (Neon)
1. Sign up at https://console.neon.tech/signup.
2. Click **New Project**. Name it `saferun`. For region choose **AWS US West (Oregon)**, which is
   close to Render's default region. The app and database should always be in the same region
([why](BENCHMARK.md#2-distance-to-the-database)).
3. Click **Connect** at the top. In **Connect to your branch**, copy the connection string. It
   looks like `postgresql://USER:PASSWORD@ep-...neon.tech/neondb?sslmode=require`. Leaving
   **Connection pooling** on is fine.
4. Treat this string as a password. Paste it only into Render or your own `.env`.

There is no SQL to run. SafeRun creates and upgrades its tables when it starts.

### Step 3: get the model keys (optional)
| Provider | Where to create the key | What happens to the data |
|---|---|---|
| Groq | https://console.groq.com/keys | not kept by default; may be logged up to 30 days for abuse or reliability |
| Gemini | https://aistudio.google.com/apikey | free tier content is used to improve Google's products |

Only step names, tools, statuses and counts are sent. Do not add a payment method if you want to
be certain of never being charged. Never paste a key into a file you commit, a chat or a
screenshot.

### Step 4: create the web service (Render)
1. Sign up at https://render.com with GitHub.
2. Choose **New, Blueprint**, then **Connect** next to your `saferun` repository. Render reads
   `render.yaml`.
3. It asks for three values. Paste the Neon string into `DATABASE_URL`, and your keys into
   `GROQ_API_KEY` and `GEMINI_API_KEY`. If you have only one key, or none, leave the others empty.
4. Check that the plan says **Free**, then click **Deploy Blueprint**.

To change a value later: open the service, then **Environment**.

If Render asks for a payment card, stop and decide whether you want to add one.

### Step 5: check the live site
1. Open `https://YOUR-APP.onrender.com/health`. Expected: `{"status":"ok"}`.
2. Open `/dashboard`, type `demo-agent-key` and press **Create a sample run (demo)**.
3. In Neon's **SQL Editor** run `select kind, step_id, at from events order by id;`. Your sample
   run's history should be listed, which proves the app is using Neon.
4. To check a model: open `/docs`, press **Authorize** with `demo-approver-key`, and run
   `POST /runs/{run_id}/plan` for the sample run. `source` shows the model's name. If it says
   `rules`, `note` says why.

### Keys for the public demo
With `SAFERUN_DEMO=true` and no `SAFERUN_API_KEYS`, the home page shows the demo keys so that
recruiters can try it. Anyone can then submit and approve, which is fine only because the tools are
fake. For anything else set `SAFERUN_DEMO=false` and your own `SAFERUN_API_KEYS` in the dashboard.

With model keys on a public demo, any visitor can use up your free model quota. Without a payment
method the worst case is that plans come from the built-in rules until the quota resets.

### Connecting an agent to the hosted site
The MCP server stays on your computer. Set `SAFERUN_URL` to your `https://` address and use an
agent key. See [PHASE_5_CHECK.md](PHASE_5_CHECK.md#3-connect-an-agent).

### Free limits to know
| Limit | Effect |
|---|---|
| Sleeps after 15 minutes without traffic | First visit takes about a minute |
| 750 instance hours per month | Enough for one service |
| 0.1 CPU, 512 MB | Slow, fine for a demo |
| Local files are lost on restart | Why the ledger is in Neon; the fake world counts reset |
| Neon: 1 GB storage, 100 compute hours a month, sleeps after 5 minutes idle | Enough for a demo |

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
