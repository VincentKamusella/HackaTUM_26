# Project State

Working name: **LernLoop**. Status of the hackathon build; the idea and architecture are in [README.md](README.md).
Last updated after iteration 22. Nothing has been pushed yet.

## How to run

```bash
cp .env.example .env            # optional: ANTHROPIC_API_KEY=... enables Claude mode
docker compose up --build -d    # dev: docker-compose.override.yml adds live code mounts + auto-reload
```

For a production-like run without the dev override: `docker compose -f docker-compose.yml up --build -d`.

| Service  | URL                                |
|----------|------------------------------------|
| App      | http://localhost:8080              |
| API      | http://localhost:8000/api/health   |
| API docs | http://localhost:8000/docs         |
| Postgres | localhost:5433 (lernloop/lernloop) |

On the first start the database is seeded. Run `docker compose down -v` to wipe it and re-seed.

**Demo accounts** (password `demo`): `prof` (lecturer), `tutor`, `anna`, `ben`, `chris` (students).
**Course:** `IN0007 Algorithmen und Datenstrukturen`, join code `ADS2026`.

**Seeded material** (written for this project, no third-party copyright):
- PDF lectures *Sortieren* (VL 3) and *Dynamische Programmierung* (VL 5)
- PPTX lecture *Kürzeste Wege* (VL 6), which also serves as the slide template
- old exam with solutions
- graded exercise sheet (homework mode)
- lecture transcript (VL 5)
- 9 questions and 6 slide markers from the last week

## AI modes

The health endpoint and the login page show which mode is active.

| | Claude mode (`ANTHROPIC_API_KEY` set) | Offline mode (no key, the current local setup) |
|---|---|---|
| Model | `claude-opus-5-5`, structured outputs, server-side refusal fallback | deterministic, no network |
| Tutor | grounded answer + verifier agent | extractive answer from the slides + lexical verifier |
| Clusters | AI title, summary, learning goal, misconception | slide heading, keywords, lecture goal |
| Material | slide/exercise/exam in the lecturer's style | assembled from slides and old exam |
| Dialogs, grading | in-character Claude | key-point and term coverage |
| Photo analysis | Claude vision | unavailable (503 with explanation) |

Every Claude call goes through `backend/app/services/llm.py`. It returns `None` on any failure (no key, API error, refusal), so each feature falls back to its offline path instead of breaking. Embeddings are always local: feature hashing into pgvector.

## Demo script (README §11)

1. **Upload** (`prof` → Knowledge Base): upload a PDF or PPTX. Pages are extracted and the learned style is shown (language, density, notation, accent color).
2. **Similar questions:** as `anna`, `ben` and `chris`, ask in the *Fragen* tab:
   - "Wann nehme ich Memoization und wann bottom-up?"
   - "Was ist der Unterschied zwischen Memoization und Bottom-up?"
   - "Ist top-down mit Memo schneller als die Tabelle bottom-up?"
   While typing, similar questions are suggested for upvoting.
3. **Tutor with sources:** each answer cites slides ("Folie 6, Vorlesung 5"; click opens the slide) and carries a "✓ geprüft" badge. "Wie funktioniert ein Transformer?" gets an honest "nicht im Kursmaterial".
4. **Dashboard** (`prof`): the new cluster "Top-down: Memoization" appears live. Open it, click *✨ Erklär-Folie erzeugen*, edit, then *✓ Freigeben*. The students get a live notification.
5. **Practice:** *Üben* tab: exercise with graduated hints. *Erklären & Prüfen*: oral exam by voice (Chrome/Edge).

Extras for the pitch:
- *Live* tab plus "😵 Ich bin raus"
- *Probeklausur* with coverage matrix
- *Lernplan* (knowledge map, flashcards, countdown)
- LTI launch from Moodle

## Iterations

All MVP priorities from README §9.7 are done, plus the "Kann" items and most ideas from README §6.

