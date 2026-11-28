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
| 2 | Database (courses, questions, documents) | done |
| 3 | Document ingestion (PDF/PPTX) | done |
| 4 | AI tutor (RAG + sources + verifier) | open |
| 5 | Student feedback (questions, upvotes) | open |
| 6 | Lecturer dashboard (clustering) | open |
| 7 | Material generation (explanatory slide) | open |
| 8 | Approval workflow | open |
| 9 | Exercise mode (graduated hints) | open |

## Current state

- Docker Compose with `db` (pgvector/pg16), `backend` (FastAPI, Python 3.12), `frontend` (nginx, static vanilla JS, proxies `/api` and `/ws`).
- `GET /api/health` reports the AI mode: `claude` when `ANTHROPIC_API_KEY` is set, else `offline`.
- Full schema in `backend/app/models/__init__.py` (users, courses, enrollments, documents, chunks with pgvector, questions, votes, clusters, materials, notifications, tutor messages, exercises, topic levels, topics, confusion signals, flashcards). Created via `create_all` on startup.
- Auth: bcrypt + JWT bearer tokens (`/api/auth/login|register|me`). Course roles via enrollments (student / tutor / lecturer), join by course code.
- Demo seed on first start: users `prof`, `tutor`, `anna`, `ben`, `chris` (password `demo`), course `IN0007 Algorithmen und Datenstrukturen` (join code `ADS2026`).
- Frontend: login page with demo-user buttons, course list, join/create course.
- Ingestion (`services/document_processor.py`): PDF (PyMuPDF), PPTX (python-pptx incl. speaker notes), TXT/MD. Page/slide numbers preserved per chunk; running headers/footers stripped; long pages split on paragraphs.
- Embeddings (`services/embedding_service.py`): local feature-hashing (word/bigram/char-4-gram, 384 dims, DE/EN stopwords, light stemming). Offline and deterministic; stored in pgvector.
- Style profile learned from slides (language, density, notation, key terms, PPTX template) and shown on the knowledge-base page.
- PDF pages rendered to PNG on demand (`/api/documents/{id}/pages/{n}.png`), cached in storage.
- Demo seed generates real files: 2 PDF lectures (Sortieren, Dynamische Programmierung), 1 PPTX lecture (Kürzeste Wege), Altklausur with solutions, graded exercise sheet (homework mode).
- Frontend: `pages/course.html` knowledge base (upload, preview pages, homework toggle, delete, learned style).
- Tests: separate `lernloop_test` DB, recreated per run (`backend/tests/conftest.py`).

## Known limitations

- No `ANTHROPIC_API_KEY` configured locally, so the app runs in offline mode.
