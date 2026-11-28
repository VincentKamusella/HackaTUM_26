# Teaching-Assistant Agent Harness

## Purpose

LernLoop's Teaching-Assistant Agent is the teaching team's draft partner. It turns course material and anonymised learning signals into useful, lecturer-reviewable teaching artefacts: clearer explanations, practice activities, FAQs, tutorial sheets, mock exams, task variants, concise summaries of recurring problems, and the course knowledge map.

It is **not** a student-facing chatbot, an autonomous publisher, or a substitute for academic judgement. It helps the teaching team see what students are struggling with and prepares a grounded first draft. A lecturer or authorised tutor owns the decision to edit, approve, publish, reject, or discard every draft.

The agent's value is the closed teaching loop:

```text
Anonymous questions, comments, exam-practice feedback, and learning signals
                                  |
                                  v
                       Cluster and Analyst Agents
                                  |
                                  v
                 Teaching-Assistant Agent diagnoses the teaching need
                                  |
                 +----------------+----------------+
                 v                                 v
        Uses course material                Requests an evidence package
       and lecturer style                   from the Research Agent
                 |                                 |
                 +----------------+----------------+
                                  v
                       Lecturer-reviewable draft
                                  |
                   review / edit / approve / reject
                                  |
                                  v
                    Students see approved material only
```

The agent works for lecturers and tutors, never for an individual student. Student-facing conversation and personalised help remain the Tutor Agent's responsibility.

## Product fit

The product aims to make real exam practice more useful, identify what each student needs to improve, and give staff an anonymous overview of recurring difficulties. The Teaching-Assistant Agent turns that overview into an actionable teaching response without eroding privacy or lecturer control.

It supports these product principles:

- Student questions to tutors or lecturers remain private. Problem clusters show anonymous questions and student comments, never authors.
- The agent works from aggregate patterns and minimum necessary excerpts, not student profiles.
- Course material defines language, notation, scope, difficulty, and assessment expectations.
- The Research Agent may add an evidence package when lecture material is genuinely insufficient; the Teaching-Assistant Agent does not conduct unrestricted web research itself.
- Materials are generated in English and follow the lecturer's style profile. Established course terms, symbols, and quotations remain unchanged.
- Generated content is clearly a draft until a staff member reviews and approves it.

## Scope and non-goals

### In scope

- Labelling and summarising anonymous problem clusters for the teaching team.
- Recommending an appropriate response to a recurring learning difficulty.
- Drafting a single explanatory slide, FAQ entry, practice exercise, tutorial sheet, mock exam, or assessment-task variant.
- Adapting structure, notation, wording, density, and visual direction to the lecturer's uploaded materials and style profile.
- Connecting a draft to its learning objective, source material, student-problem evidence, exam relevance, and review requirements.
- Requesting a bounded Research Agent evidence package when the course material cannot safely support a needed addition.
- Creating and maintaining a source-grounded knowledge graph from the lecturer's uploaded materials.
- Reconciling the graph after every successful lecturer upload while preserving approved structure and valid student progress.
- Representing mathematical notation as structured LaTeX that is rendered as mathematics in the map, not visually rewritten as prose such as “gamma” or “delta U”.
- Producing suggestions for staff, such as “clarify prerequisite first” or “add one worked example,” rather than changing course material directly.

### Out of scope

- Publishing, emailing, uploading, or changing any student-visible material without explicit staff approval.
- Giving a student a direct answer, grading a student, or seeing an identifiable student record.
- Identifying the author of a question, comment, exercise response, or exam-practice attempt.
- Inventing a learning objective, changing a syllabus, or declaring what will be assessed.
- Reusing an old exam verbatim, disclosing a protected solution, or creating material that enables cheating on current graded work.
- Directly browsing the unrestricted web, selecting external sources without the Research Agent, or copying external visuals.

## Operating modes

