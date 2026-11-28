# Deploying Delta (Vercel + Railway)

The static frontend runs on **Vercel**. The FastAPI backend, Postgres with pgvector and the upload storage run on **Railway**.

The browser calls the Railway backend directly for REST and WebSocket traffic. Vercel only serves the HTML, CSS and JS. The backend can't run on Vercel because it needs WebSockets, long model calls, a persistent disk and a speech model that is too large for serverless functions.

```text
Browser ──> https://<project>.vercel.app             static frontend (frontend/)
   └──────> https://<backend>.up.railway.app/api, /ws  FastAPI (backend/Dockerfile) ──> Postgres + pgvector
```

Deploy Railway first, because Vercel needs the backend URL.

## 1. Railway: database

1. In a new Railway project, add the **pgvector** template (New → Template → search "pgvector"). Railway's default Postgres image may not ship the `vector` extension; the backend runs `CREATE EXTENSION vector` on startup and fails without it.
2. Note the service name (e.g. `pgvector`). Its `DATABASE_URL` variable is referenced in step 2.

## 2. Railway: backend

1. New → GitHub Repo → this repository.
2. Service settings:
   - **Root Directory:** `/backend`
   - **Config file path:** `/backend/railway.json` (Dockerfile build, health check on `/api/health`, one replica)
3. **Volume:** attach one to the service with mount path `/data`.
4. **Variables:**

   | Variable | Value |
   |---|---|
   | `DATABASE_URL` | `${{pgvector.DATABASE_URL}}` (reference to the database service; `postgres://` URLs are converted automatically) |
   | `STORAGE_DIR` | `/data/storage` |
   | `SECRET_KEY` | a long random string, e.g. `openssl rand -hex 32` (never the dev default) |
   | `SEED_DEMO` | `true` (seeds the demo course and accounts on the first start) |
   | `LLM_PROVIDER` | `auto` |
   | `AWS_REGION` | `eu-west-1` |
   | `AWS_BEARER_TOKEN_BEDROCK` | Bedrock API key |
   | `OPENROUTER_API_KEY` | OpenRouter key |
   | `TUTOR_MODEL`, `ANALYST_MODEL`, `ASSISTANT_MODEL`, `RESEARCH_MODEL`, `DEFAULT_MODEL` | as in your local `.env` |
   | `CORS_ORIGINS` | the Vercel URL from step 3, e.g. `https://delta.vercel.app` (comma-separated for several) |
   | `CORS_ORIGIN_REGEX` | optional, for Vercel preview URLs: `https://delta-[a-z0-9-]+\.vercel\.app` |

5. **Networking:** Generate Domain. This gives the backend URL, e.g. `https://delta-backend-production.up.railway.app`.
6. Check: `https://<backend>/api/health` returns `{"status":"ok","app":"Delta",...}`. The first start builds the image, which includes the speech model, and seeds the demo. Seeding takes about a minute and makes a few model calls.

## 3. Vercel: frontend

The repository root contains `vercel.json`. It sets no framework, serves `frontend/`, and runs `scripts/vercel-build.mjs`.

1. Project settings → General: **Framework Preset** `Other`, **Root Directory** the repository root. Leave the build and output settings to `vercel.json`.
2. Environment variable: `BACKEND_URL` = the Railway URL from step 2.5, without a trailing slash. The build writes it into `frontend/js/config.js`, and the build fails if it is missing.
3. Redeploy. Then put the Vercel URL into `CORS_ORIGINS` on Railway, if you haven't already. Railway redeploys automatically when variables change.

## 4. Smoke test

- Open the Vercel URL. The login page should show the AI mode, e.g. "Bedrock + OpenRouter · Tutor GPT-6.1 Terra · Agents Sonnet 5.5".
- Sign in as `anna` / `demo`, ask the tutor a question, and open a slide in the side panel.
- Sign in as `prof` / `demo`. Live updates (new questions, replies) come over the WebSocket to the Railway host.

If the browser console shows a CORS error, `CORS_ORIGINS` doesn't match the exact Vercel origin. Check the scheme, and that there is no trailing slash.

## Before sharing the link

- **Demo accounts:** all of them use the password `demo`, including the lecturer account `prof`. Anyone with the link can sign in and spend model credit. Change the passwords, or set `SEED_DEMO=false` and create your own accounts.
- **Model budgets:** the OpenRouter key has a spending limit, and the Bedrock key is a hackathon key that may expire. When either stops working, the affected agents fall back to offline mode; the app keeps working.
- **Data:** the Postgres service and the `/data` volume hold all users, questions and uploads. Railway keeps both across redeploys.

## Local development

Nothing changes: `docker compose up --build -d` serves everything on http://localhost:8080. Locally, `frontend/js/config.js` is empty, so the frontend uses the same origin and nginx forwards `/api` and `/ws`.
