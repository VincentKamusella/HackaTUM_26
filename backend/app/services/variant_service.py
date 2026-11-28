"""Task variants: many versions of one old-exam task, each with solution and grading scheme."""

import random
import re

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Course, Document, Material
from app.services import llm
from app.services.agent_service import GENERAL_RULES, MINUTES_SAVED, split_task, style_brief
from app.services.rag_service import Hit

_SUBTASK = re.compile(r"^([a-z])\)", re.M)


class Variant(BaseModel):
    statement: str
    solution: str
    grading: str = Field(description="Grading scheme: points per step/sub-task")


class VariantSet(BaseModel):
    variants: list[Variant]


async def exam_tasks(db: AsyncSession, course_id: int) -> list[Hit]:
    rows = (
        await db.execute(
            select(Chunk, Document)
            .join(Document, Document.id == Chunk.document_id)
            .where(Chunk.course_id == course_id, Document.kind.in_(["exam", "exercise"]), Document.status == "ready")
            .order_by(Document.id, Chunk.page, Chunk.chunk_index)
        )
    ).all()
    hits = [
        Hit(c.id, d.id, d.title, d.kind, d.lecture_number, c.page, c.heading, c.text, 1.0, d.is_homework)
        for c, d in rows
    ]
    return [h for h in hits if _is_task(h)]


_COVER_LINE = re.compile(r"^(Aufgabe|Task)\s*\d+:.*\(\d+\s*Punkte?\)$")


def _is_task(hit: Hit) -> bool:
    """A real task with a statement – not a cover-page line like 'Aufgabe 1: Sortieren (15 Punkte)'."""
    lines = split_task(hit)[0]
    if not lines or not re.search(r"(Aufgabe|Task)\s*\d", hit.heading + hit.text[:80]):
        return False
    return not (len(lines) == 1 and _COVER_LINE.match(lines[0]))


def perturb_numbers(text: str, rng: random.Random) -> str:
    """Change the data of a task (not task numbers, sub-task labels or exponents)."""

    protected = r"(?<![A-Za-zÄÖÜäöü\^_.])"  # skip 'Aufgabe 3', 'n^2', 'v_1', '6.2'
    lines = []
    for line in text.splitlines():
        if re.match(r"^(Aufgabe|Exercise|Task)\s*\d", line):
            lines.append(line)
            continue
        used: set[int] = set()

        def repl(match: re.Match, used: set[int] = used) -> str:
            value = int(match.group())
            if value <= 1:
                return match.group()
            # keep values distinct within a line (e.g. an array to sort)
            for delta in rng.sample([-2, -1, 1, 2, 3, 4], 6):
                candidate = max(2, value + delta)
                if candidate not in used:
                    used.add(candidate)
                    return str(candidate)
            return match.group()

        lines.append(re.sub(protected + r"\b\d+\b(?![.\d]*\))", repl, line))
    return "\n".join(lines)


def grading_scheme(statement: str, points: int) -> str:
    parts = _SUBTASK.findall(statement) or ["gesamt"]
    each = points / len(parts)
    return "\n".join(f"{p}) {each:g} Punkte" if p != "gesamt" else f"{points} Punkte" for p in parts)


def offline_variants(task: Hit, count: int, points: int) -> list[dict]:
    lines, solution = split_task(task)
    original = "\n".join(lines)
    rng = random.Random(task.chunk_id)
    variants = []
    for i in range(count):
        statement = perturb_numbers(original, rng)
        changed = statement != original
        variants.append(
            {
                "statement": statement,
                "solution": (
                    "Lösungsweg wie in der Originalaufgabe; Ergebnisse mit den neuen Zahlen neu berechnen.\n"
                    if changed
                    else "Gleiche Aufgabe, als Wiederholungsvariante.\n"
                )
                + "\n".join(solution),
                "grading": grading_scheme(statement, points),
                "variant": i + 1,
            }
        )
    return variants


async def generate_variants(
    db: AsyncSession, course: Course, chunk_id: int, count: int = 3, created_by: int | None = None
) -> Material:
    task = next((t for t in await exam_tasks(db, course.id) if t.chunk_id == chunk_id), None)
    if task is None:
        raise LookupError("task not found")
    match = re.search(r"\((\d+)\s*Punkte?\)", task.heading + task.text)
    points = int(match.group(1)) if match else 10
    result = await llm.structured(
        f"{GENERAL_RULES}\n\nSTIL DER LEHRPERSON:\n{style_brief(course)}",
        f"Erzeuge {count} Varianten dieser Aufgabe: gleiche Lernziele, gleicher Schwierigkeitsgrad und Aufbau, "
        f"aber andere Zahlen/Beispiele. Jede Variante mit vollständiger Lösung und Bewertungsschema für "
        f"{points} Punkte.\n\nORIGINAL ({task.label}):\n{task.text}",
        VariantSet,
        effort="high",
    )
    if result is not None:
        variants = [{**v.model_dump(), "variant": i + 1} for i, v in enumerate(result.variants[:count])]
        engine = "claude"
    else:
        variants = offline_variants(task, count, points)
        engine = "offline"
    title = re.sub(r"\s*\(\d+\s*Punkte?\)", "", task.heading)
    material = Material(
        course_id=course.id,
        kind="exam",
        title=f"Varianten: {title}",
        content={
            "intro": f"{len(variants)} Varianten zu {task.label} ({points} Punkte).",
            "tasks": [
                {
                    "title": f"Variante {v['variant']}",
                    "points": points,
                    "statement": v["statement"],
                    "solution": f"{v['solution']}\n\n**Bewertung:**\n{v['grading']}",
                }
                for v in variants
            ],
            "engine": engine,
        },
        sources=[task.source("S1")],
        minutes_saved=MINUTES_SAVED["exercise"] * len(variants) // 2,
        created_by=created_by,
    )
    db.add(material)
    await db.commit()
    return material
