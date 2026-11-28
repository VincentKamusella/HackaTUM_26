"""Material generation agent: turns a question cluster into lecturer-reviewable material.

Steps (README §9.6): take the cluster -> retrieve lecture material and old exam tasks ->
generate in the lecturer's style -> store as a draft for human review.
"""

import re
from dataclasses import dataclass

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Cluster, Course, Document, Material, Question
from app.services import llm
from app.services.embedding_service import tokenize
from app.services.rag_service import Hit, retrieve

# Rough manual effort a lecturer would spend, for the "Zeitersparnis" display.
MINUTES_SAVED = {"slide": 30, "exercise": 40, "faq": 10, "exam": 240, "tutorial": 60}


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
        return "Kein Stilprofil vorhanden: schreibe sachlich und knapp."
    return "\n".join(
        [
            f"- Sprache: {'Deutsch' if p.get('language') == 'de' else 'Englisch'}",
            f"- Ansprache: {'„wir“ (Wir-Form)' if p.get('addresses_students_as') == 'wir' else 'neutral'}",
            f"- Dichte: ca. {p.get('avg_points_per_slide', 4)} Punkte und "
            f"{p.get('avg_words_per_slide', 40)} Wörter pro Folie",
            f"- Notation: {', '.join(p.get('notation', [])) or 'wie in den Quellen'}",
            f"- Typische Folientitel: {'; '.join(p.get('example_headings', [])[:8])}",
            f"- Schlüsselbegriffe: {', '.join(p.get('key_terms', [])[:10])}",
            f"- Beispiele üblich: {'ja' if p.get('uses_examples') else 'nein'}",
            *([f"- Beschreibung: {p['description']}"] if p.get("description") else []),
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
                    .where(Question.cluster_id == cluster.id, Question.is_marker.is_(False))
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
                    .where(Chunk.document_id == cluster.document_id, Chunk.page == cluster.page)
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
    return Context(course, cluster, topic, questions, slides, tasks)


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
        return f"Beginne mit „{first.split('=')[0].strip()} = …“ und überlege, welche Fälle es gibt."
    words = first.split()
    return f"Beginne so: „{' '.join(words[: max(3, len(words) // 3)])} …“"


def split_task(hit: Hit) -> tuple[list[str], list[str]]:
    """Split an exam page into task lines and solution lines ("Lösung …")."""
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
        bullets.append(f"Häufige Frage: „{ctx.questions[0]}“")
    bullets += [line for line, _ in _relevant_lines(ctx, 5 - len(bullets))]
    example = ""
    for hit in ctx.slides:
        example = next((ln for ln in _lines(hit) if re.search(r"Beispiel|z\. ?B\.", ln)), "")
        if example:
            break
    if not example and ctx.tasks:
        task, _ = split_task(ctx.tasks[0])
        example = f"Klausurbezug ({ctx.tasks[0].label}): {task[0]}" if task else ""
    notes = "Ergänzungsfolie zu den Fragen der Studierenden:\n" + "\n".join(f"- {q}" for q in ctx.questions[:6])
    content = {"title": f"Nochmal erklärt: {heading}", "bullets": bullets, "example": example, "speaker_notes": notes}
    return content, [h.source(f"S{i}") for i, h in enumerate(ctx.sources, 1)][:4]


def offline_exercise(ctx: Context, difficulty: int = 2) -> tuple[dict, list[dict]]:
    slide = ctx.slides[0] if ctx.slides else None
    if ctx.tasks:
        task_hit = ctx.tasks[0]
        task, solution = split_task(task_hit)
        statement = (f"Übung zu „{ctx.topic}“ (angelehnt an {task_hit.label}):\n" + "\n".join(task)).strip()
        solution_text = (
            "\n".join(s.split(":", 1)[-1].strip() if s.lower().startswith("lösung") else s for s in solution)
            or f"Siehe {task_hit.label}."
        )
        sources = [task_hit.source("S1")] + ([slide.source("S2")] if slide else [])
    else:
        lines = _lines(slide) if slide else []
        statement = f"Erkläre in eigenen Worten: {ctx.topic}. Gehe dabei auf folgende Aussage ein:\n" + (
            lines[0] if lines else ctx.topic
        )
        solution_text = "\n".join(lines) or "Siehe Vorlesungsfolien."
        sources = [slide.source("S1")] if slide else []
    method = next(
        (
            ln
            for ln in (_lines(slide) if slide else [])
            if re.search(r"Rekurrenz|Teilproblem|Laufzeit|Fall|Relax|Pivot|Tabelle", ln)
        ),
        "",
    )
    hints = [
        f"Richtung: Welche Idee aus {slide.label} („{slide.heading}“) steckt hinter der Aufgabe?"
        if slide
        else "Richtung: Welches Thema der Vorlesung passt zur Aufgabe?",
        f"Methode: {method}" if method else "Methode: Schreibe zuerst auf, was gegeben und was gesucht ist.",
        f"Erster Schritt: {first_step_hint(solution_text)}",
    ]
    content = {
        "title": f"Übung: {ctx.topic}",
        "statement": statement,
        "hints": hints,
        "solution": solution_text,
        "difficulty": difficulty,
        "bloom_level": "apply",
    }
    return content, sources


def offline_faq(ctx: Context) -> tuple[dict, list[dict]]:
    lines = _relevant_lines(ctx, 3)
    question = ctx.questions[0] if ctx.questions else f"Was ist {ctx.topic}?"
    answer = "\n".join(f"- {ln} [S{ref}]" for ln, ref in lines)
    if not answer and ctx.slides:
        answer = f"Siehe {ctx.slides[0].label}."
    used = {ref for _, ref in lines} or {1}
    return {"question": question, "answer": answer}, [
        h.source(f"S{i}") for i, h in enumerate(ctx.slides, 1) if i in used
    ]


# --- generation -------------------------------------------------------------------
GENERAL_RULES = (
    "Du bist der Lehrassistenz-Agent der Lehrperson. Du erstellst Material, das die Lehrperson prüft und "
    "freigibt. Nutze nur Inhalte aus den nummerierten Quellen, übernimm Notation und Begriffe der Vorlesung "
    "und imitiere den Stil der Folien. Gib die verwendeten Quellen als source_refs an."
)


async def generate_slide(ctx: Context) -> tuple[dict, list[dict], str]:
    result = await llm.structured(
        f"{GENERAL_RULES}\n\nSTIL DER LEHRPERSON:\n{style_brief(ctx.course)}",
        f"Erstelle EINE ergänzende Erklär-Folie, die genau dieses Verständnisproblem auflöst.\n"
        f"Thema: {ctx.topic}\n"
        + (f"Typischer Denkfehler: {ctx.cluster.misconception}\n" if ctx.cluster and ctx.cluster.misconception else "")
        + "Fragen der Studierenden:\n"
        + "\n".join(f"- {q}" for q in ctx.questions)
        + f"\n\nQUELLEN:\n{ctx.source_block()}",
        SlideDraft,
        effort="high",
    )
    if result is None:
        return *offline_slide(ctx), "offline"
    content = result.model_dump(exclude={"source_refs"})
    return content, ctx.used(result.source_refs), "claude"


async def generate_exercise(ctx: Context, difficulty: int = 2) -> tuple[dict, list[dict], str]:
    result = await llm.structured(
        f"{GENERAL_RULES}\n\nSTIL DER LEHRPERSON:\n{style_brief(ctx.course)}",
        f"Erstelle EINE neue, klausurrelevante Übungsaufgabe zum Thema „{ctx.topic}“ mit Schwierigkeit "
        f"{difficulty}/5. Orientiere dich an Aufbau, Formulierung und Punktelogik der Altklausur-Aufgaben in den "
        "Quellen, aber verwende neue Zahlen/Beispiele. Gib genau drei gestufte Tipps: (1) Richtung, (2) Methode, "
        "(3) erster Schritt – keiner verrät die Lösung. Kalibriere: Tipp 1 allein soll noch Denkarbeit lassen.\n"
        + ("Fragen der Studierenden:\n" + "\n".join(f"- {q}" for q in ctx.questions) if ctx.questions else "")
        + f"\n\nQUELLEN:\n{ctx.source_block()}",
        ExerciseDraft,
        effort="high",
    )
    if result is None:
        return *offline_exercise(ctx, difficulty), "offline"
    content = result.model_dump(exclude={"source_refs"})
    content["hints"] = (content["hints"] + ["", "", ""])[:3]
    content["difficulty"] = max(1, min(5, content["difficulty"]))
    return content, ctx.used(result.source_refs), "claude"


async def generate_faq(ctx: Context) -> tuple[dict, list[dict], str]:
    result = await llm.structured(
        f"{GENERAL_RULES}\n\nSTIL DER LEHRPERSON:\n{style_brief(ctx.course)}",
        "Formuliere einen FAQ-Eintrag: die gemeinsame Frage hinter diesen Studierendenfragen und eine kurze, "
        "quellenbasierte Antwort.\n"
        + "\n".join(f"- {q}" for q in ctx.questions)
        + f"\n\nQUELLEN:\n{ctx.source_block()}",
        FaqDraft,
        effort="medium",
    )
    if result is None:
        return *offline_faq(ctx), "offline"
    return result.model_dump(exclude={"source_refs"}), ctx.used(result.source_refs), "claude"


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
