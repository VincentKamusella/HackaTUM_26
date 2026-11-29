"""Tutor mode of the chatbot (agents/chatbot.py): a normal chatbot that knows the whole course.

Every question goes to the model and every question gets an answer. The model has the whole knowledge base
of the course as context (services/course_context.py). Where the course covers the question, the answer is
built on the material and cites it. Where it does not, the model explains from its own knowledge and says
once that this is not in the uploaded material. It never refuses because a topic is missing.

Per turn: load the course -> (homework? only hints) -> look at the student's tracked problems on the
topic -> for "Go deeper" pull the research agent's note -> answer in the chosen persona and style ->
guardrails (valid citations, grounding check, homework leak check) -> the analysing agent records what the
question reveals.

Without a model (offline mode, or when the model call fails) the old policy applies: a slide search decides,
and the answer is assembled from the slides it finds.
"""

import base64
import dataclasses
import re

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import chatbot, harness, research
from app.agents.guardrails import strip_invalid_refs, valid_refs
from app.agents.harness import Guardrail, GuardrailResult, RunContext
from app.agents.tools import (
    GET_MY_PROBLEMS,
    GET_RESEARCH_NOTE,
    READ_SLIDE,
    SEARCH_EXAM_TASKS,
    SEARCH_LECTURE,
    page_hit,
    register,
    source_block,
    sources,
)
from app.core.config import get_settings
from app.models import Course, ResearchNote
from app.services import course_context, learner_profile, llm
from app.services import verification as verification_service
from app.services.agent_service import split_task
from app.services.embedding_service import tokenize
from app.services.rag_service import (
    EXPLANATION_STYLES,
    NOT_COVERED,
    Hit,
    best_topic_hit,
    course_idf,
    is_homework_question,
    lexical_verification,
    relevant_hits,
    retrieve,
)
from app.services.verification import Verification  # noqa: F401  (the check's output type, used by tests)

PERSONAS = {
    "tutor": {
        "label": "Tutor",
        "prompt": "Act as a patient tutor: explain the principle step by step so the student can follow along.",
        "intro": "Good question! Here is what the lecture says:",
    },
    "friend": {
        "label": "Study buddy",
        "prompt": "Act as a friendly fellow student: relaxed and encouraging, simple words, but still precise.",
        "intro": "Okay, let's sort this out together 🙂",
    },
    "strict": {
        "label": "Strict examiner",
        "prompt": "Act as a strict examiner: insist on the exact definitions and the lecture's notation, point out "
        "imprecise wording, no small talk.",
        "intro": "Definition and notation as used in the lecture:",
    },
}


class Adapted(BaseModel):
    node: str = Field(description="Exact title of a node from LEARNER STATE")
    how: str = Field(
        description="What you did because of this node's state, at most 10 words, in the language of the answer, "
        "e.g. 'built on it, skipped the basics' or 'explained from the ground up first'"
    )


class TutorAnswer(BaseModel):
    adapted: list[Adapted] = Field(
        default_factory=list,
        description="Decide this first. The nodes from LEARNER STATE that shape this answer. Empty if there is no "
        "LEARNER STATE or none of its nodes is relevant to the question",
    )
    covered: bool = Field(
        description="True if the answer rests mainly on the course material; False if it rests mainly on your "
        "own knowledge because the course does not cover the question"
    )
    answer: str = Field(
        description="Markdown answer to what the student asked. Statements taken from the course material cite "
        "their source like [S1]; statements from your own knowledge carry no citation"
    )
    used_sources: list[str] = Field(description="Refs of sources actually used, e.g. ['S1', 'S3']")


# --- guardrails ----------------------------------------------------------------------------------------


async def _valid_citations(ctx: RunContext, out: TutorAnswer) -> GuardrailResult:
    text, bad = strip_invalid_refs(out.answer, valid_refs(ctx))
    if not bad:
        return GuardrailResult(True, "all citations point to sources the tutor read")
    return GuardrailResult(
        False, f"removed citations of unknown sources {bad}", out.model_copy(update={"answer": text})
    )


