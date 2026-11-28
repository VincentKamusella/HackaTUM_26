"""Research agent: a deeper, better-structured explanation of one lecture topic – strictly from the lecture.

It gathers everything the course says about a topic (slides, what the lecturer said in the recording,
old exam tasks with solutions, the "typical mistakes" slide) and rearranges it into a study note.
It must not add methods, notation or facts the lecture does not contain; guardrails drop any item
that is not backed by a cited lecture source. The tutor uses these notes for "Go deeper" answers.
"""

import re

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import harness
from app.agents.guardrails import cited_hits, foreign_notation, supported, unknown_vocabulary, valid_refs
from app.agents.harness import AgentSpec, Guardrail, GuardrailResult, RunContext
from app.agents.tools import (
    READ_SLIDE,
    SEARCH_EXAM_TASKS,
    SEARCH_LECTURE,
    SEARCH_RECORDINGS,
    register,
    sources,
)
from app.models import Course, ResearchNote
from app.services.embedding_service import embed, tokenize
from app.services.exam_practice import parse_task
from app.services.rag_service import course_idf, retrieve


class Idea(BaseModel):
    title: str = Field(description="Short name of the idea, in the lecture's terms")
    explanation: str = Field(description="Clear explanation using only the lecture's content and notation")
    source_refs: list[str] = Field(description="Sources backing this idea, e.g. ['S1', 'S3']")


class Example(BaseModel):
    problem: str = Field(description="A worked example taken from the lecture or an old exam task")
    steps: list[str] = Field(description="Solution steps, exactly in the lecture's notation")
    source_refs: list[str]


class Pitfall(BaseModel):
    text: str = Field(description="A typical mistake the lecture itself warns about")
    source_refs: list[str]


class Quote(BaseModel):
    quote: str = Field(description="What the lecturer said in the recording, near-verbatim")
    source_ref: str


class ResearchDraft(BaseModel):
    summary: str = Field(description="Two to three sentences: the core of the topic as the lecture presents it")
    key_ideas: list[Idea]
    worked_example: Example | None = None
    pitfalls: list[Pitfall] = []
    lecturer_says: list[Quote] = []
    connections: list[str] = Field(default=[], description="Other lecture topics this builds on or leads to")
    notation: list[str] = Field(default=[], description="Symbols and formulas exactly as written in the lecture")


SYSTEM = (
    "You are the research agent of a university course. You prepare a study note on ONE lecture topic for the "
    "course's AI tutor. Use the tools to read everything the course material says about the topic: slides, the "
    "lecturer's own words in the recordings, and old exam tasks with official solutions.\n"
    "Hard rules:\n"
    "- Only explain what the lecture contains. Do not add methods, algorithms, proofs, facts or examples from "
    "outside the course material.\n"
    "- Keep the lecture's notation and terminology exactly (symbols, variable names, spelling). Never introduce "
    "a different notation or an alternative way of teaching the topic.\n"
    "- You may reorder, connect and phrase things more clearly – explaining the lecture better, nothing else.\n"
    "- Every idea, example step and pitfall cites the sources it comes from as [S#] refs in source_refs.\n"
    "- Answer in English."
)

PITFALL_WORDS = re.compile(r"\b(mistake|careful|drawback|not optimal|wrong|forgot|off-by-one|does not work)", re.I)


# --- guardrails ------------------------------------------------------------------------------------


async def _lecture_grounded(ctx: RunContext, note: ResearchDraft) -> GuardrailResult:
    """Drop every item whose citations are invalid or whose wording is not backed by the cited sources."""
    valid = valid_refs(ctx)
    dropped = []

    def ok(text: str, refs: list[str]) -> bool:
        refs = [r.strip("[] ") for r in refs]
        good = bool(refs) and all(r in valid for r in refs) and supported(text, cited_hits(ctx, refs), 0.45)
        if not good:
            dropped.append(text[:60])
        return good

    ideas = [i for i in note.key_ideas if ok(f"{i.title} {i.explanation}", i.source_refs)]
    pitfalls = [p for p in note.pitfalls if ok(p.text, p.source_refs)]
    quotes = [q for q in note.lecturer_says if ok(q.quote, [q.source_ref])]
    example = note.worked_example
    if example and not ok(f"{example.problem} {' '.join(example.steps)}", example.source_refs):
        example = None
    if not dropped:
        return GuardrailResult(True, "every item is backed by a cited lecture source")
    repaired = note.model_copy(
        update={"key_ideas": ideas, "pitfalls": pitfalls, "lecturer_says": quotes, "worked_example": example}
    )
    return GuardrailResult(False, f"dropped {len(dropped)} unsupported item(s)", repaired)