| # | Iteration | Status |
|---|-----------|--------|
| 1 | Infrastructure: FastAPI, static frontend, Docker Compose | done |
| 2 | Database, auth, courses, demo seed | done |
| 3 | Document ingestion (PDF/PPTX/TXT), embeddings, style profile | done |
| 4 | AI tutor: RAG, slide citations, verifier, homework mode | done |
| 5 | Anonymous questions, upvotes, slide markers, WebSockets | done |
| 6 | Clustering and lecturer dashboard (heatmap, timeline) | done |
| 7 | Material agent (slide/exercise/FAQ) and PPTX export | done |
| 8 | Approval workflow and notifications | done |
| 9 | Exercise mode: adaptive difficulty, graduated hints | done |
| 10 | Voice mode (Sprechstunde, dictation, read-aloud) | done |
| 11 | Live confusion signal ("Ich bin raus") | done |
| 12 | Mock exam with coverage matrix, tutorial generator | done |
| 13 | Feynman mode, oral exam simulator | done |
| 14 | Flashcards (SM-2), knowledge map, exam countdown plan | done |
| 15 | Misconception detection, weekly digest | done |
| 16 | Photo error analysis, study-group matching | done |
| 17 | Task variants (Aufgaben-Varianten) | done |
| 18 | Recording transcripts ("Wo hat der Prof das gesagt?") | done |
| 19 | Privacy (export, deletion) and accessibility | done |
| 20 | LMS integration (LTI 1.1 for Moodle/ILIAS) | done |
| 21 | Hardening: rate limits, hermetic tests | done |
| 22 | Documentation: this file, demo script | done |

## Features by role

### Students (`frontend/pages/student.html`)

- **Folien**: rendered PDF pages, PPTX and transcripts as text, keyboard navigation, and semantic search ("Wo wurde das erklärt?") that also finds moments in lecture transcripts ("Aufzeichnung VL 5, ab 6:20"). Buttons for "😵 Ich bin raus", "🤔 Hier verstehe ich nichts" and asking about the current slide.
- **KI-Tutor**:
  - answers only from course material, with `[S1]` citations and source chips
  - verifier badge; honest "nicht im Material" with an option to forward the question anonymously
  - homework mode: hints only for graded tasks
  - explanation styles: simple, analogy, step by step, native language
  - voice "Sprechstunde" (interruptible), read-aloud
- **Fragen**: anonymous questions with urgency, duplicate suggestions (upvote instead of re-asking), immediate tutor answer, live updates.
- **Üben**:
  - topics with Klausurrelevanz and the student's level, adaptive difficulty
  - hints 1–3 revealed by the server one at a time; solution gated
  - grading, dictation, "📷 Foto prüfen" (Claude vision)
- **Erklären & Prüfen**: Feynman mode (confused peer, gap analysis) and oral exam simulator (scores, grade tendency), both with voice.
- **Lernplan**:
  - exam countdown plan with spaced reviews
  - SM-2 flashcards built from the slides
  - knowledge map with prerequisites and "Grundlage fehlt"
  - opt-in study-group matching
- **Neues Material**: approved material, notification bell with live toasts.
- **Header**: larger text, high contrast, "Meine Daten" (JSON export, account deletion).

### Lecturers and tutors (`frontend/pages/lecturer.html`, `frontend/pages/course.html`)

- **Dashboard**: stat tiles (including time saved), priority-ranked problem clusters (slide, exam relevance), questions per day, and a comprehension heatmap per slide.
- **Problem-Cluster**: details with all anonymous questions, learning goal, misconception. Generate an explanatory slide, exercise or FAQ entry; mark a cluster as done; re-cluster.
- **Live**: share of students currently lost, signals per minute, hottest slides.
- **Denkfehler & Digest**: aggregated misconceptions and a weekly digest (HTML preview; SMTP if configured).
- **Material & Freigaben**:
  - drafts with preview in the lecturer's accent color and an editor
  - publish, reject, unpublish
  - PPTX export built on the lecturer's own template
  - mock exam with a learning-goal × Bloom coverage matrix
  - tutorial sheet with a run sheet
  - task variants
- **Knowledge Base**: upload PDF, PPTX, TXT or MD; page preview; homework toggle; learned style profile.

### Platform

- **Auth**: bcrypt + JWT. Course roles come from enrollments. Students never see question authors.
- **Real time**: WebSocket hub per course (`/ws/courses/{id}`). Pushes new questions, votes, cluster changes, published material, presence and live signals.
- **LTI 1.1 launch** (`POST /api/lti/launch`):
  - OAuth1 HMAC-SHA1 signature over the exact URL, timestamp window, nonce replay check
  - maps LMS user and course, then signs the browser in