def _check_pairs(ctx: RunContext, answer: str) -> list[tuple[str, Hit]]:
    """The pages the verifier reads: the ones the answer cites, else the best matches."""
    hits = sources(ctx)
    cited = sorted({int(r[1:]) for r in re.findall(r"S\d+", answer)})
    pairs = [(f"S{i}", hits[i - 1]) for i in cited if 0 < i <= len(hits)]
    if not pairs:
        best = {h.chunk_id for h in ctx.data.get("hits", [])[:5]}
        pairs = [(f"S{i}", h) for i, h in enumerate(hits, 1) if h.chunk_id in best] or [
            (f"S{i}", h) for i, h in enumerate(hits[:5], 1)
        ]
    return pairs


async def _grounded(ctx: RunContext, out: TutorAnswer) -> GuardrailResult:
    """Second check of the answer: a model verifier online (in the background when the caller allows it, so the
    student does not wait for it), the lexical check offline."""
    if not out.covered:
        ctx.data["verification"] = None
        return GuardrailResult(True, "not covered: nothing to verify")
    hits = sources(ctx)
    result = None
    if ctx.data.get("engine") == "llm" and ctx.data.get("defer_verification"):
        ctx.data["verification"] = None
        ctx.data["verify_later"] = (_check_pairs(ctx, out.answer), out.answer)
        return GuardrailResult(True, "deferred: checked in the background after the answer is shown")
    if ctx.data.get("engine") == "llm":
        result = await verification_service.check(_check_pairs(ctx, out.answer), out.answer)
    verification = result or lexical_verification(hits, out.answer)
    ctx.data["verification"] = verification
    if verification["supported"]:
        return GuardrailResult(True, f"{verification['method']} verification passed")
    if verification.get("corrected_answer"):
        return GuardrailResult(
            False, "unsupported claims removed", out.model_copy(update={"answer": verification["corrected_answer"]})
        )
    return GuardrailResult(False, f"{len(verification['unsupported_claims'])} claim(s) flagged as unverified")


async def _no_homework_solution(ctx: RunContext, out: TutorAnswer) -> GuardrailResult:
    """In homework mode the answer must not reproduce the graded task's content line by line."""
    if not ctx.data.get("homework"):
        return GuardrailResult(True, "no graded assignment involved")
    task_tokens = [set(tokenize(ln)) for h in sources(ctx) if h.is_homework for ln in h.text.splitlines()]
    kept = []
    for line in out.answer.splitlines():
        tokens = set(tokenize(line))
        leak = tokens and any(len(tokens & t) / len(tokens) > 0.7 and len(tokens) > 6 for t in task_tokens)
        if not leak:
            kept.append(line)
    if len(kept) == len(out.answer.splitlines()):
        return GuardrailResult(True, "hints only, no task content reproduced")
    return GuardrailResult(
        False, "removed lines repeating the graded task", out.model_copy(update={"answer": "\n".join(kept)})
    )


MODE = chatbot.register(
    chatbot.Mode(
        name="tutor",
        label="Tutor",
        description="Answers any question. Course topics come from your lecture material, with the slide behind "
        "them; anything else is explained too and marked as not from the course.",
        role="You are a normal, helpful chatbot that knows the whole course: its knowledge base is your context. "
        "You answer every question at the student's level. What the course covers you explain from the numbered "
        "course sources [S#]; what it does not cover you explain from your own knowledge and say so once.",
        tools=[SEARCH_LECTURE, READ_SLIDE, SEARCH_EXAM_TASKS, GET_RESEARCH_NOTE, GET_MY_PROBLEMS],
        guardrails=[
            Guardrail("valid_citations", "Citations must point to sources the tutor actually read.", _valid_citations),
            Guardrail("grounded", "A verifier checks every statement against the sources.", _grounded),
            Guardrail("no_homework_solution", "Graded assignments only get hints.", _no_homework_solution),
        ],
        max_steps=3,
        effort="medium",
        options={
            "personas": [{"name": k, "label": v["label"]} for k, v in PERSONAS.items()],
            "styles": ["standard", "simple", "example", "deeper"],
        },
        placeholder="Ask Delia anything about the lecture…",
    )
)
SPEC = chatbot.spec(MODE)