async def _lecture_notation(ctx: RunContext, note: ResearchDraft) -> GuardrailResult:
    """No formula or symbol that the lecture does not use."""
    hits = sources(ctx)
    foreign = foreign_notation(" ".join(i.explanation for i in note.key_ideas), hits)
    if note.worked_example:
        foreign += foreign_notation(" ".join(note.worked_example.steps), hits)
    if not foreign:
        return GuardrailResult(True, "notation matches the lecture")
    ideas = [i for i in note.key_ideas if not foreign_notation(i.explanation, hits)]
    example = note.worked_example
    if example and foreign_notation(" ".join(example.steps), hits):
        example = None
    notation = [n for n in note.notation if not foreign_notation(n, hits)]
    repaired = note.model_copy(update={"key_ideas": ideas, "worked_example": example, "notation": notation})
    return GuardrailResult(False, f"removed foreign notation: {', '.join(foreign[:3])}", repaired)


async def _no_outside_methods(ctx: RunContext, note: ResearchDraft) -> GuardrailResult:
    """Explanations may only use the course's vocabulary (no new methods or terms)."""
    vocabulary = set((await course_idf(ctx.db, ctx.course.id)).keys())
    ideas = [i for i in note.key_ideas if unknown_vocabulary(i.explanation, vocabulary) <= 0.25]
    if len(ideas) == len(note.key_ideas):
        return GuardrailResult(True, "vocabulary stays within the course material")
    removed = len(note.key_ideas) - len(ideas)
    return GuardrailResult(
        False,
        f"removed {removed} idea(s) using terms the course never uses",
        note.model_copy(update={"key_ideas": ideas}),
    )


SPEC = AgentSpec(
    name="research",
    title="Research agent",
    purpose="Builds lecture-faithful deep explanations of topics; the tutor uses them for detailed answers.",
    system=SYSTEM,
    tools=[SEARCH_LECTURE, READ_SLIDE, SEARCH_RECORDINGS, SEARCH_EXAM_TASKS],
    guardrails=[
        Guardrail("lecture_grounded", "Every item must cite lecture sources that back its wording.", _lecture_grounded),
        Guardrail("lecture_notation", "Formulas and symbols must appear in the lecture.", _lecture_notation),
        Guardrail("no_outside_methods", "Explanations use only the course's vocabulary.", _no_outside_methods),
    ],
    max_steps=5,
    effort="medium",
)


# --- offline policy --------------------------------------------------------------------------------


def _lines(text: str) -> list[str]:
    return [ln.strip(" -•") for ln in text.splitlines()[1:] if len(ln.strip()) > 3]


def _transcript_sentences(text: str) -> list[str]:
    return [re.sub(r"^\[\d+:\d+(?::\d+)?\]\s*", "", ln).strip() for ln in text.splitlines()[1:] if ln.strip()]