| Mode | Trigger | Main result | Default audience |
| --- | --- | --- | --- |
| `label_cluster` | New or changed problem cluster | Topic, shared problem, learning objective, likely misconception, priority context. | Staff |
| `recommend_response` | Staff opens a cluster or problem overview | Recommended intervention and reason: clarification, FAQ, practice, tutorial, slide, or lecturer follow-up. | Staff |
| `draft_slide` | Staff selects an explanatory-slide response | One concise slide with speaker notes and citations. | Draft for staff review |
| `draft_faq` | A question recurs and has a concise course-grounded answer | A question, answer, source list, and optional staff note. | Draft for staff review |
| `draft_exercise` | Students need practice on a defined objective | A new task, three graduated hints, model solution, difficulty, and Bloom level. | Draft for staff review |
| `mock_exam` | Staff requests exam practice | New exam-style tasks, time budget, point scheme, coverage matrix, and source provenance. | Draft for staff review |
| `tutorial_sheet` | Several current clusters need a coordinated response | Facilitator run sheet and tasks derived from the top anonymous problem patterns. | Draft for staff review |
| `task_variants` | Staff chooses an existing approved exam/exercise task | Equivalent variants, complete solutions, and marking scheme. | Draft for staff review |
| `sync_knowledge_map` | A lecturer upload is successfully ingested, replaced, deleted, or explicitly re-synchronised. | A source-grounded dependency-graph revision and clear change set. | Staff draft; approved map remains visible to students until review. |
| `research_handoff` | Course sources do not support a safe response | A scoped request to the Research Agent, then a draft based on its returned evidence package. | Staff |

Every mode stays narrow: one cluster, one topic, one learning objective, or one staff request. It must not generate a broad course redesign in response to vague evidence.

## Input contract

Every run receives a typed staff request. It includes only the data required for the requested artefact.

```json
{
  "intent": "draft_exercise",
  "course_id": 42,
  "requested_by_role": "lecturer | tutor",
  "target": {
    "cluster_id": 19,
    "topic": "shortest paths",
    "learning_objective": "Select and justify the taught shortest-path algorithm"
  },
  "problem_evidence": {
    "anonymous_summary": "Students confuse a negative edge with a negative cycle.",
    "aggregate_count": 12,
    "exam_relevance": 0.81,
    "sample_excerpts": ["What happens when an edge is negative?"],
    "comments_included": true
  },
  "constraints": {
    "language": "en",
    "student_facing_after_approval": true,
    "homework_mode": false,
    "artifact_kind": "exercise",
    "difficulty": 3,
    "must_use_course_notation": true,
    "must_be_new": true
  },
  "course_context": {
    "style_profile": "course style profile reference",
    "source_refs": ["S1", "S2"],
    "research_package_id": null
  }
}
```

Input rules:

- `requested_by_role` must be staff. The UI and API deny student-originated material-generation requests.
- A cluster request includes anonymous texts, aggregate statistics, and mapped course references only. It never includes author IDs, names, emails, or raw private tutor conversations.
- The agent receives an explicit learning objective where one exists. If the request lacks a clear objective, it may label the evidence or ask for staff clarification; it must not fabricate an objective merely to generate material.
- `homework_mode` or a current graded-assessment context limits the response to staff-only diagnostic support or hint-oriented material. It cannot create an answer key for students.
- A Research Agent package is an immutable, cited input. The Assistant Agent may use it but must retain its curriculum-fit label and limitations.
- A map synchronisation request is emitted by the ingestion pipeline, not by a student action. It includes the changed document, the complete current course corpus, the current approved graph revision, and document/version fingerprints. A manual staff re-sync uses the same request shape.

## Evidence and source policy

The Teaching-Assistant Agent creates from the course, not from general model knowledge. It follows this priority order:

1. **Course sources:** uploaded slides, scripts, recordings, lecturer-approved examples, old exams with official solutions, and published learning objectives.
2. **Assessment sources:** old exams and non-graded exercises, used to match structure, point logic, command verbs, and difficulty without copying protected wording or answers.
3. **Approved research packages:** structured output from the Research Agent, including external sources, curriculum-fit classification, licence notes, and limitations.
4. **Anonymous aggregate evidence:** cluster labels, counts, comments, misconceptions, and the problem overview. This determines *why* an intervention is useful; it is not factual course evidence on its own.