ADAPT_RULES = [
    "LEARNER STATE in the message is this student's knowledge map right now, plus what their feedback shows. "
    "Before you answer, decide which of its nodes the question touches or needs as a prerequisite, and shape the "
    "explanation to them:",
    "  CAN DO: start from it. Do not re-explain it. Use it as the bridge to what is new and spend the space there.",
    "  PARTLY: one sentence of refresher, then go on.",
    "  CANNOT YET: this is where the explanation has to do its work. Explain it first, from the ground up, in small "
    "steps and plain words, with one concrete example or another angle than the lecture's wording, before you use "
    "it. If the state lists something it builds on that the student can do, start from there.",
    "  Not rated, or not on the map: the normal level.",
    "The state changes the path and the depth of the explanation, never the facts and never the citations. Own "
    "estimates can be wrong: if the question itself shows that the student lacks something listed as CAN DO, "
    "explain it anyway and say so kindly in one sentence.",
    "Tell the student in at most one short sentence what you build on or take slowly. Do not talk about the map "
    "beyond that. An explicit request in the question (simpler, deeper, an example) wins over the state.",
    "List in `adapted` every node that shaped the answer, with its exact title. Leave it empty when no node of "
    "LEARNER STATE is relevant: most small talk and many questions are not.",
]


def system_prompt(
    course: Course, homework: bool, style: str, persona: str, complete: bool = True, adaptive: bool = False
) -> str:
    profile = course.style_profile or {}
    rules = [
        f'You are the AI tutor of the course "{course.title}". Talk like a normal, helpful chatbot: answer what the '
        "student actually asks, directly and completely. Greetings, small talk and follow-ups are fine.",
        (
            "COURSE MATERIAL in the message is the complete knowledge base of this course: everything the lecturer "
            "uploaded, page by page."
            if complete
            else "COURSE MATERIAL in the message is the complete table of contents of this course (every document, "
            "every page heading) plus the full text of the pages closest to the question. Read further pages "
            "with the tools before you rely on them."
        )
        + " From it you know what is part of the course and what is not.",
        "Answer every question. Never refuse, deflect or only point to other material because a topic is missing "
        "from the course material.",
        "Where the course material covers the question, build the answer on it: use its method and notation and "
        "back those statements with their source in square brackets, e.g. [S2]. Judge by meaning, not by wording: "
        "a topic can appear under another name, inside a derivation or in an old exam task. Cite a source only "
        "for what it really says.",
        "Where the course material does not cover it, explain it anyway from your own knowledge, as well as you "
        "would in any chat. Tell the student once, in one short sentence, that this is not in the uploaded course "
        "material. If you already said so earlier in this conversation, do not say it again: just answer. "
        "Statements from your own knowledge carry no [S#] citation. If the course has something closely related, "
        "you may point to it with its source in one sentence.",
        "Set covered=true if the answer rests mainly on the course material, covered=false if it rests mainly on "
        "your own knowledge.",
        "A short follow-up such as 'sure?', 'why?' or 'just explain it' refers to the conversation so far.",
        "Guide towards understanding: explain the principle; on exercise tasks help the student get there instead "
        "of handing over the finished solution.",
        f"Persona: {PERSONAS[persona]['prompt']}",
        f"Explanation style: {EXPLANATION_STYLES.get(style, EXPLANATION_STYLES['standard'])}",
        "For course topics use the lecture's notation "
        f"({', '.join(profile.get('notation', [])) or 'as in the sources'}).",
        "If the student has an open problem on this topic, address exactly that gap.",
        "Do not end with a quiz or check question for the student. When it helps, Delia asks one separately.",
    ]
    if adaptive:
        rules += ADAPT_RULES
    if homework:
        rules.append(
            "HOMEWORK MODE: the question concerns a currently graded assignment. Only give hints "
            "(direction, relevant method, where to read in the slides), never the solution or intermediate results."
        )
    return "\n".join(f"- {r}" for r in rules)