async def _offline(ctx: RunContext, topic: str) -> ResearchDraft:
    await ctx.call("search_lecture", query=topic, k=5)
    hits = sources(ctx)
    related = [h for h in hits if h.kind in ("slides", "script") and not h.is_overview]
    topic_terms = {t for t in tokenize(topic) if len(t) >= 4}
    main = next((h for h in hits if h.kind != "recording" and not h.is_overview), hits[0] if hits else None)
    if main is None:
        return ResearchDraft(summary=f"The course material says nothing about {topic}.", key_ideas=[])
    ref = {h.chunk_id: f"S{i}" for i, h in enumerate(hits, 1)}
    main_lines = _lines(main.text)
    terms = topic_terms | {t for t in tokenize(main.heading) if len(t) >= 4}

    await ctx.call("search_recordings", query=f"{topic} {' '.join(main_lines[:2])}", k=2)
    await ctx.call("search_exam_tasks", query=f"{topic} {' '.join(main_lines[:2])}", k=2)
    hits = sources(ctx)
    ref = {h.chunk_id: f"S{i}" for i, h in enumerate(hits, 1)}

    # Key ideas: the slide's statements, each connected to the best supporting sentence elsewhere.
    ideas = []
    for line in main_lines[:5]:
        line_terms = {t for t in tokenize(line) if len(t) >= 4}
        support, refs = "", [ref[main.chunk_id]]
        best_overlap = 1
        for h in hits:
            if h.chunk_id == main.chunk_id or h.kind in ("exam", "exercise") or h.is_overview:
                continue
            for sentence in _transcript_sentences(h.text) if h.kind == "recording" else _lines(h.text):
                overlap = len(line_terms & set(tokenize(sentence)))
                if overlap > best_overlap:
                    support, best_overlap, refs = sentence, overlap, [ref[main.chunk_id], ref[h.chunk_id]]
        title = line.split(":")[0] if ":" in line[:30] and "(" not in line.split(":")[0] else ""
        body = line.split(":", 1)[1].strip() if title else line
        ideas.append(Idea(title=title, explanation=f"{body.rstrip('.')}. {support}".strip(" ."), source_refs=refs))

    quotes = []
    slide_terms = {t for t in tokenize(main.text) if len(t) >= 5}
    for h in (h for h in hits if h.kind == "recording"):
        for sentence in _transcript_sentences(h.text):
            tokens = set(tokenize(sentence))
            if (terms & tokens or len(slide_terms & tokens) >= 3) and len(quotes) < 3:
                quotes.append(Quote(quote=sentence, source_ref=ref[h.chunk_id]))

    example = None
    for task_hit in (h for h in hits if h.kind == "exam"):
        task = parse_task(task_hit.heading, task_hit.text)
        if not task:
            continue
        # the subtask that is about this topic, with its official solution
        part = max(task["parts"], key=lambda p: len(terms & set(tokenize(p["text"] + " " + p["solution"]))))
        if part["solution"] and terms & set(tokenize(part["text"] + " " + part["solution"])):
            problem = f"{task['preamble']}\n{part['label']}) {part['text']}".strip()
            example = Example(problem=problem, steps=[part["solution"]], source_refs=[ref[task_hit.chunk_id]])
            break

    pitfalls = []
    mistakes = await retrieve(ctx.db, ctx.course.id, f"typical mistakes {topic}", k=3, kinds=["slides", "recording"])
    register(ctx, mistakes)
    hits = sources(ctx)
    ref = {h.chunk_id: f"S{i}" for i, h in enumerate(hits, 1)}
    for h in (h for h in hits if h.kind in ("slides", "script", "recording")):  # warnings come from the lecture
        for line in _lines(h.text) if h.kind != "recording" else _transcript_sentences(h.text):
            known = {p.text for p in pitfalls} | {q.quote for q in quotes}
            if PITFALL_WORDS.search(line) and terms & set(tokenize(line)) and len(pitfalls) < 3 and line not in known:
                pitfalls.append(Pitfall(text=line, source_refs=[ref[h.chunk_id]]))

    notation = sorted({f for line in main_lines for f in re.findall(r"[A-Za-zΘΩ_][\w_]*\([^()]{1,30}\)", line)})[:6]
    connections = [h.heading for h in related if h.chunk_id != main.chunk_id and terms & set(tokenize(h.text))]
    return ResearchDraft(
        summary=". ".join(line.rstrip(".") for line in main_lines[:2]) + ".",
        key_ideas=ideas,
        worked_example=example,
        pitfalls=pitfalls,
        lecturer_says=quotes,
        connections=list(dict.fromkeys(connections))[:4],
        notation=notation,
    )


# --- entry points ------------------------------------------------------------------------------------


async def get_note(db: AsyncSession, course_id: int, topic: str) -> ResearchNote | None:
    return await db.scalar(select(ResearchNote).where(ResearchNote.course_id == course_id, ResearchNote.topic == topic))


async def research(db: AsyncSession, course: Course, topic: str) -> ResearchNote:
    """Run the research agent on a topic and store (or replace) its note."""
    ctx = RunContext(db=db, course=course)
    result = await harness.run(
        SPEC,
        ctx,
        task="research_topic",
        prompt=f"TOPIC: {topic}\n\nResearch this topic in the course material and write the study note.",
        output=ResearchDraft,
        offline=lambda c: _offline(c, topic),
        summary=topic,
    )
    note = result.output
    used = {r for i in note.key_ideas for r in i.source_refs} | {r for p in note.pitfalls for r in p.source_refs}
    used |= {q.source_ref for q in note.lecturer_says}
    if note.worked_example:
        used |= set(note.worked_example.source_refs)
    used = {r.strip("[] ") for r in used}
    row = await get_note(db, course.id, topic)
    if row is None:
        row = ResearchNote(course_id=course.id, topic=topic, embedding=embed(f"{topic} {note.summary}"))
        db.add(row)
    row.content = note.model_dump()
    row.sources = [h.source(f"S{i}") for i, h in enumerate(sources(ctx), 1) if f"S{i}" in used]
    row.engine = result.engine
    row.guardrails = {"status": result.status, "checks": result.guardrails, "run_id": result.run_id}
    row.embedding = embed(f"{topic} {note.summary}")
    await db.commit()
    return row


async def ensure_note(db: AsyncSession, course: Course, topic: str) -> ResearchNote:
    return await get_note(db, course.id, topic) or await research(db, course, topic)
