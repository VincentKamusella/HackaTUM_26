# Delta – an AI learning platform for university courses

Hackathon project (challenge by [Reply](https://www.reply.com)): make everyday university life easier with AI for students, tutors and lecturers. The name stands for the Δ, the difference between what a student knows and what the exam needs, which Delta finds and closes.

| Document | Content |
|---|---|
| [STATE.md](STATE.md) | What is built, how to run it, demo scripts |
| [AI_Tutor_Harness.md](AI_Tutor_Harness.md) | AI tutor specification: Chat and Study Pal modes, behaviour and harness contract |
| [assistant.md](assistant.md) | Teaching-assistant agent harness |
| [research.md](research.md) | Research agent harness |

## 1. Problem

- Students get stuck on a topic and rarely ask. If they do, the question reaches the lecturer late, or only from a few people.
- Lecturers do not know where the course is stuck. Real feedback arrives with the exam.
- Creating new material (slides, exercises, exams) costs lecturers a lot of time.
- General AI chats hallucinate. They do not know the lecture, use different notation and simply solve tasks, so students learn little.
- Students rarely know *what exactly* they are missing for an exam task. They notice it in the exam.

## 2. Solution in one sentence

An AI tutor that knows the whole course, answers from the lecture first (and says clearly when something is not from the course), and lets students test themselves by explaining a topic to a study partner. Agents behind it find out what each student does not know yet for the real exam tasks, down to the single wrong step in a solution and the missing skill on a knowledge map. Students' problems reach the teaching staff anonymously, and a teaching-assistant agent turns them into material in the lecturer's style for the lecturer to approve.

## 3. Four agents, each inside a harness

Every agent runs inside the same harness:
- a fixed role and system prompt
- a whitelist of read-only tools scoped to one course (and one student)
- a step budget for its tool loop
- guardrails that check, and if needed repair, its output before anyone sees it
- a deterministic offline policy
- a stored trace of every run

| Agent | Job | Guardrails |
|---|---|---|
| **Chatbot** (one agent, one harness) | Two modes, selectable in the AI tutor tab and switchable within a chat. **Tutor**: a normal chatbot that knows the whole course. It answers every question; course topics come from the course material, anything else is explained from general knowledge and marked as not from the course. It asks first, explains from intuition to the formal side to an example, and cites every statement with its slide. **Study Pal**: the student explains a topic, and the chatbot acts as a curious peer that asks one question at a time and never lectures. Specified in [AI_Tutor_Harness.md](AI_Tutor_Harness.md). | Valid citations only. A second model verifies every claim against the sources. Homework only gets hints. Study Pal: one question per turn, no generic praise, a summary with only what the student showed. |
| **Research agent** | For each lecture topic, gathers everything the course says: slides, the lecturer's own words in the recordings, old exam tasks with official solutions, typical mistakes. Rewrites it as a clearer study note. It explains the lecture better and adds nothing new. The tutor uses these notes for "Go deeper". | Every item cites lecture sources that back its wording. No formula or symbol the lecture does not use. No vocabulary from outside the course. |
| **Analysing agent** | Finds out what a student does not know yet. Each tutor question, Study Pal explanation and exam answer is evidence for a gap or misconception. For an uploaded solution it finds the first wrong step, the error type (slip, gap, misconception, follow-on) and the missing skill on the knowledge map, and re-solves the task itself to check. Tracks all of it per student and checks readiness for each real exam task. Never talks to the student directly. | Problem descriptions never contain names. Grading feedback never reveals results of the official solution. Verdict and score stay consistent. |
| **Teaching-assistant agent** | Supports the teaching staff. It labels problem clusters and drafts explanatory slides, exercises, FAQ entries, mock exams, tutorial sheets and task variants in the lecturer's style. | Drafts must cite lecture sources and never name a student. Nothing is published without the lecturer's approval. |

## 4. For students

- **AI tutor (the start page).**
  - Chats like in ChatGPT or Claude: search, folders, pinned and archived chats, export. Files and photos can be attached.
  - Questions can be typed or spoken (mic, transcribed locally with Whisper).
  - Personas (Tutor, Study buddy, Strict examiner) are built into the tutor; a selector in the chat is planned.
  - Below each answer: *Go deeper* (built on the research agent's note), *Simpler* and *Show an example* (taken from a real exam task).
  - Every cited source opens the exact slide. Understanding and general questions go directly into the chat; there are no per-slide question buttons.
  - The tutor knows the student's open problems and addresses them directly ("📌 Your focus").
  - When a question points to a gap, the tutor files it on the knowledge map (an existing skill or a newly proposed one), shows where it sits ("Show on my map") and asks the student whether that is right.
  - Delia, the tutor's mascot (a brush-stroke Δ), shows what the agent is doing: listening, thinking, found the wrong step, gap closed.
- **Study Pal mode.** The student explains a topic they already know a bit, and Study Pal asks the questions a smart non-expert would ask, one at a time. A shaky explanation gets a four-step help ladder (where I got lost, a narrower question, a minimal hint, the misconception named), and the student always explains again. The session ends with the student's own key insights and the gaps to revisit, and real gaps flow into the student's private focus. It is a mode of the same chatbot: switch between Tutor and Study Pal at the top of the AI tutor, in the same chat, or use *Explain it back* under a tutor answer; see [AI_Tutor_Harness.md](AI_Tutor_Harness.md).
- **Real exam practice with feedback.**
  - The old exam is parsed into tasks and subtasks with points and official solutions.
  - Students answer each subtask and get graded feedback with half points, without the solution being revealed.
  - Graduated hints: direction, method, first step.
  - The official solution unlocks after an attempt or after all hints.
  - Before starting, *What you need for this task* shows the lecture topics the task requires and how ready the student is on each one.
  - Under each task, a solution can be uploaded as text, photo or PDF. The analysing agent marks the wrong step and shows the root cause on the knowledge map.
  - Practice material the lecturer shares appears in folders in the Exam practice tab.
- **Knowledge map.**
  - Exam topics broken down to atomic skills, connected by what builds on what.
  - Per student: gap, gap further down, mastered, not tested yet. Solving a related exam subtask or a check question closes a gap.
  - Topics fold open; hovering previews a node, and the map can be filtered by exam task.
  - Each node has a short summary ("In short"), its slides, the evidence behind its state, a check question, a reflection prompt and a self-rating.
  - The map grows: the analysing agent proposes new nodes, and the teaching staff confirm them.
- **Error analysis.** A separate page for any worked task: the agent finds the exact wrong step, checks its own solution and explains it on the student's example, with an animation where it helps.
- **Private questions to the teaching team.**
  - Only the student and the teaching staff see the question, and the staff never see the student's name.
  - Staff reply directly, and only the asker is notified.
  - There is no public question list and no upvoting.
- **Problem board.**
  - Similar questions are grouped anonymously into problem clusters that every student can open.
  - Students comment there, shown only as "Student", and the teaching team can answer in the thread.
  - Approved material for the problem is linked.
  - While typing a private question, matching clusters are suggested so students can join the discussion.
  - Each problem links to its concept on the knowledge map (*Show on map*).

### Adaptation over time (Level 3, Bonus 1)

When the knowledge map is still empty, Delia asks once what the student can already do. From then on the tutor
reads the map before every answer: it builds on what the student can do and explains gaps from the ground up.
Mistakes found by check questions and uploads, and the student's feedback, change the next answers.
Details, a comparison of two learner states and demo steps: [BONUS_1_ADAPTATION.md](BONUS_1_ADAPTATION.md).

## 5. For lecturers and tutors

- **Overview of occurring student problems.**
  - Anonymous per-topic counts of students with an open gap or misconception, with anonymised descriptions.
  - Plus problem clusters ranked by size, urgency and exam relevance, questions per day, and a comprehension heatmap per slide.
- **Problem clusters.** The private questions (anonymous) and the board discussion per topic. The teaching staff can post in the thread and generate an explanatory slide, exercise or FAQ entry.
- **Inbox.** Private questions with the AI tutor's instant answer. Staff reply privately or mark them as handled.
- **Live.** Anonymous "I'm lost" signals during the lecture.
- **Knowledge map.** The class on the map: share of students stuck per skill, review of the nodes the analysing agent proposes (confirm, merge, reject), and a draft of the base map built from the knowledge base, which the lecturer edits and publishes.
- **Knowledge base.** Documents and generated materials in one place, in nested folders.
  - Per document: in the knowledge base (the agents read and cite it) and visible to students. Per folder: shared in the students' Exam practice tab.
  - Approval: edit, approve, reject or export drafts as PPTX in the lecturer's own template. Also: mock exam with a coverage matrix, tutorial sheet of the week, task variants.
  - Upload PDF, PPTX, TXT or MD, up to 200 MB per file. Page and slide references are kept.
  - The system learns the lecturer's style (language, density, notation, accent colour).
  - Old exams become practice tasks automatically.
  - Graded homework is marked so the tutor only gives hints for it.

## 6. Rules and integrity

- **Course first.** The tutor has the whole knowledge base as context. What the course covers is explained from the material, in its notation, with the source behind every statement. What it does not cover is explained from general knowledge; the tutor says so once and the answer carries the badge "Not from your course material". The research agent uses only the uploaded material.
- **Learning, not cheating.** Homework mode gives hints only. Exam feedback never reveals the official solution.
- **Privacy.**
  - Questions and comments are anonymous to staff.
  - Personal problem tracking is visible only to the student; staff see only aggregates.
  - Data export and account deletion are built in.
- **Human in the loop.** Nothing generated reaches students without the lecturer's approval.

## 7. User flows

**Student**
1. Opens the AI tutor. The tutor points out an open gap ("📌 Your focus"), and the knowledge map shows it in red.
2. Asks the tutor about it, gets an answer with slide sources, and opens the cited slide.
3. Asks to *Go deeper* and gets the research agent's lecture-faithful explanation.
4. Switches to Study Pal and explains the topic back. Study Pal's questions show whether it really sank in.
5. Practises the real exam task that needs the topic, or uploads a solution; the analysing agent finds the wrong step.
6. A solved subtask closes the gap on the map. A wrong answer becomes a new focus topic.
7. Still stuck? Asks the teaching team privately, or comments on the matching problem on the board.

**Lecturer**
1. Uploads slides, recordings and the old exam.
2. Sees in the overview which topics many students struggle with.
3. Opens a problem cluster, reads the anonymous questions and the board discussion, and answers in the thread.
4. Lets the teaching-assistant agent draft an explanatory slide, edits it, and approves it.
5. Students who asked or commented get a personal notification.

## 8. Architecture

The system is a modular monolith in Docker Compose: frontend (static HTML/CSS/vanilla JS on nginx), backend (Python 3.12, FastAPI, async SQLAlchemy) and PostgreSQL with pgvector.

```text
Browser ── nginx (static frontend, proxies /api and /ws) ── FastAPI ── PostgreSQL + pgvector
                                                              │
                                                              ├── agents/      harness + tutor, research, analyst, assistant, error analysis
                                                              ├── services/    retrieval, clustering, exam practice, knowledge map, generation, speech
                                                              └── Amazon Bedrock / OpenRouter (per-agent models) or Claude API
                                                                  (optional; every agent has an offline policy)
```

**Retrieval.**
- Local feature-hashing embeddings in pgvector.
- Results are re-ranked with BM25 and IDF.
- Compound-aware query expansion.
- With a model, the tutor always asks it, gives it the whole knowledge base of the course as context and always answers. A second model checks the statements that cite a course source. Without a model a slide search decides, and questions outside the material get a fixed "not covered".
- Every chunk keeps its document, page or slide, and recording timestamp.

**Models.** Each agent runs on its own model, chosen per agent in the configuration, on Amazon Bedrock or OpenRouter (or one model for all on the Claude API). The current setup puts the stronger models where quality matters most and a low-cost model where the work is cached:

| Agent | Model |
|---|---|
| Tutor (chatbot) | GPT-6.1 Terra (OpenRouter) |
| Analysing agent, error analysis | Claude Sonnet 5.5 (OpenRouter) |
| Teaching-assistant agent | Claude Sonnet 5.5 (OpenRouter) |
| Research agent (notes are generated once per topic and cached) | Claude Haiku 5.5 (Bedrock) |
| Answer verifier, study tools | Claude Haiku 5.5 (Bedrock) |

The tutor's answers are always checked by a different model than the one that wrote them.

**Agent harness** (`backend/app/agents/harness.py`). With model access, an agent runs a tool-use loop with structured output (Bedrock Converse API or Claude Messages API). Without a key, or when the API fails, the agent's offline policy produces the same output type deterministically. Guardrails run in both cases, and each run is stored as a trace in the database. Agent internals (specs, traces, research notes) are not exposed in the UI or the API; staff only see the agents' results.

**Closed loop.**
1. Questions and comments are embedded, grounded in the slide they concern, and clustered.
2. The analysing agent tracks problems per student.
3. Staff see anonymous aggregates.
4. The teaching-assistant agent drafts material, and the lecturer approves it.
5. Students are notified, and solved exam tasks close the tracked gaps.

**Real time.** WebSockets per course carry new questions, cluster comments, replies, published material and live signals.

**Integration.** LTI 1.1 launch from Moodle or ILIAS.

**Deployment.** Prepared for a static frontend on Vercel (`vercel.json`, `BACKEND_URL` written into `frontend/js/config.js` at build time) and the backend with Postgres/pgvector and an upload volume on Railway (`backend/railway.json`, Dockerfile build, health check on `/api/health`). The backend reads its database, keys, models and allowed origins (`CORS_ORIGINS`) from environment variables.

## 9. Demo (about 3 minutes)

1. **Anna** opens the AI tutor. The analysing agent tracked "Knapsack: running time" as a gap; the knowledge map shows it, and Task 3 of the old exam shows it as missing.
2. **Anna** asks about it. The tutor answers with sources; the source opens slide 9.
3. She clicks *Go deeper*: the research agent's note with the lecturer's own quote from the recording and the worked example from the old exam.
4. **Anna** answers Task 3 d) in *Exam practice*, gets points and feedback without the solution, and the gap updates on the map. An uploaded photo of a wrong solution gets the exact wrong step and its root cause.
5. **Ben** asks the teaching team privately. While he types, the board suggests the existing "Knapsack" problem, and he adds an anonymous comment there.
6. **Prof** sees in *Overview* how many students struggle with knapsack, opens the cluster with the questions and the discussion, and lets the teaching-assistant agent draft a slide. Prof approves it, and Anna and Ben are notified.

## 10. Risks

- **Hallucinations.** Mitigated by answering from the course first, source citations, the verifier on every cited statement and the research guardrails. Answers from general knowledge are marked "Not from your course material" so students know to double-check them. Remaining risk: those answers are not verified against the course, and lexical checks are approximate.
- **Gap detection quality.** Without a model, the analysing agent uses heuristics: confusion words, repeated questions, key terms of the official solution. With a model it reasons over the evidence and re-solves tasks to check its own diagnosis.
- **Model access and cost.** The hackathon accounts limit which models can be used and how much they can spend. When a model is unavailable, the affected agent falls back to its offline policy.
- **Privacy.** Anonymity relies on the API never exposing authors to staff. This is covered by tests.
- **Acceptance by lecturers.** Every draft needs their approval, and the lecturer's style and template are used.

## 11. Open questions

- Which further tutor personas do students want (e.g. Socratic only, exam coach)?
- Should lecturers be able to edit research notes before the tutor uses them?
- k-anonymity thresholds for the staff overview in small courses.
