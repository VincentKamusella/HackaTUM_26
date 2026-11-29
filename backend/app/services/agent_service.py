"""Material generation agent: turns a question cluster into lecturer-reviewable material.

Steps (README §9.6): take the cluster -> retrieve lecture material and old exam tasks ->
generate in the lecturer's style -> store as a draft for human review.
"""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import assistant
from app.models import Chunk, Cluster, Course, Document, Material, Question
from app.services.embedding_service import tokenize
from app.services.rag_service import Hit, retrieve

# Rough manual effort a lecturer would spend, for the "time saved" display.
MINUTES_SAVED = {"slide": 30, "slides": 60, "exercise": 40, "faq": 10, "exam": 240, "tutorial": 60}


# --- structured outputs -------------------------------------------------------
class SlideDraft(BaseModel):
    title: str = Field(description="Slide title in the lecturer's style")
    bullets: list[str] = Field(description="3-6 concise bullet points, lecture notation")
    example: str = Field(description="A short worked example, or empty string")
    speaker_notes: str = Field(description="Notes for the lecturer: which confusion this slide addresses")
    source_refs: list[str] = Field(description="Refs of sources used, e.g. ['S1', 'S2']")


class ExerciseDraft(BaseModel):
    title: str
    statement: str = Field(description="Exercise statement, self-contained, exam style")
    hints: list[str] = Field(description="Exactly 3 graduated hints: 1 direction, 2 method, 3 first step")
    solution: str = Field(description="Full model solution with grading notes")
    difficulty: int = Field(description="1 (easy) to 5 (hard)")
    bloom_level: str = Field(description="remember|understand|apply|analyze|evaluate|create")
    source_refs: list[str]


class FaqDraft(BaseModel):
    question: str
    answer: str = Field(description="Answer citing sources like [S1]")
    source_refs: list[str]


@dataclass
class Context:
    course: Course
    cluster: Cluster | None
    topic: str
    questions: list[str]
    slides: list[Hit]
    tasks: list[Hit]
    db: AsyncSession | None = None

    @property
    def sources(self) -> list[Hit]:
        return self.slides + self.tasks

    def source_block(self) -> str:
        return "\n\n".join(f"[S{i}] ({h.label} – {h.heading})\n{h.text}" for i, h in enumerate(self.sources, 1))

    def used(self, refs: list[str]) -> list[dict]:
        wanted = {r.strip("[] ") for r in refs}
        return [h.source(f"S{i}") for i, h in enumerate(self.sources, 1) if f"S{i}" in wanted] or [
            h.source(f"S{i}") for i, h in enumerate(self.sources[:2], 1)
        ]


def style_brief(course: Course) -> str:
    p = course.style_profile or {}
    if not p:
        return "No style profile available: write factually and concisely."
    return "\n".join(
        [
            f"- Language: {'German' if p.get('language') == 'de' else 'English'}",
            f"- Addresses students as: {'"we"' if p.get('addresses_students_as') in ('we', 'wir') else 'neutral'}",
            f"- Density: about {p.get('avg_points_per_slide', 4)} points and "
            f"{p.get('avg_words_per_slide', 40)} words per slide",
            f"- Notation: {', '.join(p.get('notation', [])) or 'as in the sources'}",
            f"- Typical slide titles: {'; '.join(p.get('example_headings', [])[:8])}",
            f"- Key terms: {', '.join(p.get('key_terms', [])[:10])}",
            f"- Examples common: {'yes' if p.get('uses_examples') else 'no'}",
            *([f"- Description: {p['description']}"] if p.get("description") else []),
        ]
    )


