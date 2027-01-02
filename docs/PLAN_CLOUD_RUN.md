# Plan: UnderCover on Google Cloud Run

UnderCover's backend and agent move to Cloud Run in `europe-west3` (Frankfurt), in the GCP project `undercover-live-pascal`, with the dashboard on Vercel and Supabase staying as the database. Supabase's pooler is in `aws-1-eu-central-1`, also Frankfurt, so every database call stays in one city.

Every `gcloud` command runs with the `undercover` configuration active and names `--project=undercover-live-pascal`. Nothing ever touches the `visapoint-staging` project or the `default` configuration. `deploy/deploy.sh` refuses to run unless the active configuration and project are these two.

## Design

| Part | Where | How |
|---|---|---|
| Backend | Cloud Run service `undercover-backend` | `deploy/backend.Dockerfile`: the `server` dependency group, `backend/`, `data/` and `context/` (seeding an empty database reads it), uvicorn on `$PORT`. Public: the dashboard and Meta's webhook reach it, and it checks sign-ins and keys itself. At most 3 copies, 1 vCPU, 1 GiB. |
| Agent | Cloud Run service `undercover-agent` | `deploy/agent.Dockerfile`: the `runtime` dependency group and `agent/`, uvicorn on `$PORT`. One copy, always on (`min 1 / max 1`), with CPU while no request is open (`cpu-throttling: false`), since it works each dispatch, round, resume and intake turn on a thread after it answers. 0.5 vCPU, 1 GiB: the worker used about 370 MB in a dispatch. It had 0.75 vCPU until December 31, 2026, when the Copilot came in beside it. `deploy/agent-off.ps1` lets it scale to zero between demos (see Turning the agent on and off). Public at the network level; every request but the health check needs the app's key, which the agent checks itself in the `Authorization` header Cloud Run's own sign-in would use. |
| Context layer | A sidecar in `undercover-agent` | `deploy/context.Dockerfile`: the `context` dependency group and `context/`, `python -m context` on `127.0.0.1:8006`, exactly as on the laptop. It has no port of its own, so only the agent's container can reach it. Neither waits for the other to start: the agent reaches the context layer only when a run builds its claim agents, and a run that finds it down stops with "The context layer isn't answering". 0.25 vCPU, 256 MiB. No code changes. |
| Copilot | A sidecar in `undercover-agent`, and the Cloud Run service `undercover-demo-copilot` | Live since December 31, 2026. The handlers' Copilot is a second sidecar in the agent's service, 0.25 vCPU and 512 MiB, on and off with it. The public demo's is a private service of its own, which only the queue may call and which works with the agent off (`docs/PLAN_COPILOT.md`). |
| Dashboard | Vercel | `npm run build`, with a rewrite of `/api/*` to the backend, so the browser calls the dashboard's own origin and the backend needs no CORS. |
| Database | Supabase | The backend on the session pooler (port 5432), the agent on the transaction pooler (port 6543). See the connection budget below. |
| Images | Cloud Build | `deploy/cloudbuild.yaml` builds all three in parallel on Google's machines, never on the laptop, and pushes them to Artifact Registry `europe-west3-docker.pkg.dev/undercover-live-pascal/undercover/{backend,agent,context}`, tagged with the commit. |

**The slim dependency lists are the groups that already exist in `pyproject.toml`.** None of them holds a notebook package:
- `server`: the backend's packages, uvicorn included
- `runtime`: exactly what the agent imports, plus uvicorn through `bedrock-agentcore`
- `context`: the context layer's three packages

`npm run check:server`, `check:runtime` and `check:context` prove each part imports with only its group. `check:runtime` now also imports uvicorn, which the agent's image starts.

**Deployed, the app never falls back to SQLite.** Cloud Run sets `K_SERVICE` in every service, as Lambda sets `AWS_LAMBDA_FUNCTION_NAME`. With either set and no `DATABASE_URL`, the backend raises `NO_DATABASE_URL` when it opens the database. On Cloud Run that is as it starts, so a revision without the database never serves a request; on Lambda, where nothing runs at startup, it is every request.