The agent may use anonymous evidence to name the learning problem, but all subject-matter claims in a student-visible draft must be supported by course sources or an approved compatible research package. An external claim remains labelled as an extension when the Research Agent classified it that way.

The agent preserves the lecturer's terminology, notation, method choice, and level of formality. A source using a correct but incompatible approach is not silently translated into course material; it requires a visible staff warning or is excluded.

## Knowledge map: upload-synchronised course graph

The knowledge map is a first-class Teaching-Assistant artefact, not a static diagram created once at the start of a course. It is the course's living, source-grounded prerequisite graph: exam topics are built from concepts, and concepts are built from atomic skills that can be checked individually.

```text
Professor uploads or changes course material
                    |
                    v
          Document ingests successfully
                    |
                    v
     Teaching-Assistant Agent runs sync_knowledge_map
                    |
       compare course corpus + approved graph revision
                    |
          +---------+----------+----------+
          v                    v          v
   keep unchanged nodes   propose changes  record no impact
          |                    |
          +---------+----------+
                    v
       staff reviews graph revision and diff
                    |
             explicit approval
                    |
                    v
      students see the approved graph revision
```

### Graph model

The graph is a directed acyclic graph, not a simple chapter list. An edge `parent → child` means the parent topic or concept **requires** the child. Shared foundations appear once and can support multiple topics.

```text
Course
  └─ Exam topic
       ├─ Core concept
       │    └─ Atomic skill (one checkable idea)
       └─ Shared prerequisite
```

Each node has a stable key, kind (`topic`, `concept`, or `atom`), a concise explanation, source references, prerequisite edges, known misconceptions where supported, and—at atomic level—a short check question. Exam and exercise uploads add links from relevant tasks or subtasks to the concepts needed to solve them. The graph therefore supports both the student's “what am I missing?” view and the staff's anonymous overview of where learning difficulties cluster.

### Synchronisation rule

Every successful staff upload is a graph-synchronisation event. This includes uploaded lecture slides, scripts, lecture recordings or transcripts, old exams, exercises, and staff-approved supplementary documents. The document must first complete ingestion; a failed or still-processing document never changes the graph.

The synchronisation job:

1. Reads the newly ingested document and its page/slide references.
2. Reads the existing approved graph, pending graph revision, course learning objectives, task links, and the relevant course corpus.
3. Determines whether the upload adds, changes, removes, or merely repeats a course concept, dependency, formula, symbol, misconception, or exam-task relation.
4. Produces an incremental graph revision: unchanged confirmed nodes remain stable; new or changed nodes and edges are proposed with evidence; obsolete material is marked for staff review rather than silently removed.
5. Stores the source document ID, page/slide references, content fingerprint, and synchronisation result so a later upload can be reconciled rather than rebuilding blindly.
6. Notifies staff only when there is a meaningful proposed change, unresolved notation, an ambiguous dependency, or a source conflict. A no-impact upload is recorded quietly.

On the first usable course upload, the agent creates an initial **draft** graph from the uploaded materials. It must not use outside knowledge to fill perceived foundations. If a prerequisite is required to understand the course but is not documented, it may create a staff-only proposal labelled `needs_source_or_confirmation`; it is not shown to students until staff confirms it.

### Revision, approval, and student continuity

Graph synchronisation is automatic; student-visible graph replacement is not. The latest confirmed graph remains available to students while staff reviews a proposed revision. A lecturer or authorised tutor can approve all or selected proposed changes, reject them, edit them, or request a re-sync.

When a node is unchanged in meaning, preserve its stable identity and the student states attached to it (`unknown`, `gap`, `mastered`) even if its source list grows. When a node is split, merged, renamed, or removed, the revision must show a migration preview:

- which previous node it replaces or supersedes;
- whether existing student states can safely migrate;
- which states need staff confirmation or must remain attached to an archived node;
- the source evidence that motivated the change.

Never delete a confirmed node, prerequisite edge, check question, diagnosis link, or student state merely because one document changed. Mark it as superseded or proposed for removal and require staff review. This preserves learning-history integrity as the lecturer improves the course material over time.