async def build_context(db: AsyncSession, course: Course, cluster: Cluster | None, topic: str = "") -> Context:
    questions: list[str] = []
    slides: list[Hit] = []
    if cluster:
        questions = list(
            (
                await db.scalars(
                    select(Question.text)
                    .where(Question.cluster_id == cluster.id)
                    .order_by(Question.id.desc())
                    .limit(15)
                )
            ).all()
        )
        topic = topic or cluster.title
        if cluster.document_id and cluster.page:
            # the mapped slide first, so drafts build on what students actually looked at
            row = (
                await db.execute(
                    select(Chunk, Document)
                    .join(Document, Document.id == Chunk.document_id)
                    .where(
                        Chunk.document_id == cluster.document_id,
                        Chunk.page == cluster.page,
                        Document.in_knowledge_base.is_(True),
                    )
                    .limit(1)
                )
            ).first()
            if row:
                chunk, doc = row
                slides.append(
                    Hit(
                        chunk.id,
                        doc.id,
                        doc.title,
                        doc.kind,
                        doc.lecture_number,
                        chunk.page,
                        chunk.heading,
                        chunk.text,
                        1.0,
                        doc.is_homework,
                    )
                )
    query = " ".join([topic, *questions[:8]])
    for hit in await retrieve(db, course.id, query, k=5, kinds=["slides", "script"]):
        if not hit.is_overview and all(h.chunk_id != hit.chunk_id for h in slides) and len(slides) < 4:
            slides.append(hit)
    tasks = await retrieve(db, course.id, query, k=2, kinds=["exam", "exercise"], exclude_homework=True)
    return Context(course, cluster, topic, questions, slides, tasks, db=db)


# --- offline helpers ------------------------------------------------------------
def _lines(hit: Hit) -> list[str]:
    return [ln.strip(" -•") for ln in hit.text.splitlines()[1:] if len(ln.strip()) > 3]


def _relevant_lines(ctx: Context, limit: int) -> list[tuple[str, int]]:
    """Best (line, source number) pairs. Only the mapped slide may contribute lines without term overlap."""
    q_tokens = set(tokenize(" ".join([*ctx.questions, ctx.topic])))
    seen, ranked = set(), []
    for rank, hit in enumerate(ctx.slides):
        for line in _lines(hit):
            if line in seen:
                continue
            seen.add(line)
            overlap = len(q_tokens & set(tokenize(line)))
            if overlap or rank == 0:
                ranked.append((overlap * 2 - rank * 0.5, line, rank + 1))
    ranked.sort(key=lambda x: -x[0])
    return [(line, ref) for _, line, ref in ranked[:limit]]


def first_step_hint(solution: str) -> str:
    """Reveal only how the solution starts: the left side of the first equation, or its first few words."""
    first = solution.strip().split("\n")[0].split(". ")[0]
    if "=" in first:
        return f'Start with "{first.split("=")[0].strip()} = …" and think about which cases there are.'
    words = first.split()
    return f'Start like this: "{" ".join(words[: max(3, len(words) // 3)])} …"'


def split_task(hit: Hit) -> tuple[list[str], list[str]]:
    """Split an exam page into task lines and solution lines ("Solution …")."""
    task, solution = [], []
    for line in hit.text.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        (solution if re.match(r"^(Lösung|Solution)", line, re.I) else task).append(line)
    return task, solution


def offline_slide(ctx: Context) -> tuple[dict, list[dict]]:
    heading = ctx.slides[0].heading if ctx.slides else ctx.topic
    bullets = []
    if ctx.questions:
        bullets.append(f'Frequent question: "{ctx.questions[0]}"')
    bullets += [line for line, _ in _relevant_lines(ctx, 5 - len(bullets))]
    example = ""
    for hit in ctx.slides:
        example = next((ln for ln in _lines(hit) if re.search(r"Beispiel|z\. ?B\.|[Ee]xample|e\.g\.", ln)), "")
        if example:
            break
    if not example and ctx.tasks:
        task, _ = split_task(ctx.tasks[0])
        example = f"Exam link ({ctx.tasks[0].label}): {task[0]}" if task else ""
    notes = "Additional slide for the students' questions:\n" + "\n".join(f"- {q}" for q in ctx.questions[:6])
    content = {"title": f"Explained again: {heading}", "bullets": bullets, "example": example, "speaker_notes": notes}
    return content, [h.source(f"S{i}") for i, h in enumerate(ctx.sources, 1)][:4]


