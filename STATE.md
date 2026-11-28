# Project State

Working name: **LernLoop**. The concept is in [README.md](README.md). This file describes what is built, how to run it and how to demo it.

Last updated after iteration 28. Nothing has been pushed yet.

## How to run

```bash
cp .env.example .env            # optional: ANTHROPIC_API_KEY=... enables Claude for all agents
docker compose up --build -d    # dev: docker-compose.override.yml adds live code mounts + auto-reload
```

For a production-like run without the dev override: `docker compose -f docker-compose.yml up --build -d`.

| Service  | URL                                |
|----------|------------------------------------|
| App      | http://localhost:8080              |
| API      | http://localhost:8000/api/health   |
| API docs | http://localhost:8000/docs         |
| Postgres | localhost:5433 (lernloop/lernloop) |

The database is seeded on the first start. Run `docker compose down -v` to wipe and re-seed it; this is also needed after schema changes, because there are no migrations.

**Demo accounts** (password `demo`): `anna`, `ben`, `chris` (students), `prof` (lecturer), `tutor`.
**Course:** `IN0007 Algorithms and Data Structures`, join code `ADS2026`.

**Seeded material** (self-written, English, no third-party copyright):
- PDF lectures *Sorting* (L3) and *Dynamic Programming* (L5)
- PPTX lecture *Shortest Paths* (L6); it is also the slide template
- old exam with official solutions: 4 tasks, 13 subtasks, 75 points
- graded exercise sheet (homework mode)
- lecture recording transcript (L5)
- 9 private questions with anonymous board comments
- tracked problems for anna, ben and chris

## AI modes

The login page and the staff top bar show which mode is active.

| | Claude mode (`ANTHROPIC_API_KEY` set) | Offline mode (no key, the current local setup) |
|---|---|---|
| Model | `claude-opus-5-5`: tool-use loop with structured output, server-side refusal fallback | deterministic offline policy per agent |
| Tutor agent | grounded answer in the chosen persona and style, Claude verifier | extractive answer from the slides, persona framing, lexical verifier |
| Research agent | reads slides, recordings and exam tasks via tools, writes a study note | assembles the note from slide lines, lecturer quotes, the matching exam subtask and warnings |
| Analysing agent | reasons about the gap behind a question, grades exam answers like a corrector | confusion heuristics, key terms and numbers of the official solution |
| Teaching-assistant agent | drafts in the lecturer's style | drafts assembled from slides and the old exam |
| Photo analysis | Claude vision | unavailable (503 with an explanation) |

Guardrails run on both paths. Embeddings are always local: feature hashing into pgvector.

## Demo script

1. **Anna → My focus.**
   - Tracked gaps: "Knapsack: running time", "Why no negative edges with Dijkstra?", "Master theorem".
   - Exam readiness shows Task 3 with the knapsack topic missing.
2. **Anna → *Explain it to me*.**
   - The tutor answers with sources; a source chip opens the slide in the side panel.
   - "📌 Your focus" shows the tutor knows her gap.
3. **Go deeper.** The research agent's note:
   - key ideas from the slide
   - the lecturer's own words from the recording
   - a worked example from the old exam
   - pitfalls
4. **Persona switch.** Switch to *Strict*: the answer ends with the exact notation. Switch to *Study buddy*: a relaxed tone.
5. **Out of scope.** "How do I bake a cake?" gets an honest "not in the material" and a button to ask the teaching team privately.
6. **Exam practice → Task 2 or 3.**
   - "What you need" lists the topics and their status.
   - Answer the subtasks and get points and feedback without the solution.
   - Hints come one at a time; the official solution unlocks afterwards.
   - A wrong answer adds a gap; a correct one closes it (My focus shows "gaps closed").
7. **Ben → Problem board.**
   - Type a private question; the existing knapsack problem is suggested.
   - Open it and comment anonymously (shown as "Student").
8. **Prof → Overview.**
   - Anonymous "Occurring student problems" (students per topic, gaps vs misconceptions), top clusters, heatmap.
9. **Prof → Problem cluster.**
   - Private questions and the board thread; reply as "Teaching team".
   - *Generate explanatory slide* → edit → *Approve & publish*.
   - Askers and commenters get a personal notification.
10. **Prof → Inbox.** Reply privately; only the asker sees it.

## Iterations

