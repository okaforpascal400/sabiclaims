# SabiClaims

SabiClaims is built on **UnderCover**, the capstone project of Ed Donner's course [AI FDE: The Forward Deployed Engineer & Agentic AI Architect](https://github.com/ed-donner/undercover). The course builds the backend, the handlers' dashboard, the UnderCover Agent that decides claims, its swarm, evaluations, the improver, security and the context layer, week by week. The original repository is [ed-donner/undercover](https://github.com/ed-donner/undercover), and the course's lessons, labs and briefs live there.

A claims platform with AI agents that take claims in over WhatsApp and decide them, and a dashboard where claims handlers watch, check and sign off their work. The demo runs on a fictional travel insurer, UnderCover Travel Insurance, and its data.

**Live:** https://sabiclaims.vercel.app. To look around, open https://sabiclaims.vercel.app/demo or press **View the demo** on the sign-in page: it signs you in for four hours as the Guest Reviewer, a view-only login that sees every page but can't change anything or start the agent's work. The old address, https://undercover-live.vercel.app, redirects here.

**Code:** https://github.com/okaforpascal400/sabiclaims

## What I added

**WhatsApp claims intake.** Customers start a claim by messaging UnderCover on WhatsApp, or in a phone simulator in the dashboard. The UnderCover Intake Agent:

- checks who it's talking to: the customer's phone number must belong to a policyholder, who confirms their date of birth, checked in code, not by the model;
- reads the photos customers send (receipts, carrier notices) and their voice notes;
- screens every message, photo and voice note for hidden instructions before its model sees it;
- asks for what's missing, then shows a summary of the claim with Submit claim and Change something buttons, and only a press of Submit claim puts the claim in the queue;
- later tells the customer the decision, in plain words, from the claim's own record.

**Two checks that stop wrong payouts.** They run in code on every decision before any money moves:

- **The decision check** reads the agent's reason for words that contradict its decision, such as an approval whose reason says "the claim is not payable". Such a decision is referred to a handler, never paid.
- **The waiting-period check** compares a trip delay's length, from the carrier's report, with the waiting period of the customer's plan. An approval under the waiting period is referred to a handler, never paid. A date it can't read is treated as unreadable, never as a short delay.

**An intake evaluation.** Six scripted scenarios (WA-01 to WA-06) play customers to the intake agent: a cancelled flight with a hotel and taxis, a stolen camera with a blurred first photo, an amount that doesn't match the bill, a receipt carrying an instruction to the AI, a number we don't know and the wrong date of birth three times. Each is marked on what the agent did, 49 marks in all. It scored **48 of 49 on the laptop and 47 of 49 on the live deployment**, at about two cents a run.

**The deployment on Google Cloud Run and Vercel**, with controls that keep its cost near zero:

- the backend and the agent are two Cloud Run services in Frankfurt (`europe-west3`), with the context layer as a sidecar beside the agent; images are built on Cloud Build, and every secret lives in Secret Manager;
- the dashboard is on Vercel, which forwards `/api` to the backend;
- the agent is off between demos: `deploy/agent-on.ps1` and `deploy/agent-off.ps1` switch it on (about $0.07 to $0.10 an hour) and off (nothing), and a Cloud Scheduler job switches it off every night at 22:00 in case it's left on; a $5 monthly budget sends alerts.

## How it fits together

```mermaid
flowchart LR
    customer["Customer<br/>(WhatsApp or the phone simulator)"]
    handler["Claims handler<br/>(browser)"]

    subgraph vercel["Vercel"]
        dashboard["Dashboard<br/>React"]
    end

    subgraph cloudrun["Google Cloud Run, europe-west3"]
        backend["Backend<br/>FastAPI"]
        subgraph agentservice["Agent service"]
            agent["UnderCover Agent<br/>claim agents and intake agent<br/>LangGraph"]
            context["Context layer<br/>MCP server (sidecar)"]
        end
        scheduler["Cloud Scheduler<br/>agent off at 22:00"]
    end

    db[("Supabase<br/>Postgres and Auth")]
    models["OpenRouter<br/>models"]

    handler --> dashboard
    dashboard -- "/api" --> backend
    customer --> backend
    backend -- "work: dispatches, intake turns" --> agent
    agent -- "reads and records" --> backend
    agent --> context
    agent --> models
    agent -- "saved progress" --> db
    backend --> db
    scheduler -. "min instances 0" .-> agentservice
```

The backend holds the records and the rules, including both checks. The agent does the work on threads after it answers the backend, saving every step in Postgres so a restart carries on where it stopped. The agent reaches the context layer only inside its own service, at `127.0.0.1:8006`.

## Running it locally

You need [uv](https://docs.astral.sh/uv/), Node.js 22 or later, a [Supabase](https://supabase.com) project and an [OpenRouter](https://openrouter.ai) key.

1. Install the dependencies:

   ```bash
   uv sync
   npm install
   ```

2. Create `.env` in the repo's root with at least:

   ```bash
   OPENROUTER_API_KEY=...            # the models
   DATABASE_URL=...                  # Supabase's session pooler, port 5432
   VITE_SUPABASE_URL=...             # https://<project>.supabase.co
   VITE_SUPABASE_PUBLISHABLE_KEY=...
   UNDERCOVER_API_KEY=...            # a random value of 32 characters or more
   UNDERCOVER_INTAKE_KEY=...         # another one
   ```

   In Supabase Auth, create a user for each handler in `data/handlers.json`, with a password. There's no sign-up.

3. Build the database from `data/`, then start everything:

   ```bash
   npm run seed
   npm run dev
   ```

   This starts the backend on port 8000, the agent on 8080, the context layer on 8006 and the dashboard on http://localhost:5173. Sign in as a handler, for example Dana Whitfield, who can sign off payouts over the $1,000 limit.

4. Try it: on the queue page, start a dispatch to decide the waiting claims. Under WhatsApp, open the Simulator, pick Tyler Brooks (+1 615 555 0169, born 2 August 1995) and send him a claim, or start an intake evaluation.

The checks run with `npm run check`. They start many test workers at once, so on a machine with little memory run the Python tests with `-n 2`, as `docs/PROCESS.md` shows.

## Deploying

`docs/PLAN_CLOUD_RUN.md` describes the deployment step by step: the images, the services and their sizes, every setting and secret, `deploy/deploy.sh`, the on/off scripts, the nightly switch, the budget and the costs. `docs/STATUS.md` describes everything that's built.

## Folders

- `backend/`: the API, the records and the checks
- `agent/`: the claim agents, the intake agent, the dispatcher and the improver
- `context/`: the context layer, data governance's files served over MCP
- `dashboard/`: the handlers' dashboard
- `deploy/`: the Dockerfiles, the Cloud Run services, the Cloud Build config and the scripts
- `data/`: the insurer's data, all fictional
- `docs/`: the specification, the plans and the status
- `labs/`, `guides/`, `setup/`: the course's labs and guides, from the original repository
