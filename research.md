# Research Agent Harness

## Purpose

LernLoop's Research Agent is the course-aware evidence specialist. It gives the teaching team reliable, concise research support and gives the student-facing tutor a safe way to go beyond the uploaded lecture material when that is genuinely needed.

It is **not** a second tutor, a generic web chatbot, or an autonomous publisher. It investigates one clearly scoped question, returns a traceable evidence package, and lets the calling agent decide how to use that package. The lecturer or tutor remains responsible for the final student-facing response.

The agent has two operating domains:

| Domain | Caller | Job | Who sees the result |
| --- | --- | --- | --- |
| Teaching team | Teaching-Assistant Agent, lecturer, or tutor | Research a module topic, its structure, authoritative sources, illustrative material, or a student-problem pattern. | Staff by default; publishable material still requires approval. |
| Student support | Tutor Agent, normally after Analyst Agent detection | Fill a clearly identified gap, investigate a question beyond the current material, or prepare evidence for a better tutor response. | The tutor presents a labelled, appropriate explanation. |

The central promise is: **external research may enrich the course, but it must never silently replace its terminology, notation, sequencing, or assessment expectations.**

## Product fit

The wider product helps students practise real exam exercises, receive formative feedback, and understand their own recurring difficulties. It gives lecturers an anonymous overview of those difficulties and tools to respond with better materials. The agent ecosystem is deliberately separated:

```text
Student question / exam response / cluster comment
                    |
                    v
          Analyst Agent identifies a gap
                    |
                    +-- Course material sufficient --> Tutor Agent answers
                    |
                    +-- Material insufficient ------> Research Agent
                                                    |
                                                    v
                   evidence package + curriculum-fit decision
                         |                         |
                         v                         v
                 Tutor Agent                  Teaching-Assistant Agent
              explains and flags it       prepares a staff-reviewed draft
```

The Research Agent therefore supports, but never bypasses, the following rules:

- Real exam and exercise feedback stays formative: explain the gap and next step without leaking protected solutions or enabling academic misconduct.
- The lecturer's materials remain the canonical source for what is taught and assessed.
- Student-problem signals are aggregated and anonymised before staff use them. The agent must never try to infer or expose a student's identity.
- Material produced for students remains a draft until the configured staff approval workflow has accepted it.
- The agent communicates in English. Course quotations, technical symbols, and established course terms are preserved exactly.

## Scope and non-goals

### In scope

- Finding the most important, authoritative information about **one requested topic**.
- Mapping a topic to the module structure: prerequisites, dependent topics, learning objectives, slides, recordings, exercises, and exam relevance.
- Finding high-quality supplemental sources, diagrams, datasets, or visual references for staff.
- Researching a gap that the Analyst Agent has identified from anonymised student evidence.
- Preparing a curriculum-compatible explanation brief for the Tutor Agent.
- Clearly separating course-grounded facts, compatible additions, and out-of-curriculum information.

### Out of scope

- Rewriting the course or introducing a competing method, notation, proof style, or vocabulary.
- Giving the student a final answer to a graded task or an unreleased exam solution.
- Publishing content, changing the syllabus, or making assessment decisions.
- Browsing broadly without a topic, learning goal, or user need.
- Profiling a student, exposing private chats, or treating an anonymous cluster as an individual record.

## Request contract

Every invocation has a typed request. The caller must supply a topic and a purpose; it should also supply any already-known course sources so that the agent does not research an avoidable gap.

```json
{
  "domain": "staff | student_support",
  "intent": "module_brief | source_pack | visual_request | knowledge_gap | beyond_curriculum | cluster_investigation",
  "topic": "shortest paths",
  "question": "When should a student choose Bellman-Ford over Dijkstra?",
  "course_context": {
    "course_id": 42,
    "module_section": "Graphs",
    "learning_goal": "Select and justify the taught shortest-path algorithm",
    "assessment_context": "practice | exam_feedback | general"
  },
  "constraints": {
    "student_facing": true,
    "homework_mode": false,
    "must_preserve_course_notation": true,
    "allow_external_research": true
  },
  "evidence": {
    "course_source_refs": ["S1", "S2"],
    "anonymous_problem_summary": "Several students confuse negative edges with negative cycles."
  }
}
```

The agent rejects or returns `needs_clarification` for a vague request such as “research algorithms.” It narrows the request to a concrete topic and desired outcome before looking outside the course.

## Source policy

Research follows a strict source hierarchy. Higher-ranked material defines the course's language and truth for this module.