### Mathematical notation and LaTeX rendering

Mathematical notation is data, not prose. The knowledge map stores formulas and symbols as structured LaTeX alongside their course references, then renders the LaTeX with the trusted client-side math renderer. Students and staff see mathematical notation, not text substitutes.

| Source meaning | Stored representation | Visible map rendering |
| --- | --- | --- |
| Greek symbol theta | `"latex": "\\theta"` | \(\theta\) |
| Change in internal energy | `"latex": "\\Delta U"` | \(\Delta U\) |
| Indexed variable | `"latex": "T_{H4}"` | \(T_{H4}\) |
| Fraction or relation | `"latex": "\\frac{a}{b} = c"` | \(\frac{a}{b} = c\) |

Rules for every map revision:

- Preserve the lecturer's symbols and notation exactly when they can be verified from the uploaded source. Never visibly rewrite `\(\gamma\)` as “gamma,” `\(\Delta U\)` as “delta U,” or `\(\omega_1\)` as “omega one.”
- Keep formula source in a typed field such as `formula_latex` or an inline `math` segment, separate from prose. Do not store raw HTML, rendered SVG, or an untyped string that the client has to guess is mathematics.
- Render formula fields in KaTeX/MathML-backed math mode in node titles, descriptions, edge reasons, check questions, misconceptions, and source previews. Formula-only nodes use display math where layout permits.
- Keep normal conceptual prose as prose. Only symbols and formulas use LaTeX; this avoids turning an entire explanation into a fragile math string.
- If PDF/PPTX extraction turns a symbol into an ambiguous textual token, inspect the original page or slide render. If the notation cannot be verified, flag `notation_uncertain` for staff review rather than inventing LaTeX.
- Do not display raw LaTeX commands such as `\theta` or textual symbol explanations as a fallback. A rendering failure is a staff-visible validation failure; the node stays out of the student-approved revision until repaired.
- Accessibility metadata may provide a non-visible spoken label for assistive technology. It is not a visual replacement for the mathematical symbol.

Example node payload:

```json
{
  "key": "first_law_cycle",
  "kind": "atom",
  "title": {"text": "First law for a cycle"},
  "description": [
    {"text": "For a closed cycle, the change in internal energy is "},
    {"latex": "\\Delta U = 0", "display": false},
    {"text": "."}
  ],
  "formulae": [
    {"latex": "\\oint dU = 0", "source_refs": ["S4"]}
  ],
  "source_refs": ["S4"],
  "notation_status": "verified"
}
```

The renderer receives only validated LaTeX and renders it using the platform's trusted math component. The agent never supplies executable markup. Existing fallback notation parsing may help migrate legacy plain-text map data, but all new or revised content must preserve structured LaTeX once verified.

### Knowledge-map revision contract

```json
{
  "intent": "sync_knowledge_map",
  "trigger": "document_uploaded | document_replaced | document_deleted | manual_resync",
  "course_id": 42,
  "changed_documents": [
    {"document_id": 17, "kind": "slides", "fingerprint": "sha256:…", "pages": [1, 2, 3]}
  ],
  "base_revision": 6,
  "result": "no_change | draft_ready | needs_review | blocked",
  "changes": {
    "added_nodes": [],
    "updated_nodes": [],
    "proposed_removals": [],
    "added_edges": [],
    "removed_edges": [],
    "task_links": [],
    "notation_warnings": []
  },
  "evidence": [
    {"change_id": "node:bellman_ford", "source_refs": ["S1", "S2"], "reason": "…"}
  ],
  "migration_preview": [],
  "review_checklist": [
    "Every node and edge is source-grounded",
    "DAG and depth validation passed",
    "LaTeX compiled successfully",
    "Student states are preserved or explicitly migrated",
    "No unapproved node will be shown to students"
  ]
}
```

## Workflow

### 1. Understand the teaching need

The agent reads the target cluster or staff request, mapped slide, learning objective, anonymous comments, current problem statistics, and assessment relevance. It identifies the **shared conceptual need**, not a list of individual questions.

It then classifies the best next step:

