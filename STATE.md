# Project State

Living status of the hackathon build. Updated after every iteration.

## How to run

```bash
cp .env.example .env          # optional: add ANTHROPIC_API_KEY for Claude mode
docker compose up --build -d
```

| Service  | URL                              |
|----------|----------------------------------|
| Frontend | http://localhost:8080            |
| Backend  | http://localhost:8000/api/health |
| API docs | http://localhost:8000/docs       |
| Postgres | localhost:5433 (lernloop/lernloop) |

Tests: `docker compose exec backend pytest -q`

## Iterations (README §9.7)

| # | Component | Status |
|---|-----------|--------|
| 1 | Infrastructure (FastAPI, frontend, Docker) | done |
| 2 | Database (courses, questions, documents) | open |
| 3 | Document ingestion (PDF/PPTX) | open |
| 4 | AI tutor (RAG + sources + verifier) | open |
| 5 | Student feedback (questions, upvotes) | open |
| 6 | Lecturer dashboard (clustering) | open |
| 7 | Material generation (explanatory slide) | open |
| 8 | Approval workflow | open |
| 9 | Exercise mode (graduated hints) | open |

## Current state

- Docker Compose with `db` (pgvector/pg16), `backend` (FastAPI, Python 3.12), `frontend` (nginx, static vanilla JS, proxies `/api` and `/ws`).
- `GET /api/health` reports the AI mode: `claude` when `ANTHROPIC_API_KEY` is set, else `offline`.

## Known limitations

- No `ANTHROPIC_API_KEY` configured locally, so the app runs in offline mode.
