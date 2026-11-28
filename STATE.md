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
| 4 | AI tutor (RAG + sources + verifier) | done |
| 5 | Student feedback (questions, upvotes) | done |
| 6 | Lecturer dashboard (clustering) | done |
| 7 | Material generation (explanatory slide) | done |
| 8 | Approval workflow | done |
| 9 | Exercise mode (graduated hints) | done |

### Beyond the MVP (README §6, §10 "Kann")

| # | Feature | Status |
|---|---------|--------|
| 10 | Voice mode (Sprechstunde, dictation, read-aloud) | done |
| 11 | Live confusion signal ("Ich bin raus") | done |
| 12 | Mock exam with coverage matrix, tutorial generator | done |
| 13 | Feynman mode, oral exam simulator | done |
| 14 | Flashcards (SM-2), knowledge map, exam countdown plan | done |
| 15 | Misconception detection, weekly digest | done |
| 16 | Photo error analysis, study-group matching | done |
| 17 | Task variants (Aufgaben-Varianten) | done |
| 18 | Recording transcripts ("Wo hat der Prof das gesagt?") | done |
| 19 | Privacy (data export, account deletion) and accessibility | done |
| 20 | LMS integration (LTI 1.1 launch for Moodle/ILIAS) | done |
| 21 | Hardening: rate limits, hermetic tests | done |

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
- LLM layer (`services/llm.py`): Claude `claude-opus-5-5` via official SDK, structured outputs (`beta.messages.parse`), server-side refusal fallback (`fallbacks="default"`), effort configurable. Returns `None` on any failure so every feature degrades to its offline path.
- RAG tutor (`services/rag_service.py`): IDF-weighted query embedding + pgvector cosine, hybrid BM25 rerank, overview-slide penalty, IDF term-coverage gate for honest "nicht im Material". Answers cite `[S1]` with labels like "Folie 4, Vorlesung 6". Verifier agent (Claude) or lexical verifier (offline) checks every claim; Claude's corrected answer replaces unsupported ones.
- Homework mode: graded assignments get hints only; the tutor points to the lecture slides the task needs instead of the task text.
- Explanation styles: standard, simple, analogy, step-by-step, native language.
- `GET /api/courses/{id}/search` ("Wo hat der Prof das gesagt?") jumps to slide/page.
- Student UI `pages/student.html`: slide viewer (rendered PDF pages, PPTX as text, keyboard nav, search) and tutor chat (source chips open the cited slide, verification badge, "anonym an Lehrende senden" when not covered).
- Questions (`api/routes/questions.py`): anonymous (author never serialized), upvote toggle, top/new/mine sorting, similar-question suggestions (upvote instead of duplicate), "Hier verstehe ich nichts" slide markers, immediate tutor answer attached to each question, staff can mark answered.
- Real-time: WebSocket hub per course (`core/events.py`, `/ws/courses/{id}?token=`), events `question.created|voted|deleted`, `presence` for staff. Client→server message handlers pluggable via `ws.HANDLERS`.
- Clustering (`services/clustering_service.py`): question embeddings are grounded in the course material (mixed with the attached/retrieved topic slide), so paraphrases about the same slide cluster even without shared words. Incremental assignment on every new question + on-demand average-linkage re-clustering. Each cluster maps to slide, chapter, learning goal (from the lecture's "Lernziele" slide), exam relevance (centroid vs. old-exam chunks) and priority (count + votes, urgency, exam relevance). Claude labels clusters (title, summary, learning goal, misconception) at sizes 2/3/5/8/...; offline uses slide heading + keywords.
- Dashboard API + `pages/lecturer.html`: stat tiles, priority-ranked "Wo hängt der Kurs?", grouped-bar timeline (hover tooltip, table view), Verständnis-Heatmap per slide (markers + questions + live signals), cluster detail with all anonymous questions, mark addressed/reopen, live refresh via WebSocket.
- Demo seed includes 9 questions with votes and 6 slide markers spread over the last week (memoization topic left free for the live demo).
- Material agent (`services/agent_service.py`): from a cluster it gathers the questions, the mapped slide, related slides and old-exam tasks plus the style profile (language, Wir-Form, density, notation, typical titles, accent color) and drafts an explanatory slide, an exam-style exercise with 3 graduated hints, or a FAQ entry. Claude path uses structured outputs; offline drafts are assembled from the sources (hint 3 reveals only the start of the solution).
- PPTX export (`services/export_service.py`) uses the lecturer's uploaded PPTX as template (layouts, fonts) or a 16:9 deck in the learned accent color; speaker notes carry the student questions and sources.
- Lecturer UI: generate buttons in cluster detail, "Material & Freigaben" tab with slide preview in the lecturer's accent color, editor (title, bullets, example, notes, hints, solution), PPTX download.
- Approval workflow: drafts are invisible to students (404). Publish/reject/unpublish by staff; publishing marks the cluster addressed and its questions answered, creates notifications (personal "Zu deiner Frage …" for askers) and pushes `material.published` live. Dashboard counts saved minutes.
- Student UI: "Neues Material" feed (slide preview in lecturer accent color, exercises with hints/solution, FAQ, PPTX download), notification bell with live toast.
- Backend linted/formatted with ruff (`backend/pyproject.toml`).
- Exercise mode (`services/exercise_service.py`, tab "Üben"): practice topics = content slides with per-topic Klausurrelevanz (similarity to old-exam chunks) and the student's level. Difficulty follows an adaptive level (1–5): solved without hints → harder, solution needed → easier (applied once per exercise). Claude writes new exam-style tasks; offline: cloze on the slide's key terms (levels ≤2) or old-exam tasks (≥3). Graded homework is never a source. Hints 1–3 (Richtung, Methode, erster Schritt) are revealed one by one by the server; the solution is gated until all hints were used or an answer was checked. Grading by Claude (no solution leak) or term coverage offline.
- Voice mode (`frontend/js/voice.js`, Web Speech API, no backend): mic dictation in tutor and exercises, 🔊 read-aloud per answer/exercise, hands-free "Sprechstunde" loop (listen → ask → speak → listen) that is interruptible (speech start or mic press cancels TTS). Needs Chrome/Edge for recognition.
- Live signal (`services/live_service.py`, `/api/courses/{id}/live`, WS message `{"type":"confusion"}`): students press "😵 Ich bin raus" in the slide viewer (anonymous, 30 s cooldown, tied to the current slide). Lecturer "Live" tab: share of connected students confused in the last 2 min, per-minute chart, hottest slides of the last 10 min; signals also feed the heatmap.
- Mock exam (`services/exam_service.py`, "📝 Probeklausur erzeugen"): tasks in the old exam's style and point scheme (Claude: new tasks weighted towards open problem clusters; offline: old-exam + non-graded exercise tasks). Each task is mapped to its lecture via retrieval, then to that lecture's best learning goal; Bloom level via operator verbs. Coverage matrix (learning goals × Bloom levels) flags uncovered goals.
- Tutorial generator ("👥 Tutoriumsblatt der Woche"): one task per top open cluster (with misconception and tutor hints) plus a timed 90-minute run sheet.
- Dialog modes (`services/dialog_service.py`, tab "Erklären & Prüfen"): Feynman mode – student explains, AI plays a confused peer asking about the most important missing key point, progress bar, final list of gaps/misconceptions with slide links. Oral exam – up to 4 examiner questions (slide + old-exam task), per-answer score and feedback, average and grade tendency. Both work with voice (mic + read-aloud). Claude in-character with structured outputs; offline via key-point coverage.
- Local `backend/.venv` (gitignored) for IDE import resolution: `uv venv backend/.venv && uv pip install -r backend/requirements.txt`.
- Learning tools (`services/learning_service.py`, tab "Lernplan"): cloze flashcards built automatically at ingestion from content slides, reviewed with SM-2 (again/hard/good/easy). Knowledge map: content slides as topics in lecture columns, prerequisite edges (consecutive slides + cross-lecture term mentions, or Claude), mastery from exercise level minus the student's own questions/markers; weak prerequisites of weak topics are flagged "Grundlage fehlt". Exam countdown: topics ranked by exam relevance × gap, weak foundations first, spread over the days until `course.exam_date` with reviews after 3 and 7 days and a mock exam on the last day.
- Insights (`services/insights_service.py`, tab "Denkfehler & Digest"): misconceptions aggregated from Claude's cluster analysis, exercise topics where ≥50 % of attempts end without an own solution, and Feynman-mode findings. Weekly digest (top problems, misconceptions, pending approvals, published material, time saved) as JSON, email-ready HTML preview, and SMTP delivery when `SMTP_HOST` is configured (else 501).
- Photo error analysis (`POST /api/exercises/{id}/photo`, "📷 Foto prüfen"): Claude vision transcribes the handwritten steps and names the first wrong step plus a hint, never the solution. Needs `ANTHROPIC_API_KEY` (offline: 503 with explanation).
- Study groups (`/api/courses/{id}/study-groups`): explicit opt-in (privacy), matches opted-in peers by complementary topic mastery ("kann dir helfen bei" / "du kannst helfen bei"); opt-out removes visibility immediately.
- Task variants (`services/variant_service.py`, "🔁 Varianten" in the materials tab): pick an old-exam/exercise task, get N variants with solution and grading scheme (Claude) or with perturbed data (distinct values, task numbers/labels/exponents untouched), original solution path and points split over sub-tasks (offline). Drafts go through the normal approval.
- Recording transcripts: TXT/MD with `[mm:ss]`/`[hh:mm:ss]` markers are segmented into ~2-minute windows; search, tutor citations and sources read "Aufzeichnung VL 5, ab 6:20". Demo seed includes a self-written transcript of lecture 5.
- Privacy (`/api/auth/me/export`, `DELETE /api/auth/me`, header menu "Meine Daten"): JSON export of everything stored about the user; account deletion keeps questions only as anonymous statistics (author link removed) and deletes chats, attempts, levels, votes, opt-ins.
- Accessibility: header toggles for larger text (A+) and high contrast (◐), remembered per browser; visible keyboard focus; reduced motion honoured. Read-aloud and simple language come from the voice mode and tutor styles.
- LMS integration (`api/routes/lti.py`): LTI 1.1 basic launch at `POST /api/lti/launch` (Moodle/ILIAS "External tool"). OAuth 1.0a HMAC-SHA1 signature check over the exact public URL (nginx forwards host:port and scheme), ±5 min timestamp window, nonce replay protection. Maps LMS user → LernLoop user (Instructor → lecturer, TA → tutor, else student) and `context_id` → course + enrollment, then signs the browser in via the URL fragment. Configure `LTI_CONSUMER_KEY` / `LTI_SHARED_SECRET` (+ `LTI_LAUNCH_URL` behind other proxies). LTI 1.3 would be the production successor.
- Rate limits (`core/ratelimit.py`): per-user sliding window on LLM-backed endpoints (tutor 20/min, dialog 30/min, exercises 15/min, checks 20/min, photo 5/min, generation 10/min, questions 20/min) → 429 with Retry-After.
- Tests: separate `lernloop_test` DB, recreated per run; hermetic against the local `.env` (`backend/tests/conftest.py`).

## Known limitations

- No `ANTHROPIC_API_KEY` configured locally, so the app runs in offline mode.
- A local `.env` (gitignored) was created from `.env.example` with `LTI_SHARED_SECRET=demo-lti-secret` for the LTI demo.