# --- offline policy ----------------------------------------------------------------------------------------


def _lines(hit: Hit) -> list[str]:
    return [ln.strip(" -•") for ln in hit.text.splitlines()[1:] if len(ln.strip()) > 3]


def _best_lines(hit: Hit, query_tokens: set[str], limit: int = 3) -> list[str]:
    lines = _lines(hit)
    scored = sorted(lines, key=lambda ln: -len(query_tokens & set(tokenize(ln))))
    best = [ln for ln in scored[:limit] if query_tokens & set(tokenize(ln))]
    return best or lines[:2]


def _ref(ctx: RunContext, hit: Hit) -> str:
    return next(f"S{i}" for i, h in enumerate(sources(ctx), 1) if h.chunk_id == hit.chunk_id)


def _homework_answer(ctx: RunContext, hits: list[Hit]) -> str:
    parts = [
        "**Homework mode:** this question concerns a graded assignment, so you only get hints on where to read "
        "up in the material."
    ]
    parts += [f'- Have a look at {h.label} ("{h.heading}") [{_ref(ctx, h)}].' for h in hits if not h.is_homework]
    parts.append(
        "**Tip:** first think about which method from these slides fits the task, then write down the first step "
        "yourself."
    )
    return "\n".join(parts)


def _formulas(lines: list[str]) -> list[str]:
    return [ln for ln in lines if re.search(r"[=Θ≤≥]|O\(", ln)][:2]


def _note_section(note: ResearchNote, remap: dict[str, str]) -> list[str]:
    def refs(items: list[str]) -> str:
        mapped = [remap[r] for r in items if r in remap]
        return " ".join(f"[{r}]" for r in mapped)

    c = note.content
    parts = ["**Deeper explanation** (prepared by the research agent from the lecture):"]
    parts += [
        f"- {'**' + i['title'] + ':** ' if i['title'] else ''}{i['explanation']} {refs(i['source_refs'])}"
        for i in c.get("key_ideas", [])
    ]
    for q in c.get("lecturer_says", [])[:2]:
        parts.append(f'- *In the lecture:* "{q["quote"]}" {refs([q["source_ref"]])}')
    example = c.get("worked_example")
    if example:
        parts.append(f"**Worked example** {refs(example['source_refs'])}: {example['problem'].splitlines()[0]}")
        parts += [f"- {s} {refs(example['source_refs'])}" for s in example["steps"][:3]]
    if c.get("pitfalls"):
        parts.append("**Watch out:**")
        parts += [f"- {p['text']} {refs(p['source_refs'])}" for p in c["pitfalls"][:2]]
    if c.get("connections"):
        parts.append(f"**Connected topics:** {', '.join(c['connections'])}")
    return parts