1. **Course sources:** uploaded slides, scripts, recordings, lecturer-approved examples, old exams with official solutions, and the published module structure.
2. **Lecturer-approved external sources:** reading list, official documentation, standards, textbooks, institutions, or sources the lecturer has explicitly approved for this course.
3. **Primary and authoritative external sources:** original papers, official specifications, recognised academic institutions, publishers, and established professional bodies.
4. **Reputable explanatory sources:** only when they clarify an existing course concept and the agent can preserve course terminology.
5. **Discovery-only sources:** search results, blogs, forums, or AI-generated material may help find a better source but must not be cited as teaching evidence.

The agent must prefer the smallest source set that answers the request. It records the exact source, date accessed, short relevance note, licence or attribution requirement when known, and the claims the source supports. It does not copy long passages or provide unlicensed graphics; for visuals it returns a source link, attribution requirement, and a concise description of how the visual supports the learning goal.

## Curriculum-compatibility decision

Before external material reaches a student, the agent labels every finding with one of these decisions:

| Decision | Meaning | Student-facing behaviour |
| --- | --- | --- |
| `course_grounded` | Fully supported by course material. | Tutor may explain it normally with course citations. |
| `course_compatible_extension` | Adds detail but uses the same concepts, notation, assumptions, and sequence. | Tutor labels it as an additional explanation and keeps course terms. |
| `outside_curriculum` | Correct information that is not required for this module or uses a different approach. | Tutor labels it clearly as “beyond this course”; it is never presented as exam-relevant. |
| `conflicts_with_course` | Uses incompatible notation, conventions, assumptions, or a different teaching approach. | Do not show to students; return to staff with a conflict explanation. |
| `insufficient_evidence` | The agent cannot establish a trustworthy answer. | Do not invent an answer; surface the limitation and suggested next source. |

Compatibility is assessed against the module's learning objective, prerequisites, notation glossary, slide sequence, examples, assessment style, and any lecturer constraints. A source may be authoritative and still be `conflicts_with_course`; accuracy alone is not enough.

## Workflows

### 1. Staff research: module topic, source, or visual

The lecturer or Teaching-Assistant Agent asks for a bounded topic, for example: “Find two authoritative visuals that explain the relaxation step in the module's notation.”

The Research Agent:

1. Reads the relevant course material and identifies the learning objective, notation, and existing explanation.
2. Searches only for the requested missing information or asset.
3. Ranks sources by authority, clarity, licence, and compatibility with the course.
4. Produces a short staff brief, not a ready-to-publish lecture.
5. Flags any conflict, uncertainty, copyright consideration, or proposed terminology change.

The Teaching-Assistant Agent can turn an approved brief into a slide, FAQ, exercise, or explanation draft. That draft still enters the normal human approval workflow.

### 2. Student gap: current material cannot solve the problem

This path begins with the Analyst Agent. It uses a student's chat, real-exam practice feedback, or other learning evidence to detect a likely missing prerequisite, misconception, or material gap. The Analyst Agent sends only the minimum useful context: topic, learning objective, anonymised evidence, and the course sources already checked.

The Research Agent first verifies that the requested answer is genuinely missing from the course materials. If it is present, it returns `course_grounded` and points the Tutor Agent to the sources instead of doing external research. If it is missing, it researches a narrowly scoped compatible extension and returns:

- the knowledge gap in course terms;
- a curriculum-compatibility decision;
- a tutor brief with citations and a recommended explanation boundary;
- a `needs_staff_attention` flag when the gap is recurring, affects an assessed learning goal, or exposes a mismatch in the material.

The Tutor Agent uses the brief to answer, explicitly marks any extension, and does not imply that the added material is examinable. The anonymous aggregate is available to staff through the problem overview; no identity or private wording is passed on.

### 3. Student request beyond the curriculum

When a student deliberately asks for something outside the module, the Tutor Agent may delegate a narrow research request. The result must lead with the course boundary: “This is outside the current module and is not evidence of exam requirements.” The explanation should connect to the course only where that connection is accurate and useful.

If an outside topic requires a fundamentally different notation or method, the agent returns a separate optional note rather than blending it into the course explanation. If external research is disabled for a course, the tutor politely declines and offers the closest course-grounded direction.

### 4. Recurring anonymous cluster investigation

For a cluster of student comments and questions, the Teaching-Assistant Agent asks the Research Agent to investigate the **conceptual issue**, not the people. The input contains aggregate counts, anonymised excerpts, and relevant course references. The output identifies likely prerequisite gaps, missing explanation elements, helpful authoritative sources, and recommended actions such as a revised slide, short FAQ, additional practice, or a lecturer clarification. Comments remain visible in the cluster UI; the research output does not replace or identify them.

## Tool boundary

The harness should expose only typed, read-only tools. Each tool is scoped to a single course; student-aware tools are scoped to the current student and must not be usable by staff research runs.