def offline_exercise(ctx: Context, difficulty: int = 2) -> tuple[dict, list[dict]]:
    slide = ctx.slides[0] if ctx.slides else None
    if ctx.tasks:
        task_hit = ctx.tasks[0]
        task, solution = split_task(task_hit)
        statement = (f'Exercise on "{ctx.topic}" (based on {task_hit.label}):\n' + "\n".join(task)).strip()
        solution_text = (
            "\n".join(
                s.split(":", 1)[-1].strip() if s.lower().startswith(("lösung", "solution")) else s for s in solution
            )
            or f"See {task_hit.label}."
        )
        sources = [task_hit.source("S1")] + ([slide.source("S2")] if slide else [])
    else:
        lines = _lines(slide) if slide else []
        statement = f"Explain in your own words: {ctx.topic}. Address the following statement:\n" + (
            lines[0] if lines else ctx.topic
        )
        solution_text = "\n".join(lines) or "See the lecture slides."
        sources = [slide.source("S1")] if slide else []
    method = next(
        (
            ln
            for ln in (_lines(slide) if slide else [])
            if re.search(r"[Rr]ecurrence|[Ss]ubproblem|running time|[Cc]ase|[Rr]elax|[Pp]ivot|[Tt]able", ln)
        ),
        "",
    )
    hints = [
        f'Direction: which idea from {slide.label} ("{slide.heading}") is behind the task?'
        if slide
        else "Direction: which topic of the lecture fits the task?",
        f"Method: {method}" if method else "Method: first write down what is given and what is wanted.",
        f"First step: {first_step_hint(solution_text)}",
    ]
    content = {
        "title": f"Exercise: {ctx.topic}",
        "statement": statement,
        "hints": hints,
        "solution": solution_text,
        "difficulty": difficulty,
        "bloom_level": "apply",
    }
    return content, sources


def offline_faq(ctx: Context) -> tuple[dict, list[dict]]:
    lines = _relevant_lines(ctx, 3)
    question = ctx.questions[0] if ctx.questions else f"What is {ctx.topic}?"
    answer = "\n".join(f"- {ln} [S{ref}]" for ln, ref in lines)
    if not answer and ctx.slides:
        answer = f"See {ctx.slides[0].label}."
    used = {ref for _, ref in lines} or {1}
    return {"question": question, "answer": answer}, [
        h.source(f"S{i}") for i, h in enumerate(ctx.slides, 1) if i in used
    ]


# --- generation -------------------------------------------------------------------
# --- generation through the teaching-assistant agent's harness ----------------------------------------


async def _draft(ctx: Context, kind: str, prompt: str, schema: type[BaseModel], offline, effort: str):
    """Run a draft task; returns (content, sources, engine). Offline drafts carry their own source list."""
    offline_sources: list[dict] = []

    async def policy(_):
        content, srcs = offline()
        offline_sources.extend(srcs)
        return content

    result = await assistant.run_task(
        ctx.db,
        ctx.course,
        task=f"draft_{kind}",
        system=f"LECTURER STYLE:\n{style_brief(ctx.course)}",
        prompt=prompt,
        output=schema,
        offline=policy,
        known_sources=ctx.sources,
        effort=effort,
        summary=ctx.topic,
    )
    if result.engine == "offline":
        return result.output, offline_sources, "offline"
    return result.output.model_dump(exclude={"source_refs"}), ctx.used(result.output.source_refs), "llm"


async def generate_slide(ctx: Context) -> tuple[dict, list[dict], str]:
    return await _draft(
        ctx,
        "slide",
        "Create ONE additional explanatory slide that resolves exactly this comprehension problem.\n"
        f"Topic: {ctx.topic}\n"
        + (f"Typical misconception: {ctx.cluster.misconception}\n" if ctx.cluster and ctx.cluster.misconception else "")
        + "Student questions and comments:\n"
        + "\n".join(f"- {q}" for q in ctx.questions)
        + f"\n\nSOURCES:\n{ctx.source_block()}",
        SlideDraft,
        lambda: offline_slide(ctx),
        "high",
    )