async def _offline(ctx: RunContext, question: str, style: str, persona: str) -> TutorAnswer:
    hits: list[Hit] = ctx.data["hits"]
    if not hits:  # no model and the slide search found nothing: the honest canned answer
        return TutorAnswer(covered=False, answer=NOT_COVERED, used_sources=[])
    if ctx.data.get("homework"):
        return TutorAnswer(covered=True, answer=_homework_answer(ctx, hits), used_sources=[])
    query_tokens = set(tokenize(question))
    parts = []
    focus = ctx.data.get("focus")
    if focus:
        earlier = f"you already asked about this ({focus[7:]})" if focus.startswith("Asked:") else focus.rstrip(".")
        parts.append(f"**📌 Your focus:** {earlier} – let's make sure it sticks this time.")
    parts.append(PERSONAS[persona]["intro"])

    lecture = [h for h in hits if h.kind not in ("exam", "exercise")] or hits  # task statements explain nothing
    shown = lecture[:1] if style in ("simple", "deeper") else lecture[:3]
    for hit in shown:
        lines = _best_lines(hit, query_tokens, limit=2 if style == "simple" else 3)
        parts.append(f"**{hit.label}**" if hit.kind == "recording" else f"**{hit.label} – {hit.heading}**")
        parts += [f"- {line} [{_ref(ctx, hit)}]" for line in lines]

    if style == "example":
        task = next((h for h in sources(ctx) if h.kind == "exam"), None)
        if task is None:
            await ctx.call("search_exam_tasks", query=f"{hits[0].heading} {question}", k=1)
            task = next((h for h in sources(ctx) if h.kind == "exam"), None)
        if task:
            statement, solution = split_task(task)
            parts.append(f"**Example from the course ({task.label}):**")
            parts += [f"- {ln} [{_ref(ctx, task)}]" for ln in statement[:2]]
            parts += [f"- {ln.split(':', 1)[-1].strip()} [{_ref(ctx, task)}]" for ln in solution[:2]]
    if style == "deeper" and ctx.data.get("note"):
        parts += _note_section(ctx.data["note"], ctx.data["note_refs"])

    if persona == "tutor":
        parts.append(
            f"**Key idea:** {(_lines(hits[0]) or [hits[0].heading])[0]} [{_ref(ctx, hits[0])}]"
        )
    elif persona == "friend":
        parts.append("If it doesn't click yet, try *Simpler* or *Example* – shall we take another angle?")
    else:
        formulas = _formulas(_lines(hits[0]))
        if formulas:
            parts.append("**Exact notation:** " + "; ".join(formulas) + f" [{_ref(ctx, hits[0])}]")
        parts.append("Use exactly this notation and wording in the exam.")
    used = sorted(set(re.findall(r"S\d+", "\n".join(parts))), key=lambda r: int(r[1:]))
    return TutorAnswer(covered=True, answer="\n".join(parts), used_sources=used)


# --- streaming ----------------------------------------------------------------------------------------------