- a short clarification when the existing material already contains the answer;
- an FAQ when the same question recurs and the answer is compact;
- a slide when a visual or step-by-step explanation is missing;
- an exercise when students need active practice;
- a tutorial sheet when several high-priority clusters need coordinated discussion;
- lecturer follow-up when the evidence is ambiguous, sensitive, or outside the assistant's scope;
- a Research Agent handoff when course evidence is insufficient.

### 2. Gather and validate course context

The agent retrieves the smallest relevant set of course sources, plus representative old exam tasks only when assessment structure matters. It reads the lecturer style profile for language, density, notation, slide conventions, and common terminology.

It checks that the learning objective and proposed intervention align. For example, it does not create a long proof-oriented task when the module objective is only to apply a given algorithm, and it does not treat an unassessed outside topic as exam preparation.

### 3. Synchronise the knowledge map after an upload

After every successful staff upload, replacement, or deletion, the agent runs `sync_knowledge_map` in the background. It reconciles the complete current course corpus with the current graph revision rather than treating the latest file as an independent syllabus.

The assistant creates a staff-reviewable graph diff when the upload adds or changes a topic, concept, atomic skill, dependency, formula, notation, exam link, check question, or known misconception. It preserves stable nodes and valid student states, records a no-change result when appropriate, and never exposes a draft revision to students.

For a lecture upload, the agent updates conceptual structure and source references. For an old-exam or exercise upload, it additionally links tasks and subtasks to the nodes required to solve them. For a replacement or deletion, it identifies stale source references and asks staff to approve the proposed migration rather than silently discarding affected knowledge.

### 4. Request research when needed

If the course material cannot answer the teaching need, the Assistant Agent creates a bounded `research_handoff` rather than filling the gap from its own general knowledge. It supplies:

- the topic and learning objective;
- course sources already checked;
- the anonymous, aggregated reason research is needed;
- the desired artefact and constraints, such as a visual reference or a compatible prerequisite explanation.

The Research Agent returns an evidence package. The Assistant Agent may proceed only if the package is `course_grounded` or `course_compatible_extension`; it preserves its source references, required student label, and limitations. `outside_curriculum`, `conflicts_with_course`, and `insufficient_evidence` packages become staff notes, not student-visible teaching content.

### 5. Generate a bounded draft

The agent generates one reviewable artefact, with a rationale and citations. It must make an original exercise, task variant, or mock-exam task rather than reproducing source material. For cluster-based material, it addresses the misconception or gap without quoting a distinctive student message unless staff explicitly approves an anonymised excerpt.

### 6. Validate and package for review

Before storage, the harness runs all guardrails. A passing draft is stored with `draft` status, never `published`. The review package shows source links, the learning objective, anonymised evidence summary, generation engine, time-saved estimate, warnings, and a checklist of decisions for the reviewer.

The reviewer can edit, approve, reject, or return the draft for revision. Publishing is a separate action. If a published draft is tied to a cluster, staff may mark that cluster addressed; new questions can reopen it.

## Artefact contracts

### Cluster label and response recommendation

```json
{
  "topic": "...",
  "summary": "Shared comprehension problem in anonymous, neutral language.",
  "learning_objective": "...",
  "likely_misconception": "...",
  "recommended_action": "clarification | faq | slide | exercise | tutorial | lecturer_follow_up | research_handoff",
  "reason": "...",
  "source_refs": ["S1"],
  "privacy_note": "No individual student is identified."
}
```

### Student-visible draft envelope

Every content type is wrapped in the same review envelope:

```json
{
  "status": "draft | needs_review | blocked",
  "artifact_kind": "slide | faq | exercise | exam | tutorial | variant | knowledge_map_revision",
  "title": "...",
  "learning_objective": "...",
  "student_problem_addressed": "Anonymous aggregate summary only.",
  "content": {},
  "source_refs": ["S1", "S2", "E1"],
  "curriculum_fit": "course_grounded | course_compatible_extension",
  "student_label": "From the lecture | Additional context beyond the uploaded lecture material",
  "review_checklist": [
    "Source citations checked",
    "Notation matches this course",
    "No student is identifiable",
    "Assessment and copyright checks completed"
  ],
  "warnings": [],
  "trace_id": "agent run identifier"
}
```