async def generate_exercise(ctx: Context, difficulty: int = 2) -> tuple[dict, list[dict], str]:
    content, sources, engine = await _draft(
        ctx,
        "exercise",
        f'Create ONE new, exam-relevant exercise on "{ctx.topic}" with difficulty {difficulty}/5. '
        "Follow the structure, wording and point logic of the old exam tasks in the sources, but use new "
        "numbers/examples. Give exactly three graduated hints: (1) direction, (2) method, (3) first step – none of "
        "them reveals the solution. Calibrate: hint 1 alone should still leave thinking work.\n"
        + ("Student questions:\n" + "\n".join(f"- {q}" for q in ctx.questions) if ctx.questions else "")
        + f"\n\nSOURCES:\n{ctx.source_block()}",
        ExerciseDraft,
        lambda: offline_exercise(ctx, difficulty),
        "high",
    )
    content["hints"] = [*content["hints"], "", "", ""][:3]
    content["difficulty"] = max(1, min(5, int(content.get("difficulty", difficulty))))
    return content, sources, engine


async def generate_faq(ctx: Context) -> tuple[dict, list[dict], str]:
    return await _draft(
        ctx,
        "faq",
        "Write an FAQ entry: the shared question behind these student questions and a short, source-based answer.\n"
        + "\n".join(f"- {q}" for q in ctx.questions)
        + f"\n\nSOURCES:\n{ctx.source_block()}",
        FaqDraft,
        lambda: offline_faq(ctx),
        "medium",
    )


GENERATORS = {"slide": generate_slide, "exercise": generate_exercise, "faq": generate_faq}


async def generate_material(
    db: AsyncSession,
    course: Course,
    kind: str,
    *,
    cluster: Cluster | None = None,
    topic: str = "",
    created_by: int | None = None,
) -> Material:
    ctx = await build_context(db, course, cluster, topic)
    content, sources, engine = await GENERATORS[kind](ctx)
    title = content.get("title") or content.get("question") or ctx.topic
    if kind == "slide":
        from app.services import slide_style

        # Snapshot the selected deck with a draft.  A later course-style change must
        # not silently alter the fidelity this material claims to have.
        content["style"] = await slide_style.current(db, course)
    material = Material(
        course_id=course.id,
        cluster_id=cluster.id if cluster else None,
        kind=kind,
        title=title[:250],
        content={**content, "engine": engine, "questions": ctx.questions[:10]},
        sources=sources,
        minutes_saved=MINUTES_SAVED.get(kind, 15),
        created_by=created_by,
    )
    db.add(material)
    await db.commit()
    return material


# --- clarification slides for a knowledge-map node (staff side panel of the map) ---------------------------


class SequenceSlide(BaseModel):
    purpose: Literal["misconception", "explanation", "example"] = Field(
        description="misconception: what students get wrong and why it is tempting; explanation: the missing step; "
        "example: a worked case in the lecture's notation"
    )
    title: str = Field(description="Slide title in the lecturer's style")
    bullets: list[str] = Field(description="2-5 concise bullet points, lecture notation")
    example: str = Field(description="A short worked example on this slide, or empty")
    speaker_notes: str = Field(description="Notes for the lecturer for this slide")


class SlidesDraft(BaseModel):
    title: str = Field(description="A short title for the whole sequence")
    builds_on: str = Field(description="The existing slide this sequence follows, e.g. 'Lecture 5, slide 9', or empty")
    slides: list[SequenceSlide] = Field(
        description="2 or 3 slides: misconception, explanation, then (optional) example"
    )
    source_refs: list[str] = Field(description="Refs of sources used, e.g. ['S1', 'S2']")