| Tool | Purpose | Availability |
| --- | --- | --- |
| `search_lecture`, `read_slide`, `search_recordings` | Establish course meaning, terminology, and sequence. | All runs |
| `search_exam_tasks` | Check assessment framing and official solution conventions. | All runs except protected assessment use cases |
| `get_module_structure` | Read approved learning goals, prerequisites, and topic relationships. | All runs |
| `get_problem_stats` | Read anonymous aggregate problem signals. | Staff / cluster runs only |
| `get_research_note` | Reuse a previously verified evidence package. | All runs |
| `search_approved_sources` | Search lecturer-approved external sources first. | When external research is allowed |
| `search_authoritative_web` | Search a restricted, logged set of authoritative domains. | When external research is allowed |
| `inspect_source` | Read a selected external source and capture citation metadata. | When external research is allowed |
| `find_visual_references` | Find linkable visual references and attribution details; never copies assets. | Staff requests only |

External search must have an allowlist or source-quality policy configured per course. The tool receives the topic and required source type; it does not receive raw private student conversation data, credentials, or unrestricted access to the web.

## Output contract

The agent returns a structured evidence package rather than prose alone. This makes it safe for the Tutor Agent to consume and easy for staff to review.

```json
{
  "request_id": "uuid",
  "status": "complete | partial | needs_clarification | blocked",
  "topic": "Bellman-Ford",
  "curriculum_fit": "course_compatible_extension",
  "scope_statement": "Explains negative-edge handling using the course's shortest-path vocabulary.",
  "course_map": {
    "learning_goal": "...",
    "prerequisites": ["..."],
    "related_topics": ["..."],
    "course_sources": ["S1", "S2"]
  },
  "findings": [
    {
      "claim": "...",
      "evidence_refs": ["S1", "E1"],
      "compatibility_note": "Uses the course's d(v) notation."
    }
  ],
  "external_sources": [
    {
      "id": "E1",
      "title": "...",
      "url": "https://...",
      "publisher": "...",
      "source_type": "primary | authoritative | explanatory",
      "accessed_at": "ISO-8601",
      "supports": ["claim index or summary"],
      "licence_note": "..."
    }
  ],
  "tutor_brief": {
    "safe_explanation": "...",
    "keep_terminology": ["..."],
    "must_label_as_extra": true,
    "do_not_say": ["This will be on the exam"],
    "student_flag": "Additional context beyond the uploaded lecture material."
  },
  "staff_recommendation": {
    "action": "none | FAQ | explanation | practice | slide | lecturer_review",
    "reason": "...",
    "needs_staff_attention": false
  },
  "visual_references": [],
  "limitations": [],
  "trace": {
    "tool_calls": [],
    "guardrails": []
  }
}
```

For a staff source request, `tutor_brief` may be omitted. For a student-support request, `safe_explanation`, course citations, compatibility label, and limitations are mandatory. A `blocked` response contains no unsupported answer.

## Agent instructions

The core system instruction should state the following rules in direct language:

> Investigate one scoped topic for this course. Treat course material as the authority for terminology, notation, sequencing, and assessment relevance. Search externally only when the request allows it and course material does not adequately answer the need. Prefer primary, official, or lecturer-approved sources. Do not introduce a different method, notation, or teaching model as if it were part of the module. Cite each claim with the exact course or external source that supports it. Distinguish course-grounded information from compatible additions and from material outside the curriculum. Never reveal student identities, private chats, hidden solutions, or protected assessment content. When evidence is weak or sources conflict, say so and return a limitation rather than guessing. Answer in English while preserving quoted course terminology and symbols.

The per-request prompt then supplies the intent, course context, constraints, and permitted tool set. It must not override these rules.

## Guardrails and release rules

All research runs are checked before being stored or passed to another agent.

| Guardrail | Check | Repair or outcome |
| --- | --- | --- |
| Source traceability | Every finding has a valid course or external evidence reference. | Drop uncited finding; block if no supported answer remains. |
| Source quality | External sources meet the configured authority policy. | Remove low-quality sources and re-rank findings. |
| Course grounding | Claims about the module, notation, or exam relevance are backed by course sources. | Remove or relabel claim. |
| Terminology and notation | Student-facing content uses the lecturer's established terms and symbols. | Rewrite only when evidence permits; otherwise mark conflict. |
| Curriculum boundary | Extensions and outside material have the correct label. | Add label or block unsafe blending. |
| Assessment integrity | No protected solution, answer key, or disallowed direct answer is exposed. | Remove material; route to hint-oriented tutor response. |
| Privacy | No names, account identifiers, raw private chats, or re-identification attempts. | Redact; block if safe anonymisation is not possible. |
| Visual rights | No unlicensed asset is copied; attribution and link are recorded. | Return a reference only or remove it. |
| Freshness | Time-sensitive claims record access date and may have a refresh window. | Mark stale and refresh or return limitation. |