Content-specific requirements:

| Artefact | Required content | Special rule |
| --- | --- | --- |
| Explanatory slide | Title, 3–6 concise points, an optional course-grounded example, speaker notes. | It resolves one learning problem, rather than restating a whole lecture. |
| FAQ | Shared question, concise answer, source citations. | Avoids a personal or private-question tone. |
| Exercise | Self-contained task, exactly three graduated hints, solution for staff, difficulty, Bloom level. | Hints progress from direction to method to first step and do not reveal the solution. |
| Mock exam | New tasks, points, expected duration, learning-objective × Bloom coverage matrix, staff solution. | Mimics style and level without copying old-exam wording or answers. |
| Tutorial sheet | Prioritised tasks, misconception notes, facilitator run sheet, timing. | Uses aggregate cluster patterns, never individual student histories. |
| Task variants | Equivalent task versions, solutions, and marking scheme. | Keeps learning objective and difficulty; changes the problem instance substantially. |
| Knowledge-map revision | Source-grounded nodes, prerequisite edges, task links, formula/symbol fields, a diff, and a student-state migration preview. | Runs after every successful staff upload; only an approved revision is student-visible. All verified mathematics renders from structured LaTeX. |

## Tool boundary

The harness exposes only typed, course-scoped, read-only tools. Each tool call is logged. The agent has no publication tool, no direct access to student accounts, and no unrestricted external-web tool.

| Tool | Purpose | Availability |
| --- | --- | --- |
| `get_cluster` | Read anonymous cluster questions and comments. | Cluster tasks only |
| `get_problem_stats` | Read anonymised counts and examples of recurring problems. | Staff analysis and response planning |
| `search_lecture`, `read_slide` | Find and inspect course-grounded content. | All relevant tasks |
| `search_exam_tasks` | Inspect past assessment structure and official solutions. | Exercise, exam, tutorial, and variant tasks; not current graded work |
| `get_module_structure` | Read approved learning objectives, topic relationships, and exam relevance. | All relevant tasks |
| `get_style_profile` | Read lecturer-approved language, notation, and layout conventions. | Student-visible draft tasks |
| `get_knowledge_graph` | Read the approved graph, pending revision, stable node identities, task links, and student-state migration impact. | Knowledge-map synchronisation only |
| `get_document_content` | Read the newly ingested document and exact slide/page references, including a source render where notation extraction is uncertain. | Knowledge-map synchronisation only |
| `validate_latex` | Parse and render structured LaTeX in a trusted renderer; returns success, not executable markup. | Knowledge-map synchronisation and staff preview |
| `request_research` | Send a bounded request to the Research Agent and receive its evidence package. | Only when course sources are insufficient |
| `get_research_package` | Reuse an approved, current research package. | Staff tasks with matching scope |

The current repository already has course retrieval, task retrieval, style-profile extraction, a concept-map data model, map validation, staff approval, and client-side KaTeX rendering. Formalising graph reads, exact-document reads, and LaTeX validation as typed tools makes each upload synchronisation auditable and avoids relying on a prompt to preserve notation.

## Guardrails and release rules

Every assistant run is evaluated before the draft is stored or handed to a reviewer.