**Connection budget.** The backend keeps up to 4 connections per copy, so 3 copies use up to 12 on the session pooler, where each one holds a database connection. The agent's 4 go through the transaction pooler instead. Its checkpoints already run with prepared statements off, as they do on AgentCore Runtime, so they stay outside the session pooler's limit. That limit is 15 on Supabase's smallest plans, and the laptop's `npm run dev` and `npm run seed` also use it.

**What a restart costs.** The agent's work runs on threads in its one process, and every step is saved in Postgres.
- A deploy or a restart of the agent stops the work in progress.
- The run looks "running" until the next start finds it quiet (5 minutes), and the next dispatch carries its claims on from their last saved step.
- Deploy only when no work is going on.

## Settings and secrets

The secrets go into Secret Manager by hand (Phase 2), never through a file in the repo. Each service's own account reads only its own secrets.

| Setting | Backend | Agent | Kind | Value |
|---|---|---|---|---|
| `DATABASE_URL` | yes | — | secret `undercover-database-url` | Supabase session pooler, port 5432: the live project's, never `.env`'s |
| `DATABASE_URL` | — | yes | secret `undercover-agent-database-url` | Supabase transaction pooler, port 6543 |
| `OPENROUTER_API_KEY` | yes (the judge) | yes | secret `undercover-openrouter-api-key` | the OpenRouter key |
| `UNDERCOVER_API_KEY` | yes | yes | secret `undercover-api-key` | a new random key for production, not the laptop's |
| `UNDERCOVER_INTAKE_KEY` | yes | yes | secret `undercover-intake-key` | a new random key for production |
| `VITE_SUPABASE_URL` | yes | — | plain | the Supabase project's address |
| `UNDERCOVER_AGENT` | yes | — | plain | `https://undercover-agent-<project number>.europe-west3.run.app` |
| `UNDERCOVER_COPILOT` | yes | — | plain | `UNDERCOVER_AGENT`'s address and `/copilot` |
| `UNDERCOVER_AGENT_SERVICE` | yes | — | plain | `projects/undercover-live-pascal/locations/europe-west3/services/undercover-agent` |
| `UNDERCOVER_API` | — | yes | plain | `https://undercover-backend-<project number>.europe-west3.run.app` |
| `UNDERCOVER_CONTEXT` | — | not set | — | the default, `http://127.0.0.1:8006/mcp`, is the sidecar |
| `MODEL_NAME`, `FREE_MEDIA_MODEL` | optional | optional | plain | only on the free route |
| `LANGFUSE_SECRET_KEY`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_BASE_URL` | — | optional (Phase 6) | secrets | tracing |
| `WHATSAPP_*` (four) | optional (Phase 6) | — | secrets | without them, the phone simulator stays on |
| `K_SERVICE`, `PORT` | set by Cloud Run | set by Cloud Run | — | — |

The Copilot's container is given `UNDERCOVER_API`, the agent's `DATABASE_URL` and `OPENROUTER_API_KEY`, and nothing else. `docs/PLAN_COPILOT.md` has the demo's Copilot's settings and the key that signs Copilot passes.

These stay unset, as on the laptop today: `UNDERCOVER_AGENT_RUNTIME`, `UNDERCOVER_COPILOT_RUNTIME`, `UNDERCOVER_GATEWAY_URL`, `UNDERCOVER_MEMORY_ID` and every `AGENTCORE_CREDENTIAL_*`. Those are AgentCore's, and without them the agent calls the context layer directly and reads its keys from its environment.

Vercel's environment: `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`. `VITE_HIDE_COPILOT=true` was there until December 31, 2026, when the Copilot went live; set again and deployed, it hides the sidebar.

A Cloud Run URL is `https://<service>-<project number>.<region>.run.app`, so `deploy.sh` works out both services' URLs before either exists.

## Phases

### Phase 1: The code (this branch, `cloud-run`)