def partial_json_string(raw: str, key: str) -> str | None:
    """The value of a string field in a JSON object that is still being streamed (escapes decoded, cut cleanly)."""
    m = re.search(r'"' + re.escape(key) + r'"\s*:\s*"', raw)
    if not m:
        return None
    out, i = [], m.end()
    escapes = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f"}
    while i < len(raw):
        c = raw[i]
        if c == '"':
            break
        if c == "\\":
            if i + 1 >= len(raw):
                break  # escape not complete yet
            n = raw[i + 1]
            if n == "u":
                if i + 6 > len(raw):
                    break
                out.append(chr(int(raw[i + 2 : i + 6], 16)))
                i += 6
                continue
            out.append(escapes.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _answer_stream(on_text):
    """Turn the streamed raw JSON reply into the growing answer text."""
    state = {"sent": 0}

    async def on_delta(raw: str) -> None:
        text = partial_json_string(raw, "answer")
        if text and len(text) > state["sent"]:
            state["sent"] = len(text)
            await on_text(text)

    return on_delta


# --- entry point ------------------------------------------------------------------------------------------------


ATTACHABLE = {"image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf"}


def not_covered(engine: str) -> dict:
    return {
        "answer": NOT_COVERED,
        "sources": [],
        "covered": False,
        "homework_mode": False,
        "verification": None,
        "engine": engine,
        "topic": None,
        "research_used": False,
        "focus": None,
        "run_id": None,
    }


async def _attach_note(ctx: RunContext, note: ResearchNote) -> None:
    """Register the note's lecture sources in this run so its refs can be cited (renumbered)."""
    remap = {}
    for src in note.sources:
        hit = await page_hit(ctx, src["document_id"], src["page"])
        if hit:
            remap[src["ref"]] = register(ctx, [hit])[0][0]
    ctx.data["note"], ctx.data["note_refs"] = note, remap


async def answer(
    db: AsyncSession,
    course: Course,
    question: str,
    *,
    user_id: int | None = None,
    history: list[tuple[str, str]] | None = None,
    style: str = "standard",
    persona: str = "tutor",
    observe: bool = True,
    attachments: list[dict] | None = None,
    defer_verification: bool = False,
    on_text=None,
) -> dict:
    """attachments: [{name, media_type, data (bytes), text}] from the chat upload; PDFs carry extracted text.

    defer_verification: the caller shows the answer at once and runs the check in the background
    (the result's "verify_later" holds what it needs). on_text(answer_so_far): the answer as it streams.
    """
    attachments = attachments or []
    attached_text = "\n".join(a["text"] for a in attachments if a.get("text"))[:3000]
    # files help find the right slides: search with the question plus the text of attached PDFs
    query = f"{question}\n{attached_text}" if attached_text else question
    if len(question.split()) < 4 and history:  # "sure?", "why?": the search needs what was asked before
        earlier = next((text for role, text in reversed(history) if role == "user"), "")
        query = f"{earlier}\n{query}"
    idf = await course_idf(db, course.id)
    ranked = await retrieve(db, course.id, query, k=30 if llm.enabled() else None)
    # The slide search only ranks pages and spots graded assignments. Whether the course covers the question
    # is the model's decision; the search decides only when there is no model.
    hits = relevant_hits(query, ranked[: get_settings().retrieval_top_k], idf)
    if not hits and not llm.enabled():
        return not_covered("offline")

    homework = is_homework_question(question, hits)
    if homework:
        # Point to the lecture concepts the assignment needs instead of the assignment itself.
        task = next(h for h in hits if h.is_homework)
        concepts = await retrieve(db, course.id, task.text, k=4, kinds=["slides", "script"], exclude_homework=True)
        hits = [*[c for c in concepts if c.score >= concepts[0].score * 0.6][:3], task]
    topic_hit = best_topic_hit([h for h in hits if not h.is_homework] or hits)
    topic = topic_hit.heading if topic_hit and topic_hit.kind in ("slides", "script") else None

    ctx = RunContext(db=db, course=course, user_id=user_id, spec=SPEC)
    ctx.data["defer_verification"] = defer_verification
    material, complete = "", True
    if llm.enabled():  # the whole course is the context; every page given in full is a citable source
        everything = await course_context.load(db, course.id)
        full = course_context.select_full(everything, [*hits, *ranked], get_settings().tutor_context_chars)
        refs = {hit.chunk_id: ref for ref, hit in register(ctx, full)}
        material, complete = course_context.render(everything, refs)
    register(ctx, hits)
    ctx.data.update(hits=hits, homework=homework)

    focus = None
    if user_id and topic and not homework:
        mine = await ctx.call("get_my_problems")
        focus = next((p["description"] for p in mine if p["topic"] == topic), None)
        ctx.data["focus"] = focus
    # The learner's state is read new for every answer: a rating changed on the map a second ago already counts.
    profile = (
        await learner_profile.load(db, course.id, user_id) if user_id and not homework else learner_profile.Profile()
    )
    learner = learner_profile.render(profile)
    # no model: the only lever is the amount shown, so a gap the question names switches to the simple form
    weak = [e for e in profile.touching(f"{question} {topic or ''}") if e.state == "gap"]
    offline_style = "simple" if weak and style == "standard" else style
    if style == "deeper" and topic and not homework:
        await _attach_note(ctx, await research.ensure_note(db, course, topic))

    note = ctx.data.get("note")
    convo = "\n".join(f"{role}: {text}" for role, text in (history or [])[-6:])
    closest = ", ".join(f"[{ref}]" for ref, _ in register(ctx, hits))
    # The course material comes first and is the same for every question of the course (pages are numbered in
    # reading order), so providers can cache it; everything that changes per question follows it.
    fixed = f"COURSE MATERIAL:\n{material}" if llm.enabled() else ""
    prompt = (
        (
            (
                f"PAGES A KEYWORD SEARCH RANKS CLOSEST TO THE QUESTION (a hint, not a limit): {closest}\n\n"
                if hits
                else ""
            )
            if llm.enabled()
            else f"SOURCES:\n{source_block([(f'S{i}', h) for i, h in enumerate(sources(ctx), 1)])}\n\n"
        )
        + (
            f"RESEARCH NOTE (lecture-faithful, refs renumbered {ctx.data['note_refs']}):\n{note.content}\n\n"
            if note
            else ""
        )
        + (f"THE STUDENT'S OPEN PROBLEM ON THIS TOPIC: {focus}\n\n" if focus else "")
        + (f"LEARNER STATE (this student's knowledge map right now):\n{learner}\n\n" if learner else "")
        + (f"CONVERSATION SO FAR:\n{convo}\n\n" if convo else "")
        + (
            "FILES THE STUDENT ATTACHED (read them; they show the student's own work or the task they ask about): "
            + ", ".join(a["name"] for a in attachments)
            + (f"\nTEXT OF ATTACHED PDFS:\n{attached_text}" if attached_text else "")
            + "\n\n"
            if attachments
            else ""
        )
        + f"STUDENT QUESTION:\n{question}"
    )
    blocks = [
        {
            "type": "document" if a["media_type"] == "application/pdf" else "image",
            "source": {"type": "base64", "media_type": a["media_type"], "data": base64.b64encode(a["data"]).decode()},
        }
        for a in attachments
        if a["media_type"] in ATTACHABLE
    ]
    head = [{"type": "text", "text": fixed, "cache_control": {"type": "ephemeral"}}] if fixed else []
    content = [*head, *blocks, {"type": "text", "text": prompt}] if head or blocks else prompt
    spec = chatbot.with_system(SPEC, MODE, system_prompt(course, homework, style, persona, complete, adaptive=bool(learner)))
    # The whole course is in the context: the model answers in one call, without tool round trips. Only a course
    # too large for the context (pages given as headings) keeps the tools to read further pages.
    spec = dataclasses.replace(spec, offer_tools=not complete)
    if on_text and not homework:  # graded work is filtered by a guardrail first, so it is not streamed
        ctx.data["on_delta"] = _answer_stream(on_text)
    result = await harness.run(
        spec,
        ctx,
        task=f"tutor:{style}:{persona}",
        prompt=content,
        output=TutorAnswer,
        offline=lambda c: _offline(c, question, offline_style, persona),
        summary=question,
    )
    out = result.output
    if result.engine == "llm":  # what the model says it adapted to, checked against the real map
        adapted = learner_profile.confirm(profile, [(a.node, a.how) for a in out.adapted])
    elif offline_style != style:
        adapted = learner_profile.confirm(profile, [(e.title, "kept short and simple: this is a gap") for e in weak])
    else:
        adapted = []
    learner_meta = {"adapted": adapted, "learner_level": profile.level}
    used = {r.strip("[] ") for r in out.used_sources} | set(re.findall(r"S\d+", out.answer))
    cited = [h.source(f"S{i}") for i, h in enumerate(sources(ctx), 1) if f"S{i}" in used]
    if not out.covered:
        if result.engine != "llm" or not out.answer.strip():
            return not_covered(result.engine) | {"run_id": result.run_id}
        # not in the course: the model explained it from its own knowledge (and pointed to related pages)
        return not_covered("llm") | {
            "answer": out.answer,
            "sources": cited,
            "run_id": result.run_id,
            "attachments_read": bool(attachments),
        } | learner_meta
    return {
        "verify_later": ctx.data.get("verify_later"),
        "answer": out.answer,
        "sources": cited,
        "covered": True,
        "homework_mode": homework,
        "verification": ctx.data.get("verification"),
        "engine": result.engine,
        "topic": topic,
        "research_used": note is not None,
        "focus": focus,
        "run_id": result.run_id,
        # offline, photos cannot be read; PDFs only through their extracted text
        "attachments_read": bool(attachments) and (result.engine == "llm" or bool(attached_text)),
    } | learner_meta