| Guardrail | Check | Repair or outcome |
| --- | --- | --- |
| Staff authorisation | The request originates from a lecturer or tutor role. | Reject non-staff requests. |
| Course scope | The requested content has a course topic and learning objective. | Ask for clarification or create a staff-only label, never a broad draft. |
| Citation validity | Every factual student-visible claim cites a source actually retrieved in this run or an approved research package. | Remove unsupported claims; block if no grounded content remains. |
| Semantic grounding | Citation text supports the claim, not merely the topic keyword. | Remove or rewrite the claim. |
| Notation and style fidelity | Terms, symbols, methods, language, and slide density fit the course profile. | Repair where evidence supports it; otherwise flag for staff review. |
| Upload synchronisation | A graph revision runs only after successful staff ingestion and is reconciled against the entire current corpus and base revision. | Record no change, produce a draft diff, or block on an inconsistent base revision. |
| Graph validity | Nodes and task links are unique and source-grounded; edges form an acyclic prerequisite DAG within the configured depth. | Reject invalid revision; retain the last approved graph. |
| Revision continuity | Existing node identities, task links, and student states are preserved or have an explicit staff-reviewed migration. | Do not delete or remap silently. |
| Mathematical notation | Formula and symbol fields contain source-verified, validated LaTeX and compile in the trusted renderer. | Flag `notation_uncertain` or block the affected draft node; never show raw commands or textual Greek substitutes. |
| Research boundary | External content carries its curriculum-fit label and required limitations. | Relabel or withhold it from student-visible material. |
| Privacy and anonymity | No name, identifier, personal history, raw private chat, or re-identifiable combination appears. | Redact; block where safe redaction is not possible. |
| Assessment integrity | No direct answer to current graded work; exam or exercise material follows the configured hint and release rules. | Convert to formative/hint-oriented support or block. |
| Originality and copyright | New tasks are materially distinct from source tasks; external visual usage has appropriate rights and attribution. | Regenerate, downgrade to a reference, or block. |
| Publication state | All generated material is stored as a draft. | Block any attempted automatic publication. |

The existing implementation already enforces a source-reference guardrail, a student-name scrubber, and a draft → publish/reject workflow. The upgraded harness should add semantic grounding, non-name privacy detection, original-task similarity detection, explicit curriculum-fit preservation, and a hard staff-authorisation guardrail.

## Relationships with the other agents

### Research Agent

- Supplies authoritative, bounded evidence packages when course material is incomplete or staff requests a source, graphic, or broader module context.
- Remains responsible for external-source quality, curriculum-compatibility classification, attribution, and limitations.
- Does not publish material or decide the pedagogical artefact.
- Does not silently define the knowledge graph from external sources. Upload-synchronised graph structure remains course-grounded; research can only create a clearly labelled staff proposal when the lecturer requests it.

### Analyst Agent

- Identifies a student's likely knowledge gap or misconception from chat, practice, and real-exam feedback.
- Updates the student's private focus record and the staff's anonymous overview.
- Gives the Assistant Agent aggregate insight and topic context, not an individual diagnosis or private transcript.
- May propose missing atomic skills from repeated diagnosed errors, but those nodes enter the same reviewable graph revision and cannot bypass upload grounding or staff approval.

### Tutor Agent

- Is the only normal student-facing conversational agent.
- Uses approved material and research-backed explanations to help a student; it does not expose internal assistant prompts, traces, or staff-only drafts.
- May direct the student to a published FAQ, slide, or exercise once staff has approved it.

### Lecturer and tutor

- Initiate work, set scope, and supply any course-specific constraints.
- Review drafts, make editorial and assessment decisions, and explicitly publish or reject them.
- Can flag a draft as useful, inaccurate, off-style, or unsuitable; those decisions should feed future evaluation, not automatically retrain behaviour during a course run.

## Implementation plan for the current codebase

The current project already has a good, working foundation:

- `backend/app/agents/assistant.py` defines the staff-only Assistant Agent, its whitelisted tools, and basic citation/anonymity guardrails.
- `backend/app/services/agent_service.py` creates explanatory-slide, exercise, and FAQ drafts from clusters and course style data.
- `backend/app/services/clustering_service.py` uses the agent to label a shared problem and likely misconception.
- `backend/app/services/exam_service.py` and `backend/app/services/variant_service.py` use it for mock exams, tutorial sheets, and variants.
- `backend/app/api/routes/materials.py` enforces the existing draft, review, publish, reject, and unpublish flow.
- `backend/app/services/concept_map.py` already validates a prerequisite DAG, connects exam subtasks to required nodes, diagnoses root causes, and supports draft-map approval.
- `backend/app/api/routes/concepts.py` already exposes the map, map import/research draft flow, and staff approval endpoints.
- `frontend/js/conceptmap.js` and `frontend/js/mathfmt.js` already render map content and mathematical notation with KaTeX; this harness makes structured, source-verified LaTeX mandatory for new revisions.
- `backend/app/agents/research.py` provides the course-grounded research base; [research.md](research.md) specifies the controlled external-research extension.

