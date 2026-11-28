# LernLoop – an AI learning platform for university courses

Hackathon project (challenge by [Reply](https://www.reply.com)): make everyday university life easier with AI for students, tutors and lecturers. The current implementation state, how to run it and the demo script are in [STATE.md](STATE.md).

## 1. Problem

- Students get stuck on a topic and rarely ask. If they do, the question reaches the lecturer late, or only from a few people.
- Lecturers do not know where the course is stuck. Real feedback arrives with the exam.
- Creating new material (slides, exercises, exams) costs lecturers a lot of time.
- General AI chats hallucinate. They do not know the lecture, use different notation and simply solve tasks, so students learn little.
- Students rarely know *what exactly* they are missing for an exam task. They notice it in the exam.

## 2. Solution in one sentence

An AI tutor that answers strictly from the lecture. Agents behind it find out what each student does not know yet for the real exam tasks. Students' problems reach the teaching staff anonymously, and a teaching-assistant agent turns them into material in the lecturer's style for the lecturer to approve.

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
| **Tutor agent** (the chatbot) | Answers student questions only from the course material and cites every statement with its slide. | Valid citations only. A second check verifies every claim against the sources. Homework only gets hints. |
| **Research agent** | For each lecture topic, gathers everything the course says: slides, the lecturer's own words in the recordings, old exam tasks with official solutions, typical mistakes. Rewrites it as a clearer study note. It explains the lecture better and adds nothing new. The tutor uses these notes for "Go deeper". | Every item cites lecture sources that back its wording. No formula or symbol the lecture does not use. No vocabulary from outside the course. |
| **Analysing agent** | Finds out what a student does not know yet. Each tutor question and each graded exam answer is evidence for a gap or misconception on a lecture topic. Tracks these per student and checks readiness for each real exam task. | Problem descriptions never contain names. Grading feedback never reveals results of the official solution. Verdict and score stay consistent. |
| **Teaching-assistant agent** | Supports the teaching staff. It labels problem clusters and drafts explanatory slides, exercises, FAQ entries, mock exams, tutorial sheets and task variants in the lecturer's style. | Drafts must cite lecture sources and never name a student. Nothing is published without the lecturer's approval. |

## 4. For students

- **AI tutor.** One tutor voice: explains the principle, then checks understanding. Questions can be typed or spoken (mic, transcribed locally with Whisper). Below each answer: *Go deeper* (built on the research agent's note), *Simpler* and *Show an example* (taken from a real exam task).
- **Sources open the slide.** Every cited source opens the exact slide in a popup. Students ask their understanding or general questions directly in the chat; there are no per-slide question buttons.
- **Real exam practice with feedback.**
  - The old exam is parsed into tasks and subtasks with points and official solutions.
  - Students answer each subtask and get graded feedback with half points, without the solution being revealed.
  - Graduated hints: direction, method, first step.
  - The official solution unlocks after an attempt or after all hints.
  - Before starting, *What you need for this task* shows the lecture topics the task requires and how ready the student is on each one.
- **Individual start page ("My focus").**
  - The problems the analysing agent tracked for this student, with priority, evidence and next steps: review the slide, ask the tutor to go deeper, practise the matching exam task.
  - Solving a related exam subtask closes the gap automatically.
  - The tutor knows the student's open problems and addresses them directly ("📌 Your focus").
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

## 5. For lecturers and tutors

- **Overview of occurring student problems.**
  - Anonymous per-topic counts of students with an open gap or misconception, with anonymised descriptions.
  - Plus problem clusters ranked by size, urgency and exam relevance, questions per day, and a comprehension heatmap per slide.
- **Problem clusters.** The private questions (anonymous) and the board discussion per topic. The teaching staff can post in the thread and generate an explanatory slide, exercise or FAQ entry.
- **Inbox.** Private questions with the AI tutor's instant answer. Staff reply privately or mark them as handled.
- **Live.** Anonymous "I'm lost" signals during the lecture.
- **Insights.** Typical misconceptions and a weekly email digest.
- **Knowledge base.** Documents and generated materials in one place, in nested folders.
  - Per document: in the knowledge base (the agents read and cite it) and visible to students. Per folder: shared in the students' Exam practice tab.
  - Approval: edit, approve, reject or export drafts as PPTX in the lecturer's own template. Also: mock exam with a coverage matrix, tutorial sheet of the week, task variants.
  - Upload PDF, PPTX, TXT or MD. Page and slide references are kept.
  - The system learns the lecturer's style (language, density, notation, accent colour).
  - Old exams become practice tasks automatically.
  - Graded homework is marked so the tutor only gives hints for it.

## 6. Rules and integrity

- **Lecture only.** The tutor and the research agent use only the uploaded course material, so they do not teach a different notation or method. Questions outside the material get an honest "not covered", with the option to ask the teaching team privately.
- **Learning, not cheating.** Homework mode gives hints only. Exam feedback never reveals the official solution.
- **Privacy.**
  - Questions and comments are anonymous to staff.
  - Personal problem tracking is visible only to the student; staff see only aggregates.
  - Data export and account deletion are built in.
- **Human in the loop.** Nothing generated reaches students without the lecturer's approval.

## 7. User flows

**Student**
1. Opens *My focus* and sees the gaps the analysing agent tracked.
2. Asks the tutor about one of them, gets an answer with slide sources, and opens the cited slide.
3. Asks to *Go deeper* and gets the research agent's lecture-faithful explanation.
4. Practises the real exam task that needs the topic and gets per-subtask feedback.
5. A solved subtask closes the gap. A wrong answer becomes a new focus topic.
6. Still stuck? Asks the teaching team privately, or comments on the matching problem on the board.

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
                                                              ├── agents/      harness + tutor, research, analyst, assistant
                                                              ├── services/    retrieval, clustering, exam practice, generation, learning tools
                                                              └── Amazon Bedrock / OpenRouter (per-agent models) or Claude API
                                                                  (optional; every agent has an offline policy)
```

**Retrieval.**
- Local feature-hashing embeddings in pgvector.
- Results are re-ranked with BM25 and IDF.
- Compound-aware query expansion.
- A coverage gate decides when the material does not cover a question.
- Every chunk keeps its document, page or slide, and recording timestamp.

**Models.** Each agent runs on its own model, configured per agent: Amazon Bedrock (target: GPT-6.2 Sol for the tutor, Claude Opus 5.5 for the analysing and teaching-assistant agents; under the hackathon account policy currently Claude Haiku 5.5) and OpenRouter for the research agent (Claude Opus 5.5). The Claude API with a single model is the alternative.

**Agent harness** (`backend/app/agents/harness.py`). With model access, an agent runs a tool-use loop with structured output (Bedrock Converse API or Claude Messages API). Without a key, or when the API fails, the agent's offline policy produces the same output type deterministically. Guardrails run in both cases, and each run is stored as a trace in the database. Agent internals (specs, traces, research notes) are not exposed in the UI or the API; staff only see the agents' results.

**Closed loop.**
1. Questions and comments are embedded, grounded in the slide they concern, and clustered.
2. The analysing agent tracks problems per student.
3. Staff see anonymous aggregates.
4. The teaching-assistant agent drafts material, and the lecturer approves it.
5. Students are notified, and solved exam tasks close the tracked gaps.

**Real time.** WebSockets per course carry new questions, cluster comments, replies, published material and live signals.

**Integration.** LTI 1.1 launch from Moodle or ILIAS.

## 9. Demo (about 3 minutes)

1. **Anna** opens *My focus*. The analysing agent tracked "Knapsack: running time" as a gap, and Task 3 of the old exam shows it as missing.
2. **Anna** clicks *Explain it to me*. The tutor answers with sources; the source opens slide 9.
3. She clicks *Go deeper*: the research agent's note with the lecturer's own quote from the recording and the worked example from the old exam.
4. **Anna** answers Task 3 d) in *Exam practice*, gets points and feedback without the solution, and the gap updates.
5. **Ben** asks the teaching team privately. While he types, the board suggests the existing "Knapsack" problem, and he adds an anonymous comment there.
6. **Prof** sees in *Overview* how many students struggle with knapsack, opens the cluster with the questions and the discussion, and lets the teaching-assistant agent draft a slide. Prof approves it, and Anna and Ben are notified.

## 10. Risks

- **Hallucinations.** Mitigated by the lecture-only rule, citations, the verifier and the research guardrails. Remaining risk: lexical checks are approximate.
- **Gap detection quality.** Without a model, the analysing agent uses heuristics: confusion words, repeated questions, key terms of the official solution. With Opus 5.5 it reasons over the evidence.
- **Privacy.** Anonymity relies on the API never exposing authors to staff. This is covered by tests.
- **Acceptance by lecturers.** Every draft needs their approval, and the lecturer's style and template are used.

## 11. Open questions

- Which further tutor modes do students want (e.g. Socratic only, exam coach, native-language explanations)?
- Should lecturers be able to edit research notes before the tutor uses them?
- k-anonymity thresholds for the staff overview in small courses.