- [x] `deploy/backend.Dockerfile`, `deploy/agent.Dockerfile` and `deploy/context.Dockerfile`, each installing only its own dependency group with `uv sync --frozen`.
- [x] `.dockerignore` and `.gcloudignore`, so `.env`, `*.db`, `.venv`, `node_modules` and the tests never leave the laptop or enter an image.
- [x] `deploy/agent-service.yaml`: the agent with the context layer as its sidecar, one copy, CPU always on, 1 vCPU in all (0.75 the agent, 0.25 the context layer), `/ping` as its startup probe. `deploy/backend-service.yaml`: the backend, up to 3 copies, 1 GiB, `/api/health` as its startup probe. Each names its own secrets, and both are deployed the same way, with `gcloud run services replace`.
- [x] `deploy/cloudbuild.yaml`: the three images, built in parallel on Cloud Build.
- [x] `deploy/deploy.sh`: checks the Supabase address is the live project's, the gcloud configuration and project, the clean checkout and that each secret the service files name has an enabled version; creates the repository and the two service accounts if missing, letting each read only its own service's secrets; builds; fills in each service file and deploys the agent, then the backend. The region, repository and service names are written there alone. Not run yet.
- [x] `VITE_HIDE_COPILOT=true` leaves the Copilot's sidebar out of every page (`copilotShown()` in `dashboard/src/copilot.ts`), tested in `Copilot.test.tsx`.
- [x] Deployed on Cloud Run or Lambda without `DATABASE_URL`, the backend refuses to open the database (`backend/database.py`), so on Cloud Run it doesn't start, tested in `test_database.py`.
- [x] `deploy/tests/test_deploy.py` checks that each image installs only its group, that `deploy.sh` fills in every `${...}` the service files leave, the agent's scaling and the sidecar's missing port, and the ignore files. The images run as a user that isn't root.
- [x] `npm run check:server`, `check:runtime` (now importing uvicorn) and `check:context` pass.

### Phase 2: Accounts and secrets (by hand)

- [x] Check: `gcloud config configurations list` shows `undercover` active, and `gcloud config get-value project` shows `undercover-live-pascal`. In Git Bash on Windows, gcloud needs `CLOUDSDK_PYTHON` set to its bundled `platform/bundledpython/python.exe`, or it finds the Microsoft Store's stand-in for Python.
- [x] Create each secret from the table, its value given on standard input so it never sits in a file or the shell's history: `gcloud secrets create <name> --project=undercover-live-pascal --replication-policy=automatic --data-file=-`. The OpenRouter key is `.env`'s `OPENROUTER_API_KEY_CLOUD`, and the agent's database address is the live project's, never `.env`'s, with port 6543.
- [x] Generate new `undercover-api-key` and `undercover-intake-key` values for production. They are only in Secret Manager: `gcloud secrets versions access latest --secret=undercover-api-key` reads one when a check needs it.
- [x] Give Cloud Build's service account `roles/artifactregistry.writer` and `roles/logging.logWriter` if the first build is refused. It wasn't.
- [x] `gcloud secrets list --project=undercover-live-pascal` shows the five secrets.
- [x] Later, for the demo login: `undercover-demo-pass-key`, a fresh random value that only Secret Manager holds, which the backend signs demo passes with. `undercover-guest-password` holds the guest's Supabase password, changed to a random one that nothing reads, so the old one can't be used. Before the backend that reads `handlers.view_only` went out, the live database got the column by hand: `ALTER TABLE undercover.handlers ADD COLUMN view_only boolean NOT NULL DEFAULT false`, then `true` for HND-04.

### Phase 3: Build and deploy

- [x] `npm run seed` against Supabase, once, so the backend finds a seeded database. Not needed: the laptop's app already runs on it.
- [x] `VITE_SUPABASE_URL=<address> bash deploy/deploy.sh` builds on Cloud Build and deploys both services, leaving the agent on: run `deploy/agent-off.ps1` afterwards.
- [x] `curl <backend>/api/health` answers `{"status":"ok"}`, and `GET /api/claims` with the agent's key in `X-API-Key` reads the claims from Supabase.
- [x] `curl <agent>/ping` answers `Healthy`, and the context layer's log shows it serving on 127.0.0.1:8006. The `health` operation, posted to `/invocations` with the key, answers `{"healthy": true}` once the agent has opened its database pool.
- [x] `curl -X POST <agent>/invocations` without the key is refused.
- [ ] The backend's logs show no SQLite, and Supabase shows at most 4 connections per backend copy on the session pooler.
- [x] If Cloud Run accepts a smaller sidecar, trim its CPU to cut the always-on cost. The agent is 0.75 vCPU and 1 GiB and the context layer 0.25 vCPU and 256 MiB: 1 vCPU in all is the least Cloud Run allows, as it refuses "Total cpu < 1 ... with concurrency > 1".