def offline_slides(ctx: Context, node, coverage: dict | None) -> tuple[dict, list[dict]]:
    """Three slides assembled from the node and the closest course lines."""
    mistake = next((m.get("label", "") for m in node.misconceptions or [] if m.get("label")), "")
    lines = [line for line, _ in _relevant_lines(ctx, 4)]
    slides = [
        {
            "purpose": "misconception",
            "title": f"A common mistake: {node.title}",
            "bullets": [
                b
                for b in (
                    mistake or f"Students get stuck on {node.title}.",
                    "Why it seems plausible, and where it breaks",
                )
                if b
            ],
            "example": "",
            "speaker_notes": "Name the mistake before explaining it.",
        },
        {
            "purpose": "explanation",
            "title": f"{node.title}: step by step",
            "bullets": [node.description, *lines[:3]] if node.description else lines[:4] or [node.title],
            "example": "",
            "speaker_notes": (coverage or {}).get("missing", ""),
        },
    ]
    content, _ = offline_slide(ctx)
    if content.get("example"):
        slides.append(
            {
                "purpose": "example",
                "title": f"Example: {node.title}",
                "bullets": [],
                "example": content["example"],
                "speaker_notes": "",
            }
        )
    builds_on = next(
        (p["label"] for p in (coverage or {}).get("passages", []) if p["level"] in ("direct", "brief")), ""
    )
    return {"title": f"Clarification: {node.title}", "builds_on": builds_on, "slides": slides}, [
        h.source(f"S{i}") for i, h in enumerate(ctx.sources, 1)
    ][:4]


async def generate_node_slides(
    db: AsyncSession, course: Course, node, *, coverage: dict | None, examples: list[str], created_by: int | None
) -> Material:
    """2-3 clarification slides for a map node, drafted for the lecturer's approval."""
    mistake = "; ".join(m.get("label", "") for m in node.misconceptions or [] if m.get("label"))
    ctx = await build_context(db, course, None, f"{node.title} {node.description or ''} {mistake}")
    ctx.topic, ctx.questions = node.title, examples
    found = (coverage or {}).get("passages", [])
    existing = "\n".join(f"- [{p['level']}] {p['label']}: {p['excerpt']}" for p in found[:4])
    content, sources, engine = await _draft(
        ctx,
        "slides",
        "Create a short sequence of 2 or 3 slides that resolves exactly where students get stuck on this skill of "
        "the course's knowledge map: slide 1 names the misconception (what students get wrong and why it is "
        "tempting), slide 2 explains the missing step, slide 3 (optional) works one example in the lecture's "
        "notation. Use only the course sources. If the material already covers part of it, build on that slide "
        "(builds_on) instead of repeating it.\n"
        f"SKILL: {node.title}\nDESCRIPTION: {node.description or '-'}\nTYPICAL MISTAKE: {mistake or '-'}\n"
        + (f"WHAT THE MATERIAL ALREADY SAYS ({(coverage or {}).get('overall', '')}):\n{existing}\n" if existing else "")
        + (f"WHAT IS MISSING: {coverage['missing']}\n" if coverage and coverage.get("missing") else "")
        + (
            "WHAT STUDENTS WROTE (anonymous):\n" + "\n".join(f"- {e[:200]}" for e in examples) + "\n"
            if examples
            else ""
        )
        + f"\nSOURCES:\n{ctx.source_block()}",
        SlidesDraft,
        lambda: offline_slides(ctx, node, coverage),
        "high",
    )
    content["slides"] = [s for s in content.get("slides", []) if s.get("title")][:3]
    from app.services import slide_style

    material = Material(
        course_id=course.id,
        kind="slides",
        title=(content.get("title") or f"Clarification: {node.title}")[:250],
        content={
            **content,
            "engine": engine,
            "node_id": node.id,
            "node_title": node.title,
            "misconception": mistake,
            "coverage": (coverage or {}).get("overall"),
            "questions": examples[:10],
            "style": await slide_style.current(db, course),
        },
        sources=sources,
        minutes_saved=MINUTES_SAVED["slides"],
        created_by=created_by,
    )
    db.add(material)
    await db.commit()
    return material