Implement the fuller harness in incremental steps:

1. **Normalise task envelopes.** Replace task-specific loose outputs with a shared `AssistantRequest` and `AssistantDraftEnvelope`, while keeping the existing slide/exercise/FAQ schemas as `content` types.
2. **Introduce graph revisions.** Add a `KnowledgeMapRevision` record with source fingerprints, base revision, change set, approval status, and a node/state migration preview. Treat the existing `MapSpec` as the validated graph payload within a revision.
3. **Hook into ingestion.** After `store_and_ingest` completes successfully, enqueue `sync_knowledge_map`. Re-run it after staff document replacement or deletion. Debounce rapid multi-file uploads into one course-level reconciliation while retaining every source reference.
4. **Preserve graph continuity.** Match unchanged nodes by stable identity and source-backed semantic equivalence; present additions, merges, splits, and removals as reviewable changes. Never replace the last approved graph or erase student state automatically.
5. **Make mathematics structured.** Extend node, edge, check-question, and misconception schemas with typed LaTeX segments/fields. Validate every field with the same trusted KaTeX renderer used by the UI and require a source reference for every formula or symbol.
6. **Formalise course context.** Add typed tools or services for module structure, learning objectives, style profile, graph state, and task constraints instead of relying only on prompt text.
7. **Add a response recommendation stage.** For each cluster, produce an explicit intervention recommendation before generating a draft. Let staff accept a recommendation or choose another artefact.
8. **Add Research Agent handoffs.** Pass a minimal, structured request and consume the returned package without exposing external research directly to students.
9. **Strengthen checks.** Add semantic citation validation, privacy-entity scanning, source-task similarity checks, assessment-integrity checks, curriculum-fit propagation, graph-DAG validation, and LaTeX compilation checks.
10. **Improve reviewer context.** Surface learning objective, aggregate evidence, source provenance, map revision diff, notation warnings, migration impact, and a clear “student-visible after approval” state in the staff UI.
11. **Add evaluations.** Test correct drafts, off-notation drafts, unverifiable claims, copied task variants, hidden answer leakage, named-student leakage, external conflicts, automatic-publication attempts, upload-driven graph updates, node-state migrations, and LaTeX rendering failures.

No implementation phase should grant the agent a publish capability or direct access to identifiable student information.

## Acceptance criteria

The harness is ready when all of these behaviours are demonstrably true:

- A cluster of anonymous comments can be labelled and mapped to a course learning objective without identifying any student.
- Staff can see a recommended intervention, choose a draft type, and receive a concise, cited draft in the lecturer's style.
- An explanatory slide addresses one real learning problem and carries its source links, speaker notes, and review checklist.
- A generated practice exercise has exactly three non-spoiling hints, a staff-only solution, and a stated difficulty and Bloom level.
- A mock exam and task variants are meaningfully new, preserve intended difficulty and objectives, and do not copy protected source wording or answers.
- A missing-course-content request triggers the Research Agent; incompatible or out-of-curriculum research does not become student-visible teaching material.
- The first successful lecturer upload creates a source-grounded knowledge-map draft, and every later successful upload, replacement, or deletion produces either a reconciled draft revision or an auditable no-change result.
- The knowledge map remains a valid prerequisite DAG with source-linked topics, concepts, atomic skills, and relevant exam-task links.
- A graph revision preserves stable nodes and student progress; merges, splits, removals, and uncertain prerequisites are visible to staff before they take effect.
- Every verified formula and Greek or indexed symbol in the knowledge map is stored as structured LaTeX and renders as mathematics. Raw LaTeX commands and visual text substitutes such as “gamma” do not reach the approved student map.
- Ambiguous extracted notation is held for staff review rather than being guessed or silently converted.
- Every student-visible fact is traceable to course material or a labelled compatible research package.
- Private questions and individual learning records cannot appear in a staff draft, source trace, or generated notification.
- Every generated material record is `draft` until a lecturer or authorised tutor explicitly publishes it.