### Phase 4: The dashboard on Vercel

- [x] `vercel.json` with `buildCommand: npm run build`, `outputDirectory: dashboard/dist`, `installCommand: npm ci --ignore-scripts` (the `prepare` script's lefthook and Playwright have no place on Vercel) and a rewrite of `/api/:path*` to `https://undercover-backend-902517083775.europe-west3.run.app/api/:path*`. Every other path falls back to `index.html`, so a link like `/claims/CLM-1001` opens the app. `.vercelignore` uploads only `dashboard/`, `package.json`, `package-lock.json` and `vercel.json`, never `.env`.
- [x] Vercel's environment: `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, `VITE_HIDE_COPILOT=true`, for production, set with `vercel env add <name> production`. The built `copilotShown()` returned false. `VITE_HIDE_COPILOT` was removed on December 31, 2026, and production deployed again, so the sidebar shows.
- [x] The project `undercover-live` on the personal Hobby scope `okafor-pascals-projects`, linked with `vercel link` (its `.vercel/` is in `.gitignore`) and deployed with `npx vercel deploy --prod --scope okafor-pascals-projects`. No Git repository is connected, so nothing deploys on a push. It serves at `https://undercover-live.vercel.app`, and `/api/health` there answers `{"status":"ok"}` from the backend.
- [x] Later, the public name SabiClaims: `https://sabiclaims.vercel.app` is the project's main address, added with `vercel domains add sabiclaims.vercel.app undercover-live`, and `vercel.json` redirects every path on `undercover-live.vercel.app` to it with a 308. The Vercel project, the Cloud Run services and the code keep the name UnderCover.
- [ ] Supabase Auth, under Authentication, URL Configuration: Site URL `https://sabiclaims.vercel.app`, and add `https://sabiclaims.vercel.app/**` to the redirect URLs, keeping `http://localhost:5173/**` for the laptop. Handlers sign in with an email and password, which sends them nowhere, so sign-in works without it; the Site URL is where Supabase's own emails, such as a password reset, send people.
- [x] Signing in as a handler shows the queue, now with the Copilot's sidebar. Checked as Okafor Pascal (HND-05) on January 2, 2027.

### Phase 5: End to end

- [ ] A dispatch at N=3 from the queue page decides the waiting claims; the run finishes.
- [ ] Tyler Brooks (WA-01) in the phone simulator files his claim, and a dispatch decides CLM-1902.
- [ ] A restart of the agent's revision during a dispatch: the next dispatch carries the claims on.
- [ ] The cost from the backend's records and the OpenRouter key's usage.

### Phase 6: Optional

- [ ] Langfuse keys for tracing.
- [ ] WhatsApp's four settings, with Meta's webhook at `<backend>/api/whatsapp/webhook`.

## Cost

The agent is the main cost, and only while it's on. On, its one instance has 1 vCPU and 1.75 GiB, 512 MiB of it the Copilot's (up to half a cent an hour), billed every second at Cloud Run's instance-based rates: $0.000018 a vCPU-second and $0.000002 a GiB-second in Tier 1, about 40% more in Tier 2, where Frankfurt is. That is about $0.07 to $0.10 an hour, or $55 to $75 a month left on. The free tier, 240,000 vCPU-seconds and 450,000 GiB-seconds a month, is counted at Tier 1 prices, so in Frankfurt it covers the first 47 hours or so each month, not the 66 it would in a Tier 1 region. The Copilot doesn't shorten them: the vCPU runs out first, and it shares the one there. Off, it costs nothing; the backend scales to zero between requests too, and the secrets, the images in Artifact Registry and Cloud Build's uploads cost well under a dollar a month.

### Turning the agent on and off

Two PowerShell scripts set how many copies of the agent stay running. Both call `deploy/agent-scale.ps1`, which refuses unless gcloud's active configuration is `undercover` and its project `undercover-live-pascal`, sets the agent service's minimum with `gcloud run services update --min-instances`, and says what it is now.

- `deploy/agent-on.ps1` keeps one copy running, ready for a dispatch. Run it a minute before a demo: the copy starts in about 20 seconds.
- `deploy/agent-off.ps1` lets the agent scale to zero, so it costs nothing while idle. Run it after the demo.

While it's off, start no dispatch, round or intake turn. A request still starts a copy, but Cloud Run may stop a copy no request is using, and the agent's work runs on threads after it answers, so a run could be cut short; it would be stopped by the app as "The agent stopped answering" and finished by the next dispatch. `deploy.sh` deploys the agent on, as `deploy/agent-service.yaml` says (`minScale: "1"`).

### The nightly switch and the budget

So the agent can't stay on if `agent-off.ps1` is forgotten, the Cloud Scheduler job `undercover-agent-off` (in `europe-west3`) sets its minimum copies to 0 every day at 22:00 Africa/Lagos (`0 22 * * *`, 21:00 UTC). It sends `PATCH https://run.googleapis.com/v2/projects/undercover-live-pascal/locations/europe-west3/services/undercover-agent?updateMask=template.scaling.minInstanceCount` with `{"template":{"scaling":{"minInstanceCount":0}}}`, the Cloud Run Admin API's own update, as the service account `undercover-agent-off`, with an OAuth token for `cloud-platform`. That account can do two things and nothing else: the custom role `undercoverAgentScaler`, which holds only `run.services.update`, granted on the agent's service alone, and `roles/iam.serviceAccountUser` on the agent's runtime account `undercover-agent`, since rolling out a revision acts as it. gcloud's `scheduler jobs create http` doesn't offer PATCH, so the job was created through Cloud Scheduler's REST API (`POST https://cloudscheduler.googleapis.com/v1/projects/undercover-live-pascal/locations/europe-west3/jobs`).

- Run it by hand: `gcloud scheduler jobs run undercover-agent-off --project=undercover-live-pascal --location=europe-west3`. Its last attempt shows in `gcloud scheduler jobs describe` (an empty `status` is a success) and in the logs as `AttemptFinished` with status 200.
- Tested once while the agent was off: Cloud Run answered 200, the audit log shows the update by `undercover-agent-off`, and the minimum stayed 0, with no new revision, since nothing changed. Its first night with the agent on is the first time it rolls out a revision.
- Pause it with `gcloud scheduler jobs pause undercover-agent-off ...` for a demo that runs past 22:00, and `resume` it after.

The billing account's budget "UnderCover Live", limited to this project, is $5 a month, with emails at 50%, 90% and 100% of it. A budget only warns; the nightly switch is what stops the spending.

At worst, the agent stays on from a start just after 22:00 until 22:00 the next day: 24 hours, about $1.75 to $2.40. Left on and forgotten every day, it could still run all month, about $50 to $70 after the free tier, but the budget's emails would come at $2.50, $4.50 and $5.00. Off, the project costs under a dollar a month; the job is free among the first three Cloud Scheduler jobs on the billing account, and $0.10 a month after.

### The daily database keep-alive

Supabase pauses a free project after a week with no activity, which would take the live site down until someone restores it by hand. The Cloud Scheduler job `undercover-database-keepalive` (in `europe-west3`) calls `GET https://undercover-backend-902517083775.europe-west3.run.app/api/health/database` every day at 06:00 Africa/Lagos (`0 6 * * *`, 05:00 UTC). The route runs one real query, a count of `undercover.handlers` through the backend's own pool, and answers `{"status":"ok","database":"ok"}`, or 503 when the database can't be reached; it gives back nothing it read. It's open, like `/api/health`, so the job carries no identity: no service account, no OIDC or OAuth token and no role, which is the least privilege there is. If an attempt fails, such as on a cold start that times out, it retries up to 3 times, 30 seconds apart at first, each attempt given 60 seconds. Cloud Run's startup probe keeps to `/api/health`, which needs no database, so a database outage never stops the backend starting.

- Run it by hand: `gcloud scheduler jobs run undercover-database-keepalive --project=undercover-live-pascal --location=europe-west3`. An empty `status` in `gcloud scheduler jobs describe` is a success, and the backend's request log shows the call, with the user agent `Google-Cloud-Scheduler`.
- Tested once: the job's status came back empty, and the backend logged `GET /api/health/database` from `Google-Cloud-Scheduler` answering 200 in 28 ms.
- It's the second of the billing account's three free Cloud Scheduler jobs, so it costs nothing, and the backend, which scales to zero, wakes for well under a second of CPU a day.