| # | Iteration | Status |
|---|-----------|--------|
| 1–9 | MVP (README v1 §9.7): infrastructure, DB/auth, ingestion, RAG tutor, questions, clustering, material agent, approval, exercise mode | done |
| 10–21 | Voice, live signal, mock exam, Feynman/oral, flashcards and plan, misconceptions/digest, photo analysis, study groups, variants, recordings, privacy/a11y, LTI, rate limits | done |
| 22 | Documentation | done |
| 23 | English course and backend; private questions with staff replies; problem board with anonymous comments; upvotes and slide markers removed | done |
| 24 | Agent layer: harness plus tutor, research, analysing and teaching-assistant agents; personas, Go deeper, tracked problems | done |
| 25 | Real exam practice: parsed old-exam tasks, per-subtask grading and feedback, gap lifecycle, readiness, personal focus | done |
| 26 | New English UI: sidebar app shell, focus home, chat with slide side panel, exam practice, problem board, staff overview/inbox/agents | done |
| 27 | Documentation: README (adjusted concept, English) and this file | done |
| 28 | Agent internals hidden: no staff view and no API for harness specs, traces or research notes | done |

## Features by role

### Students (`frontend/pages/student.html`)

- **My focus**:
  - greeting with exam countdown, open topics, closed gaps, flashcards due
  - tracked problems: severity, evidence, *Review slide*, *Explain it to me*, *I've got it*
  - exam readiness per real task, next steps, approved material from the lecturer
- **AI tutor**:
  - persona switch: Tutor, Study buddy, Strict; "More modes soon"
  - answers only from the course material with `[S1]` citations and source chips
  - verification badge, research badge, focus badge
  - follow-ups: *Go deeper*, *Simpler*, *Show an example*
  - homework mode (hints only), voice mode and read-aloud
  - "not covered" answers offer a private question to the teaching team
- **Slide side panel**: document picker, slide or page view, keyboard navigation, search including recording moments ("Recording L5, from 6:20"), live "I'm lost".
- **Exam practice**:
  - real old-exam tasks: required topics with status, given data, per-subtask answers with points and feedback
  - three graduated hints, gated official solution, dictation
  - *Practise a topic* keeps the generated exercises with adaptive difficulty and photo check