- **Rate limits**: per-user limits on LLM-backed endpoints; over the limit returns 429 with Retry-After.
- **Privacy**: anonymous questions. Account deletion keeps questions only as unlinked statistics. Study-group matching is opt-in only.

## Architecture map

The system is a modular monolith (README §9).

```text
backend/app/
  main.py                   app, lifespan (create_all + seed), routers
  core/                     config, security (JWT), events (WebSocket hub), ratelimit
  models/__init__.py        full SQLAlchemy schema (pgvector columns)
  schemas/__init__.py       Pydantic request/response models
  api/routes/               auth, courses, documents, tutor, questions, dashboard, materials,
                            exercises, live, dialog, learning, peers, privacy, lti, ws, health
  services/
    llm.py                  Claude client (structured outputs, fallback to None)
    embedding_service.py    local hashing embeddings, tokenizer, keywords
    document_processor.py   PDF/PPTX/TXT/transcript extraction, chunking, style + accent color
    rag_service.py          retrieval (IDF + BM25 rerank), tutor, verifier, homework mode
    clustering_service.py   slide-grounded question clustering, priorities, exam relevance
    agent_service.py        material agent (slide, exercise, FAQ), style brief
    exam_service.py         mock exam, coverage matrix, tutorial sheet
    variant_service.py      task variants
    exercise_service.py     topics, adaptive levels, cloze, grading
    dialog_service.py       Feynman mode, oral exam
    learning_service.py     flashcards (SM-2), knowledge map, study plan
    live_service.py         "Ich bin raus" signals
    insights_service.py     misconceptions, weekly digest
    peer_service.py         photo analysis, study groups
    export_service.py       PPTX export
  seed/                     demo content, PDF/PPTX generators, seeding
backend/tests/              pytest suite (separate lernloop_test DB)
frontend/                   index.html (login), pages/*.html, js/*.js, css/*.css, nginx.conf
```

## Quality

- **Backend tests**: `docker compose exec backend pytest -q`
  - 86 tests, all passing
  - unit tests plus API integration tests against a real Postgres/pgvector
  - the Claude paths are covered with a mocked LLM
  - the tests ignore the local `.env` (always offline)
- **Lint/format**: `cd backend && uvx ruff check . && uvx ruff format --check .` (config in `backend/pyproject.toml`). Both are clean.
- **Browser end-to-end**: every user flow was checked in headless Chromium with screenshots. No console errors on a fresh seed. The flows checked were:
  - tutor
  - questions
  - dashboard
  - generate → publish → notify
  - exercises
  - voice controls
  - live signal
  - mock exam
  - dialogs
  - Lernplan
  - LTI launch
- **IDE support**: a local `backend/.venv` (gitignored) resolves imports: `uv venv backend/.venv && uv pip install -r backend/requirements.txt`.

## Known limitations and next steps

- **No API key yet**: there is no `ANTHROPIC_API_KEY` locally, so the app runs offline. With a key, every AI feature switches to Claude automatically. The Claude code paths are only tested with a mocked LLM; they have not run against the live API yet.
- **Local `.env`**: it was created from `.env.example` with `LTI_SHARED_SECRET=demo-lti-secret` for the LTI demo. It is gitignored.
- **Voice**: speech recognition needs Chrome or Edge (Web Speech API).
- **Session token**: it is stored in `localStorage` and passed as `?token=` for images, downloads and WebSockets. That is fine for the hackathon; production should use httpOnly cookies.
- **Single process**: the WebSocket hub and rate limiter run in memory, which is fine for the monolith. Scaling out needs Redis or Postgres pub/sub.
- **Schema changes**: the schema is created with `create_all`, so there are no migrations. For production, add Alembic.
- **LTI**: only 1.1. LTI 1.3 (OIDC + JWT) would be the production successor.
- **Embeddings**: they are lexical (feature hashing, tuned with IDF, BM25 and slide grounding). A multilingual neural embedding model would improve recall on paraphrases with no shared words.