The harness stores tool calls, source IDs, guardrail results, engine, duration, and a concise task summary in the existing agent-run trace. Store references and summaries, not full student messages or copyrighted source copies.

## Interaction with the other harnessed agents

### Tutor Agent

- Calls research only for a defined knowledge gap, a deeper explanation, or an explicit beyond-curriculum question.
- Remains the only student-facing conversational agent.
- Uses `tutor_brief` instead of presenting raw research output.
- Shows the curriculum label and source links; never upgrades an extension to an exam promise.

### Analyst Agent

- Detects a student's recurring gap, a misconception, or a possible missing prerequisite from chat and exam-practice feedback.
- Records the student's own problem privately and sends only a minimised, anonymised research trigger.
- Flags recurrent aggregate problems for staff; it does not ask the Research Agent to diagnose an individual.

### Teaching-Assistant Agent

- Requests staff research for sources, module structure, visuals, and recurring clusters.
- Turns an approved evidence package into a draft slide, FAQ, explanation, or practice activity.
- Keeps the research citations and submits the draft to the lecturer's existing approval workflow.

### Lecturer or tutor

- Can explicitly request a refresh after uploading new material.
- Reviews research that changes terminology, fills an assessed learning-goal gap, recommends a visual, or is intended for student publication.
- Can approve source domains or reject a research package so it is not reused.

## Implementation plan for the current codebase

The repository already provides a strong starting point:

- `backend/app/agents/harness.py` supplies typed tools, a bounded tool loop, guardrails, offline fallback, and stored run traces.
- `backend/app/agents/research.py` already builds course-only, cited deep-explanation notes from slides, recordings, and old exams.
- `backend/app/agents/tutor.py` already retrieves a research note for the “deeper” tutor style.
- `backend/app/agents/analyst.py` already identifies and privately tracks student knowledge problems; `GET_PROBLEM_STATS` exposes anonymised aggregates to staff workflows.
- `backend/app/agents/assistant.py` already creates staff-reviewed material drafts without naming students.

The existing research implementation is intentionally **course-only**. Keep that behaviour as the `course_grounded` path. Extend it in small, testable stages:

1. **Define request and output models.** Add `ResearchRequest`, `ResearchEvidencePackage`, `CurriculumFit`, and source metadata models. Preserve the existing `ResearchNote` compatibility for deeper tutor explanations.
2. **Add the module map.** Store or derive learning goals, prerequisites, topic sequence, notation glossary, and approved source domains from uploaded material and staff configuration.
3. **Split internal and external modes.** Run course retrieval first. Permit external tools only for the allowed intents and only after the agent records why course material was insufficient.
4. **Add restricted external-source tools.** Start with lecturer-approved sources and authoritative-domain search. Log URLs, access date, and attribution metadata. Do not give the model arbitrary network access.
5. **Implement compatibility classification.** Compare every external finding against the course map and emit the five labels defined above. Add guardrails for labelling, terminology, and assessment claims.
6. **Connect the callers.** Let the Tutor Agent consume a `tutor_brief`; let the Analyst Agent create a minimal research trigger; let the Teaching-Assistant Agent consume staff briefs for its existing approval queue.
7. **Expose clear UI states.** Show “From the lecture,” “Additional context,” “Outside this course,” and “Needs lecturer review” distinctly. In staff views, show source quality, provenance, and research status.
8. **Test adversarially.** Cover different notation, unsupported claims, low-quality sources, protected exam answers, raw student data, stale sources, and an external result that is correct but conflicts with the lecturer's chosen approach.

No automatic publication should be added in any phase.

## Acceptance criteria

The harness is ready when the following behaviours are demonstrably true:

- A lecturer can request two high-quality sources or visual references for one lecture topic and receives a short, cited, licence-aware staff brief.
- A student question that is answerable from the course material does not trigger external search.
- A genuinely missing prerequisite produces a labelled `course_compatible_extension`, which the Tutor Agent can explain without changing course notation.
- A request outside the curriculum is clearly labelled and never presented as exam-relevant.
- A source using a conflicting approach is withheld from the student-facing answer and reported to staff.
- Repeated student difficulties can trigger research from anonymised aggregates, while neither staff nor the agent can identify the affected students from the output.
- A request involving current homework or protected exam material results in formative guidance only.
- Every displayed external claim has a source, access date, curriculum-fit label, and an auditable harness trace.