- **Problem board**:
  - private questions (with the AI tutor's instant answer and the staff reply)
  - related-problem suggestions while typing
  - anonymous problem clusters with comment threads and linked approved material
- **Study tools**: flashcards (SM-2), countdown plan, knowledge map, Feynman mode, oral exam, study groups.
- **Account**: larger text, high contrast, data export, account deletion.

### Lecturers and tutors (`frontend/pages/lecturer.html`, `frontend/pages/course.html`)

- **Overview**:
  - stats: private questions, waiting replies, students with open gaps, open clusters, pending drafts, time saved
  - anonymous problem overview per topic
  - top clusters, questions per day, comprehension heatmap
- **Problem clusters**:
  - private questions (anonymous) and the board discussion
  - reply in the thread as "Teaching team"
  - generate a slide, exercise or FAQ entry; mark as addressed; re-cluster (comment threads move with their questions)
- **Inbox**: private questions with the tutor's answer; reply privately or mark as handled.
- **Live, Insights**: confusion gauge; misconceptions from clusters, the analysing agent, practice and Feynman mode; weekly digest.
- **Materials & approval**: drafts, publish, reject, unpublish, PPTX export in the lecturer's template, mock exam with coverage matrix, tutorial sheet, task variants.
- **Knowledge base**: upload, preview, homework toggle, learned style profile. Old exams become practice tasks.

## Agent layer

```text
backend/app/agents/
  harness.py     AgentSpec, Tool, Guardrail, RunContext, run(): Claude tool loop | offline policy, guardrails, AgentRun trace
  tools.py       read-only tools: search_lecture, search_exam_tasks, search_recordings, read_slide,
                 get_research_note, get_my_problems, get_student_evidence, get_cluster, get_problem_stats
  guardrails.py  shared checks: citations, lexical support, foreign notation, unknown vocabulary
  tutor.py       chatbot: personas, styles, research notes, student focus; guardrails valid_citations, grounded, no_homework_solution
  research.py    study notes per topic; guardrails lecture_grounded, lecture_notation, no_outside_methods
  analyst.py     observe_question, grade_part, readiness, focus, overview; guardrails no_personal_data, valid_kind,
                 no_solution_leak, consistent_verdict
  assistant.py   teaching assistant: cluster labels, drafts, mock exam, variants; guardrails cites_sources, anonymous
```

With Claude, the analysing agent's observation of a tutor turn runs in the background after the answer is sent. Offline it runs inline.

The agent layer is internal: there is no UI view and no API endpoint for harness specs, run traces or research notes. Traces are still written to the `agent_runs` table for debugging (`docker compose exec db psql -U lernloop -c 'select agent, task, status from agent_runs'`).

## Architecture map

```text
backend/app/
  main.py                   app, lifespan (create_all + seed), routers
  core/                     config, security (JWT), events (WebSocket hub), ratelimit
  models/__init__.py        schema: questions (private, staff reply), cluster_comments, student_problems,
                            research_notes, agent_runs, exam_tasks, exam_attempts, …
  agents/                   the four harnessed agents (see above)
  api/routes/               auth, courses, documents, tutor, problems, questions, clusters, dashboard,
                            exam_practice, materials, exercises, live, dialog, learning, peers, privacy, lti, ws
  services/
    llm.py                  single structured Claude call (verifier, dialogs, photo, prerequisites)
    embedding_service.py    local hashing embeddings, tokenizer (EN/DE), keywords
    document_processor.py   PDF/PPTX/TXT/transcript extraction, chunking, style + accent colour
    rag_service.py          retrieval (IDF, BM25 rerank, query expansion), coverage gate, lexical verification
    clustering_service.py   slide-grounded clustering, priorities (questions + comments), re-clustering
    exam_practice.py        old exam -> tasks/subtasks/solutions/topics, hints
    agent_service.py        material prompts and offline drafts (run through the assistant harness)
    exam_service.py, variant_service.py, exercise_service.py, dialog_service.py,
    learning_service.py, live_service.py, insights_service.py, peer_service.py, export_service.py
  seed/                     English demo course, PDF/PPTX generators, seeding
backend/tests/              pytest suite (separate lernloop_test DB)
frontend/
  index.html                login and course selection
  pages/                    student.html, lecturer.html, course.html (shared sidebar shell)
  js/                       ui (router, icons), auth (shell), focus, tutor, slides, exam, exercises, board,
                            learning, dialog, voice, notifications, lecturer, review, live, insights, course
  css/                      style (design system), student, lecturer (charts, staff views)
```

## Quality

- **Backend tests**: `docker compose exec backend pytest -q`.
  - 105 tests, all passing.
  - Unit and API tests against a real Postgres/pgvector.
  - The Claude paths are covered with a simulated harness loop (`fake_claude` fixture). One test drives the real tool-use loop against a scripted fake client.
  - The tests ignore the local `.env` and always run offline.
- **Lint/format**: `cd backend && uvx ruff check . && uvx ruff format --check .`. Both are clean.
- **Browser end-to-end**: headless Chromium on a freshly seeded database, with screenshots, no console errors. Flows checked:
  - student home
  - tutor answer, source opening in the side panel, Go deeper, strict persona, private hand-off
  - exam task check, hint and solution
  - topic practice
  - problem board suggestion and comment
  - study tools, knowledge map, mobile layout
  - staff overview, cluster reply, slide generation and approval, inbox reply, insights, knowledge base
- **Frontend**: `node --check` on all scripts.

## Known limitations and next steps

- **No API key yet**:
  - Locally everything runs offline.
  - With a key, every agent switches to Claude automatically.
  - The Claude paths are tested only with simulated responses; they have not run against the live API.
- **Gap detection offline** is heuristic: confusion words, repeated questions, key terms and numbers of the official solution. It can over- or under-report. Students can mark problems as solved or reopen them.
- **Exam parsing** expects the "Task N: … (P points)" / "a) …" / "Solution a): …" layout of the seeded exam. Other layouts need Claude or a manual edit.
- **Research notes** are generated on the first "Go deeper" for a topic and cached. There is no automatic refresh after new uploads yet (delete the rows in `research_notes` to regenerate).
- **Anonymity in small courses**: staff see counts per topic, but no k-anonymity threshold is applied yet.
- **Tutor modes**: three personas exist; more are planned.
- **Infrastructure**:
  - token in `localStorage` and `?token=`; production should use httpOnly cookies
  - in-memory WebSocket hub and rate limiter (single process)
  - `create_all` instead of migrations (use Alembic for production)
  - LTI 1.1 only
  - lexical embeddings
- **Voice** needs Chrome or Edge (Web Speech API).
