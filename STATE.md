# Project State

Working name: **Delta**. The concept is in [README.md](README.md). This file describes what is built, how to run it and how to demo it.

Last updated after iteration 35.

## How to run

```bash
cp .env.example .env            # optional: AWS Bedrock credentials (or ANTHROPIC_API_KEY) enable the models
docker compose up --build -d    # dev: docker-compose.override.yml adds live code mounts + auto-reload
```

For the public deployment (Vercel frontend, Railway backend) see *Deployment* in [README.md](README.md#8-architecture): `vercel.json`, `backend/railway.json` and the environment variables.

For a production-like run without the dev override: `docker compose -f docker-compose.yml up --build -d`.

| Service  | URL                                |
|----------|------------------------------------|
| App      | http://localhost:8080              |
| API      | http://localhost:8000/api/health   |
| API docs | http://localhost:8000/docs         |
| Postgres | localhost:5433 (delta/delta) |

The database is seeded on the first start. Run `docker compose down -v` to wipe and re-seed it; this is also needed after schema changes, because there are no migrations.

**Demo accounts** (password `demo`): `anna`, `ben`, `chris` (students), `prof` (lecturer), `tutor`.
**Courses:** `IN0007 Algorithms and Data Structures` (join code `ADS2026`) and `MW0001 Thermodynamics I` (join code `THERMO26`). All demo users are enrolled in both.

**Seeded material** (self-written, English, no third-party copyright):
- PDF lectures *Sorting* (L3) and *Dynamic Programming* (L5)
- PPTX lecture *Shortest Paths* (L6); it is also the slide template
- old exam with official solutions: 4 tasks, 13 subtasks, 75 points
- graded exercise sheet (homework mode)
- lecture recording transcript (L5)
- 9 private questions with anonymous board comments
- tracked problems for anna, ben and chris

## AI modes

The login page and the staff top bar show which mode and which models are active. `LLM_PROVIDER=auto` (default) picks
Amazon Bedrock when boto3 finds AWS credentials, otherwise the Claude API when `ANTHROPIC_API_KEY` is set, otherwise
offline. `LLM_PROVIDER=bedrock|anthropic|offline` forces one.

**Models on Amazon Bedrock** (region `AWS_REGION`, default `eu-west-1`; each configurable in `.env`):

| Agent | Setting | Default model |
|---|---|---|
| Tutor agent (chatbot) | `TUTOR_MODEL` | `global.openai.gpt-6.2-sol` (GPT-6.2 Sol; from eu-west-1 only the global profile exists) |
| Analysing agent and exam grader | `ANALYST_MODEL` | `eu.anthropic.claude-opus-5-5` (Claude Opus 5.5, EU profile) |
| Teaching-assistant agent | `ASSISTANT_MODEL` | `eu.anthropic.claude-opus-5-5` |
| Research agent | `RESEARCH_MODEL` | `openrouter:anthropic/claude-opus-5.5` (Claude Opus 5.5 via OpenRouter, needs `OPENROUTER_API_KEY`; without it the role falls back to `DEFAULT_MODEL`) |
| Tutor verifier, study tools, photo analysis | `DEFAULT_MODEL` | `eu.anthropic.claude-opus-5-5` |

Any `*_MODEL` can be set to `openrouter:<model id>` to run that agent on OpenRouter (`services/openrouter.py`, OpenAI-compatible Chat Completions with tools and strict `response_format`).

**Hackathon account note.** The team's Bedrock key works only in `eu-west-1`, and the account policy `hackatum-student-bedrock-models` denies Opus, Sonnet and GPT-6.x. Among Claude/OpenAI models only `eu.anthropic.claude-haiku-5-5` is allowed. The team's OpenRouter key also has a model guardrail (only `openai/gpt-6.1-terra`, `openai/gpt-6-luna`, `anthropic/claude-sonnet-5.5`, `anthropic/claude-haiku-5.5`) and a $10 limit. The local `.env` therefore runs the tutor on `openrouter:openai/gpt-6.1-terra`, the analysing and teaching-assistant agents on `openrouter:anthropic/claude-sonnet-5.5`, and the low-cost Haiku 5.5 on Bedrock for the research agent (notes are generated once per topic and cached) and `DEFAULT_MODEL` (tutor verifier, study tools, fallback for OpenRouter roles without a key). Live-checked with `scripts.bedrock_smoke` and a real tutor question (cited answer, LLM verification passed).

Credentials come from the default boto3 chain. Put them in `.env` so the backend container sees them:
`AWS_BEARER_TOKEN_BEDROCK` (Bedrock API key) or `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` (`/ AWS_SESSION_TOKEN`).
Then run `docker compose up -d --force-recreate backend`. Check the setup live with `docker compose exec backend python -m scripts.bedrock_smoke` (one call per agent model, Bedrock or OpenRouter, plus a tool call on the tutor model). Calls go through the Bedrock Converse API (`services/bedrock.py`):
client-side tools for the agent loop, JSON-schema structured output (strict mode for OpenAI models; schema in the prompt
if a model rejects it), Pydantic validation, and the offline policy on any error. The tutor's answers are checked
by a different model (the verifier runs on `DEFAULT_MODEL`).

| | Model mode (Bedrock or Claude API) | Offline mode (no credentials) |
|---|---|---|
| Model | tool-use loop with structured output; per-agent models on Bedrock, `LLM_MODEL` for all agents on the Claude API | deterministic offline policy per agent |
| Tutor agent | grounded answer in the chosen persona and style, model verifier | extractive answer from the slides, persona framing, lexical verifier |
| Research agent | reads slides, recordings and exam tasks via tools, writes a study note | assembles the note from slide lines, lecturer quotes, the matching exam subtask and warnings |
| Analysing agent | reasons about the gap behind a question, grades exam answers like a corrector | confusion heuristics, key terms and numbers of the official solution |
| Teaching-assistant agent | drafts in the lecturer's style | drafts assembled from slides and the old exam |
| Photo analysis | vision on the default model | unavailable (503 with an explanation) |

Guardrails run on both paths. Embeddings are always local: feature hashing into pgvector.

## Demo script: knowledge map and error diagnosis (iteration 29)

1. **Ben → Thermodynamics I → Exam practice → Task 1.** Under the task: *Solved it on paper? Upload your solution*.
2. **Demo sample B · knowledge gap → Analyse.** Step 2 is marked wrong ("ΔU over the cycle = Q_in"). The cause on the map: *First law for cycles → Integrals → Closed integral of a state function*.
3. **Show on my knowledge map.** Full-page open map: exam topics left, skills right, all connected. Gap paths are red; the selected gap lights up its whole chain (First law for cycles → Integrals → Closed integral) and everything else fades. Drag to pan, wheel to zoom; the detail drawer slides in from the right. Side panel: "In short" with slide chips, also needed for, typical mistake, why it is marked, reflection, check question.
4. **Answer the check question** ("zero, U is a state function …"). The gap closes, the map turns back.
5. **Samples A and C.** A: no error, linked nodes mastered. C: calculation slip, explicitly *no* knowledge gap.
6. **Prof → Knowledge map.** Same map: atoms show "n students with this gap", topics and concepts the number of open gaps below them.
7. ADS works the same: Task 1 sample B (log_2(4) = 4/2: right result, wrong reasoning) → *Running time analysis → Master theorem → Logarithms → Evaluating log_b(a)*; Task 4 sample B (BFS order instead of smallest d(v)).

Offline, the diagnosis matches the typed steps against the typical mistakes stored in the map (badge "offline patterns"). Photos need Claude (503 offline). With `ANTHROPIC_API_KEY`, Claude transcribes text, photo or PDF and picks the deepest node; nodes outside the map or confidence < 0.6 are only marked at topic level.

## Demo script: one loop from knowledge base to class view (iteration 35)

1. **Prof → Knowledge map → Build from knowledge base.** The panel lists what the knowledge base holds. Type what else belongs to the course ("also the second law from Baehr & Kabelac, and the school maths students lack") → *Build draft*. The research agent outlines the extra sources, the map gets the missing nodes as a **draft** (dashed, staff only). Edit, add or delete nodes, then *Publish to students*: this is the base map every student starts from.
2. **Chris → AI tutor.** "For the thermal efficiency I have to multiply 3/4 by 2/5. I added the denominators and got 6/9 …". A few seconds after the answer the card **Knowledge map** appears: what the agent thinks the real problem is, and where it filed it. The map had no such node, so it says "This was not on the knowledge map yet. I added it for you under First law for cycles › Thermal efficiency › Multiplying fractions".
3. **Yes, that's it / No, not really.** "No" takes the entry back. "Yes" keeps it; *Show on my map* opens the node: explanation, the chat message it came from, check question.
4. **Ben / Anna → Knowledge map.** They do not see the new node. If the agent finds the same mistake with them, it is filed on the same node and appears for them too.
5. **Prof → Knowledge map.** Every node shows the share of students stuck on it ("1 of 3 students · 33 %") and on anything below it. *Review new nodes* jumps to "Multiplying fractions": why it was added, anonymous example, *Add to the map for everyone* / *Merge* / *Reject*.

## Demo script (iterations 1–27)

*My focus* was removed in iteration 29; steps 1 and the "gaps closed" hint in step 6 no longer apply. Tracked problems are still recorded.

1. **Anna → My focus.**
   - Tracked gaps: "Knapsack: running time", "Why no negative edges with Dijkstra?", "Master theorem".
   - Exam readiness shows Task 3 with the knapsack topic missing.
2. **Anna → *Explain it to me*.**
   - The tutor answers with sources; a source chip opens the slide in a popup.
   - "📌 Your focus" shows the tutor knows her gap.
3. **Go deeper.** The research agent's note:
   - key ideas from the slide
   - the lecturer's own words from the recording
   - a worked example from the old exam
   - pitfalls
4. **Persona switch.** Switch to *Strict*: the answer ends with the exact notation. Switch to *Study buddy*: a relaxed tone.
5. **Not in the material.** A question the course does not cover (e.g. the Coriolis force in a course without slides on it) is explained anyway, with one sentence saying it is not in the uploaded material, the badge *Not from your course material* and a button to ask the teaching team privately.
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
| 29 | Concept map down to atomic skills (DAG), focus-map UI, solution upload with error diagnosis and root-cause path, check questions close gaps, second course Thermodynamics I, research-bundle import (Claude), analysis agent with proposed map nodes, KaTeX formulas, "My focus" removed (app starts on the AI tutor) | done |
| 30 | Amazon Bedrock backend with per-agent models; Bedrock API key detection | done |
| 31 | OpenRouter backend for single agents (`openrouter:` models); research agent on Claude Opus 5.5 via OpenRouter, other agents on Haiku 5.5 under the hackathon account policy | done |
| 32 | Renamed to Delta; deployment: static frontend on Vercel (`vercel.json`, `BACKEND_URL`), backend + pgvector + volume on Railway (`backend/railway.json`), configurable CORS, `$PORT` | done |
| 33 | Study Pal MVP: Tutor/Study Pal switch in the AI tutor; silent analysing-agent check per explanation, four-step repair ladder, peer-voice guardrails, truthful summary, private gap signals (`agents/study_pal.py`, `/study-pal` API) | done |
| 34 | One chatbot, one harness: Tutor and Study Pal as modes of the same agent (`agents/chatbot.py`), one API and one chat history, mode selector from `/tutor/modes`, *Explain it back* hand-off, KaTeX in chat answers | done |
| 35 | One loop: lecturer builds the base map from the knowledge base (plus a free-text wish list for the research agent) as a draft, edits and publishes it; the tutor chat files gaps on the map (existing node or a new proposed one) and the student confirms or rejects them in the chat; staff map with class shares per node and review of new nodes | done |

## Features by role

### Students (`frontend/pages/student.html`)

- **My focus** (removed in iteration 29; the student app starts on the AI tutor):
  - greeting with exam countdown, open topics, closed gaps
  - tracked problems: severity, evidence, *Review slide*, *Explain it to me*, *I've got it*
  - exam readiness per real task, next steps, approved material from the lecturer
- **AI tutor**:
  - a normal chatbot that knows the whole course: it answers every question; what the course covers comes from the material with `[S1]` citations and source chips
  - with a model every question is sent to it with the whole knowledge base as context (`services/course_context.py`, budget `TUTOR_CONTEXT_CHARS`, default 120 000 characters; a larger course gets the full table of contents plus the closest pages). What the course does not cover is explained from the model's own knowledge: it says so once per conversation, the answer gets the badge *Not from your course material*, and the private hand-off stays available. It never refuses because a topic is missing. The verifier checks only the statements that cite a course source. Offline the slide search decides as before and out-of-material questions get the fixed "not covered"
  - streaming: the answer appears while the model writes it (`POST /tutor/ask-stream`, server-sent events `delta` {text so far}, then `done` (the stored message) or `error`; the backends report the growing reply through `on_delta`, the chat shows it with `showPartial`). The answer check runs afterwards (`meta.verification_pending`)
  - formulas written as `$…$`, `$$…$$`, `\(…\)` or `\[…\]` are rendered with KaTeX
  - verification badge, research badge, focus badge
  - follow-ups: *Go deeper*, *Simpler*, *Show an example*
  - homework mode (hints only), mic and hands-free voice mode, read-aloud
  - **Delia's quick check is an offer first**: when the analysis is sure enough (confidence >= 0.7, at most one per four answers) Delia asks in her speech bubble under the chat whether the student wants to test the point. *Yes* shows the check question in the bubble and the next chat message answers it; *No* skips it. A student who is completely lost (`Placement.lost`) gets no test: the gap is filed at once and Delia says what she updated on the knowledge map, with a link to change it there (`gap_checks.py`, `tutor.js bubble()`)
  - **mode picker under the input** (like a model picker): "Tutor ▾" opens a menu with both modes and what they do
  - **Study Pal with a model reads the whole course** (like the tutor, `course_context`): no keyword gate before the model. The analyst gets the complete knowledge base and decides itself what the student means and whether it is part of the course (`not_covered` -> move `off_course`); a typed topic the search does not find starts the round anyway. The keyword check and the fixed lines only remain offline
  - **Study Pal starts free**: no topic needed, the round anchors itself in the course material from what the student says (`study_pal._follow_topic`) and moves on when the student does; something outside the course gets "which part of the course is it about?". A topic to go deep on is optional (before the round, or *Go deep on a topic* during it), suggested from this course's slide headings, and has to be found in the course material
  - **spoken Study Pal** (needs `OPENAI_API_KEY`): *Start talking* / *Talk* opens a live voice conversation with the OpenAI realtime model over WebRTC. Per spoken turn the model calls `check_explanation`; the same silent analysis and turn policy run as in the text mode, the voice model only phrases the move. Everything said lands in the chat; typing still works. The peer-voice guardrails do not run on spoken replies
  - answers that are not from the course material offer a private question to the teaching team
  - **Knowledge map note** under an answer: when the exchange shows a gap, the analysing agent files it on the map (deepest fitting node, or a new one) and says so; *Yes, that's it* keeps it, *No, not really* takes it back, *Show on my map* opens the node
- **Slide popup**: source chips anywhere open the cited page; arrow keys page through the document.
- **Exam practice**:
  - folder tree, any depth: *Course* shows the folders the lecturer shared, *My folders* the student's private ones
  - private folders: create, rename, delete, upload PDFs, images and text; only the owner sees them, staff never do, not part of the course knowledge base
  - an old exam in a folder lists its tasks: required topics with status, given data, per-subtask answers with points and feedback
  - three graduated hints, gated official solution, dictation
  - *Practise a topic* (generated exercises) is no longer reachable from this tab; `exercises.js` and its API are still there
- **Problem board**:
  - private questions (with the AI tutor's instant answer and the staff reply)
  - related-problem suggestions while typing
  - anonymous problem clusters with comment threads and linked approved material
  - *Show on map*: each cluster links to its concept node (title words and slide, `concept_map.match_concept`)
- **Account**: high contrast, data export, account deletion.

### Lecturers and tutors (`frontend/pages/lecturer.html`)

- **Overview**:
  - stats: private questions, waiting replies, students with open gaps, open clusters, pending drafts, time saved
  - anonymous problem overview per topic
  - top clusters, questions per day, comprehension heatmap
- **Problem clusters**:
  - private questions (anonymous) and the board discussion
  - reply in the thread as "Teaching team"
  - generate a slide, exercise or FAQ entry; mark as addressed; re-cluster (comment threads move with their questions)
- **Inbox**: private questions with the tutor's answer; reply privately or mark as handled.
- **Live**: confusion gauge. The Insights page (misconceptions, weekly digest) is removed from the UI; its API (`insights_service.py`) still exists.
- **Knowledge map** (`#map`, same component as the student map):
  - per node the share of students with a gap on it, and on it or anything below ("stuck here or below"); colour strength follows the share; topics with the most students in trouble come first
  - side panel: explanation, class numbers (gap, mastered, students' own estimate), where it breaks below, anonymous examples of what students got wrong
  - *Review new nodes*: nodes the analysing agent added from students' mistakes (visible only to the students concerned): confirm for everyone, merge into a similar node, or reject
  - *Build from knowledge base*: reads slides, scripts and old exams of the knowledge base, takes a free-text description of further sources for the research agent, and adds what is missing as a draft; *Publish to students* / *Discard*
  - edit title and description, add an exam topic or a building block, delete a node
- **Knowledge base** (`#knowledge`; replaces *Materials & approval* and the old `course.html`, which now redirects):
  - nested folders on the left, plus *Everything*, *Waiting for approval* and *Not in a folder*; filter All / Documents / Materials
  - per document two switches: **in the knowledge base** (the agents retrieve, read, cite and learn style from it) and **visible to students** (list, open, cited pages, its practice tasks)
  - not in the knowledge base: excluded from retrieval, `read_slide`, drafts, mock exam, variants, practice topics, style profile; pages are still extracted, so preview and practice tasks keep working
  - per folder: share with students (Exam practice). A student sees a document only when it is visible and, in Exam practice, inside a shared folder whose parents are shared too
  - upload with type, lecture no., homework, both switches and target folder; an old exam becomes practice tasks
  - generated materials (mock exam, tutorial sheet, variants, cluster drafts) live in the same folders; approval as before: edit, publish, reject, unpublish, PPTX export. Students only see published ones
  - learned style profile; on first start every course gets a shared *Old exams* folder

## The chatbot: one agent, two modes (iterations 33–34)

There is one chatbot with one harness (`backend/app/agents/chatbot.py`, specified in [AI_Tutor_Harness.md](AI_Tutor_Harness.md)). The harness holds the shared principles, the agent identity `chatbot` (model `TUTOR_MODEL`), the trace and the mode registry. Each mode registers only what differs:

| Mode | Module | Adds |
|---|---|---|
| Tutor | `agents/tutor.py` | lecture tools, personas and styles, guardrails valid_citations, grounded, no_homework_solution |
| Study Pal | `agents/study_pal.py` | setup (topic, depth), the silent `study_pal_analyst` check per explanation, turn policy with the four-step repair ladder, guardrails peer_voice, no_generic_praise, one_question, no_homework_result, truthful summary |

**In the app:**
- The AI tutor tab has the mode selector in the chat header, built from `GET /tutor/modes`.
- A chat can switch modes at any time, and every turn stays in the same chat and history.
- Tutor answers offer *Explain it back*, which opens Study Pal with the topic prefilled.
- Study Pal shows a setup strip (topic, depth, optionally the open slide). It ends with *End* or by itself after enough sound explanations, and the summary appears in the chat with *Back to Tutor*.

**API:** `/tutor/ask` takes `mode`; `/tutor/study-pal/start` and `/tutor/study-pal/end` run the round. Study Pal's analysis, ledger and repair state are stripped from every response (`schemas.TutorMessageOut`).

**Learning signals:** after two or more substantive turns, misconceptions and unexplained gaps go into the student's private problems, without raw text.

**Knowledge map (typed and spoken):** every Study Pal turn is also read by the analysing agent, while the check of the explanation runs (`map_notes.detect_pal_start`, `gap_checks.pal_triage`). "I have no idea" files the gap at once: the reply shows the Knowledge map card, Delia says what she updated, and the voice says it too (`say_first` in the voice guide). A mere suspicion files nothing: the reply shows "You may not be so sure about … yet" with *Yes, that's it* / *No, not really*; a second hint in the same chat files it. Evidence source on the map: `study pal`. Offline only an explicit "no idea" is filed, on the node the round's topic names.

**Formulas:** `$…$` and `$$…$$` in chat answers render with KaTeX.

**Not yet:**
- voice replies (mic input works)
- the oral exam simulator (orphaned since the Study view was removed)
- the chat-mode behaviours from AI_Tutor_Harness.md A5 (diagnose first, calculation tool, exam stress)

## Adaptation over time (Level 3, Bonus 1)

- Empty map: Delia asks once in her speech bubble what the student can already do (`frontend/js/onboarding.js`).
  Dialog with topics and concepts, three ratings each, or free text mapped onto the map as a proposal
  (`POST /courses/{id}/concept-map/self-assessment/draft`). Saved with `POST .../concept-map/self-assessment`.
  Also reachable on the map in the ⋯ menu: "What I already know". "Reset map" there makes Delia ask again.
- Every tutor answer: `services/learner_profile.py` reads the map and the last 12 answers and renders the
  `LEARNER STATE` block. Rules in `agents/tutor.py` (`ADAPT_RULES`). This replaces the old "open gaps" line.
- The model reports the nodes it adapted to (`TutorAnswer.adapted`). Only nodes the student really rated are kept,
  with the state from the database. Stored in `meta.adapted`, shown as "Adapted to your map".
- Feedback: two "Simpler"/"Deeper"/"Example" requests make that the default; a thumbs-down asks for another angle.
- Offline: a question that names a gap gets the simple form.
- Not yet: Study Pal and the spoken mode do not read the learner state.
- Write-up for the jury: `BONUS_1_ADAPTATION.md`.

## When a gap goes on the map at once (tutor chat)

- A new, precise node is the normal result (`map_notes.SYSTEM`, `place()`): an existing node is used only when it
  names exactly the root cause. "I don't get the difference between c_p and c_v" becomes its own node under
  "Ideal gas". If the analysis names a broad node and a new one, the new one wins and the broad one is its parent.
- Filed at once, without a quick check (`gap_checks.triage`): "I can't do X" (`inability`), "I don't get X" about
  one specific thing (`explicit`), completely lost (`lost`), a wrong rule in the student's own work (`wrong_work`
  and not `slip`; the wrong line is quoted, `note.where`), the same hint twice in one chat.
- Not filed: a one-off slip in the student's work (silent candidate, filed the second time), a plain question.
- A quick check is still offered for wrong claims, contradictions and weaker confusion.

## Agent layer

```text
backend/app/agents/
  harness.py     AgentSpec, Tool, Guardrail, RunContext, run(): model tool loop (Bedrock or Claude API) | offline policy, guardrails, AgentRun trace
  tools.py       read-only tools: search_lecture, search_exam_tasks, search_recordings, read_slide,
                 get_research_note, get_my_problems, get_student_evidence, get_cluster, get_problem_stats
  guardrails.py  shared checks: citations, lexical support, foreign notation, unknown vocabulary
  tutor.py       chatbot: personas, styles, research notes, student focus; guardrails valid_citations, grounded, no_homework_solution
  research.py    study notes per topic; guardrails lecture_grounded, lecture_notation, no_outside_methods
  analyst.py     observe_question, grade_part, readiness, focus, overview; guardrails no_personal_data, valid_kind,
                 no_solution_leak, consistent_verdict
  assistant.py   teaching assistant: cluster labels, drafts, mock exam, variants; guardrails cites_sources, anonymous
```

With a model, the analysing agent's observation of a tutor turn runs in the background after the answer is sent. Offline it runs inline.

The agent layer is internal: there is no UI view and no API endpoint for harness specs, run traces or research notes. Traces are still written to the `agent_runs` table for debugging (`docker compose exec db psql -U delta -c 'select agent, task, status from agent_runs'`).

## Concept map (iteration 29)

```text
backend/app/services/concept_map.py   MapSpec (validated exchange format: nodes, edges, exam links, slips),
                                      ResearchBundle (input from the research agent), load_spec, Graph,
                                      diagnose (Claude | offline patterns), check_answer, build_spec (Claude)
backend/app/api/routes/concepts.py    GET  /courses/{id}/concept-map            (staff: anonymous gap counts)
                                      GET  /courses/{id}/concept-map/samples    demo solutions per task
                                      GET  /concepts/{id}                       detail, path, check question
                                      POST /exam-tasks/{id}/diagnose            text | photo | PDF
                                      POST /concepts/{id}/check, POST /courses/{id}/concept-map/reset (the student's own states back to "not tested yet"; *Reset map* in the ⋯ menu of the map),
                                      /rate (self-rating: not_yet | partly | got_it; got_it also marks every node below, proven ones keep their proof)
                                      POST /courses/{id}/concept-map/research   staff, ResearchBundle -> draft map (Claude)
                                      POST /courses/{id}/concept-map/approve    draft becomes visible to students
                                      POST/GET /courses/{id}/concept-map/build  staff: draft from the knowledge base (+ instructions); job state
                                      POST /courses/{id}/concept-map/discard-draft
                                      POST /courses/{id}/concepts, PATCH/DELETE /concepts/{id}   staff edits
backend/app/services/map_builder.py   collect (knowledge base -> bundle), research (extra sources), additions | outline (offline),
                                      merge (new nodes as draft, existing ones untouched), lecturer edits
backend/app/services/map_notes.py     tutor chat -> map: detect (model | strict offline heuristic), place (existing node or
backend/app/services/realtime.py      OpenAI Realtime: mint the short-lived client secret for a browser voice session (key stays here)
backend/app/api/routes/pal_voice.py   spoken Study Pal: /voice/session (secret), /voice/turn (silent check, move), /voice/said (transcript)
                                      concept_growth.propose), decide (student's yes/no); note lives in the reply's meta.map_note
backend/app/api/routes/tutor_chats.py POST /courses/{id}/tutor/messages/{id}/map-note {verdict: right | wrong}, GET …/messages/{id}
backend/app/seed/ads_map.py, thermo.py   hand-written maps and sample solutions (paths A/B/C)
frontend/js/conceptmap.js             full-page open map: exam topics fold open/closed (only open topics draw lines,
                                      nodes glide, edges draw in), state kept per course+user in localStorage, hover
                                      preview, filter by exam subtask, drawer: explanation from the course slides (cached
                                      per node), why the agent thinks it is missing (upload step + confidence), self-rating
frontend/js/exam.js                   folder tree, upload card and diagnosis panel under each old-exam task
frontend/js/folders.js                exam practice folder tree and API, shared by student and lecturer page
```

Draft and growth rules: a node with `approved = false` and status `confirmed` is a draft (staff only; nothing is filed on it). A node with status `proposed` came from a student's mistake: only the students who have it and staff see it, the analysing agent can file other students on it, staff confirm, merge or reject it. With a model the map note is produced after the answer and pushed over the WebSocket (`tutor.map_note`); offline it needs an explicit "I don't understand …" plus a node named in the question.

Tables: `concept_nodes`, `concept_edges` (parent requires child), `concept_links` (task/subtask → nodes, known slips), `concept_states` (per student: unknown | gap | mastered; "affected" is derived), `diagnoses`. A diagnosed gap is also recorded as a tracked problem (`student_problems`).

## Architecture map

```text
backend/app/
  main.py                   app, lifespan (create_all + seed), routers
  core/                     config, security (JWT), events (WebSocket hub), ratelimit
  models/practice_folder.py exam practice folders, folder items, private student files
  database/connection.py    create_all plus MIGRATIONS (ALTER TABLE … IF NOT EXISTS) for columns added later
  models/__init__.py        schema: questions (private, staff reply), cluster_comments, student_problems,
                            research_notes, agent_runs, exam_tasks, exam_attempts, …
  agents/                   the four harnessed agents (see above)
  api/routes/               auth, courses, documents, tutor, problems, questions, clusters, dashboard,
                            exam_practice, practice_folders, materials, exercises, live, dialog, learning, peers, privacy, lti, ws
  services/
    llm.py                  provider choice, per-agent models, single structured call (verifier, dialogs, photo, …)
    bedrock.py              Amazon Bedrock Converse API: tool loop, strict JSON schema, schema-in-prompt fallback
    openrouter.py           OpenRouter Chat Completions: same contract, for roles set to openrouter:<model>
    embedding_service.py    local hashing embeddings, tokenizer (EN/DE), keywords
    document_processor.py   PDF/PPTX/TXT/transcript extraction, chunking, style + accent colour
    rag_service.py          retrieval (IDF, BM25 rerank, query expansion), coverage gate (offline only), lexical verification
    course_context.py       the whole knowledge base as chatbot context: full text or table of contents + closest pages
    clustering_service.py   slide-grounded clustering, priorities (questions + comments), re-clustering
    exam_practice.py        old exam -> tasks/subtasks/solutions/topics, hints
    agent_service.py        material prompts and offline drafts (run through the assistant harness)
    exam_service.py, variant_service.py, exercise_service.py, dialog_service.py,
    learning_service.py, live_service.py, insights_service.py, peer_service.py, export_service.py
  seed/                     English demo course, PDF/PPTX generators, seeding
backend/tests/              pytest suite (separate delta_test DB)
frontend/
  index.html                login and course selection
  pages/                    student.html, lecturer.html (shared sidebar shell); course.html redirects to the knowledge base
  js/                       ui (router, icons), auth (shell), focus, tutor, slides, exam, exercises, board,
                            learning, dialog, voice, palvoice, notifications, lecturer, knowledge, review, live, folders
  css/                      style (design system), student, lecturer (charts, staff views)
```

## Quality

- **Backend tests**: `docker compose exec backend pytest -q`.
  - 180 tests, all passing (concept map: spec validation, three learner paths, closing a gap, staff counts, offline 503s; `test_map_integration.py`: tutor chat files and takes back a gap, a new root cause grows the map for one student only, class numbers without names, draft build from the knowledge base with edit and publish).
  - Unit and API tests against a real Postgres/pgvector.
  - The model paths are covered with a simulated harness loop (`fake_claude` fixture). Two tests drive the real tool-use loops (Claude API and Bedrock Converse) against scripted fake clients; `test_bedrock.py` also covers per-agent routing, strict schemas, the output-format fallback and the OpenRouter tool loop (mocked HTTP).
  - The tests ignore the local `.env` and always run offline (`LLM_PROVIDER=offline`).
- **Lint/format**: `cd backend && uvx ruff check . && uvx ruff format --check .`. Both are clean.
- **Browser end-to-end**: headless Chromium on a freshly seeded database, with screenshots, no console errors. Flows checked:
  - student home
  - tutor answer, source opening in the side panel, Go deeper, strict persona, private hand-off
  - exam task check, hint and solution
  - topic practice
  - problem board suggestion and comment
  - study tools, knowledge map, mobile layout
  - staff overview, cluster reply, slide generation and approval, inbox reply, knowledge base
- **Frontend**: `node --check` on all scripts.

## Known limitations and next steps

- **No live model run yet**:
  - Live-checked: the Bedrock key, Haiku 5.5 structured output and the tutor tool loop work (`scripts.bedrock_smoke`).
  - The OpenRouter path is tested with mocked HTTP only until `OPENROUTER_API_KEY` is set.
  - The Bedrock and Claude API paths are tested only with simulated responses; they have not run against the live services. GPT-6.2 Sol's client-side tool calling on Converse is not confirmed by the AWS model card; if it fails, the tutor falls back to its offline policy (see the backend log).
- **Research for the map has no web access.** The lecturer's description of extra sources is outlined from the model's own knowledge and labelled as such; it says so when it does not know a source. A real web or book fetch by the research agent is not built.
- **Map build job** state is kept in memory (lost on a backend restart; the draft nodes already written stay). Offline the draft is only an outline from slide headings.
- **Whole-course context costs tokens.** Each tutor question sends the complete knowledge base (demo courses: 5 000 to 21 000 characters). Study Pal still picks its topic with the slide search and does not use the whole-course context.
- **Gap detection offline** is heuristic: confusion words, repeated questions, key terms and numbers of the official solution. It can over- or under-report. Students can mark problems as solved or reopen them.
- **Exam parsing** expects the "Task N: … (P points)" / "a) …" / "Solution a): …" layout of the seeded exam. Other layouts need Claude or a manual edit.
- **Research notes** are generated on the first "Go deeper" for a topic and cached. There is no automatic refresh after new uploads yet (delete the rows in `research_notes` to regenerate).
- **Anonymity in small courses**: staff see counts per topic, but no k-anonymity threshold is applied yet.
- **Infrastructure**:
  - token in `localStorage` and `?token=`; production should use httpOnly cookies
  - in-memory WebSocket hub and rate limiter (single process)
  - `create_all` instead of migrations (use Alembic for production)
  - LTI 1.1 only
  - lexical embeddings
- **Voice**: the browser records (MediaRecorder), the backend transcribes with a local Whisper model (`faster-whisper`, `STT_MODEL`, default `base`, baked into the image). Read-aloud uses the browser's speech synthesis.
- **Spoken Study Pal**: `frontend/js/palvoice.js` connects the mic to the OpenAI realtime model (`REALTIME_MODEL`, default `gpt-realtime-2.1`, voice `REALTIME_VOICE`). `study_pal.reply(voice=True)` analyses and stores the turn with a stand-in text; `voice_said` replaces it with the transcript of what was spoken. No audio is stored. The check takes about 10 s per turn with the Claude analyst.
