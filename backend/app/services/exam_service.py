"""Mock exams with a coverage matrix (learning objectives × Bloom levels) and tutorial sheets."""

import re

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import assistant
from app.models import Chunk, Cluster, Course, Document, Material
from app.services.agent_service import (
    MINUTES_SAVED,
    build_context,
    generate_exercise,
    split_task,
    style_brief,
)
from app.services.embedding_service import tokenize
from app.services.rag_service import Hit, retrieve

BLOOM_LEVELS = ["remember", "understand", "apply", "analyze", "evaluate", "create"]
BLOOM_LABELS = {
    "remember": "Remember",
    "understand": "Understand",
    "apply": "Apply",
    "analyze": "Analyse",
    "evaluate": "Evaluate",
    "create": "Create",
}
# English/German operator verbs per Bloom level (checked from the highest level down).
_BLOOM_VERBS = {
    "create": r"\b(design|create|construct|develop)|entwerf|entwickl|konstruier",
    "evaluate": r"\b(evaluate|justify|assess|compare)|bewert|beurteil",
    "analyze": r"\b(show|prove|analy[sz]e|why|examine)|zeig|analysier|begründ|beweis|warum",
    "apply": r"\b(run|execute|compute|calculate|fill|determine|apply|solve|simulate)|berechn|bestimm|lös",
    "understand": r"\b(explain|describe|interpret)|erklär|beschreib|erläuter",
    "remember": r"\b(state|define|name|list|give)|nenn|definier",
}


def classify_bloom(text: str) -> str:
    lowered = text.lower()
    for level in reversed(BLOOM_LEVELS):
        if re.search(_BLOOM_VERBS[level], lowered):
            return level
    return "understand"


async def learning_objectives(db: AsyncSession, course_id: int) -> list[dict]:
    """Goal lines of each lecture's "Learning goals" slide; lectures without one contribute their title.

    Returns [{"text": ..., "document_id": ...}] in lecture order.
    """
    lectures = (
        await db.scalars(
            select(Document)
            .where(
                Document.course_id == course_id, Document.kind == "slides", Document.status == "ready", Document.in_knowledge_base.is_(True)
            )
            .order_by(Document.lecture_number.nulls_last(), Document.id)
        )
    ).all()
    objectives = []
    for doc in lectures:
        texts = (
            await db.scalars(
                select(Chunk.text).where(
                    Chunk.document_id == doc.id,
                    Chunk.heading.regexp_match("^(Lernziel|Learning (goal|objective))", "i"),
                )
            )
        ).all()
        goals = [ln.strip("-• ") for text in texts for ln in text.splitlines()[1:] if ln.strip()]
        if not goals:
            goals = [re.sub(r"^(Vorlesung|Lecture)\s*\d+\s*:\s*", "", doc.title)]
        objectives += [{"text": g, "document_id": doc.id} for g in goals]
    return objectives


def _overlap(a: str, b: str) -> int:
    return len({t for t in tokenize(a) if len(t) >= 4} & {t for t in tokenize(b) if len(t) >= 4})


async def assign_objectives(db: AsyncSession, course_id: int, tasks: list[dict], objectives: list[dict]) -> None:
    """Map each task to its lecture (best-matching slide), then to the best goal of that lecture."""
    for task in tasks:
        if task.get("objective_index") is not None:
            continue
        text = f"{task.get('title', '')} {task.get('statement', '')}"
        hits = await retrieve(db, course_id, text, k=3, kinds=["slides"])
        lecture_ids = [h.document_id for h in hits if not h.is_overview] or [h.document_id for h in hits]
        candidates = [i for i, o in enumerate(objectives) if lecture_ids and o["document_id"] == lecture_ids[0]]
        # best overlap within the lecture; ties keep lecture order
        task["objective_index"] = (
            max(candidates, key=lambda i: (_overlap(text, objectives[i]["text"]), -i)) if candidates else None
        )


def coverage_matrix(tasks: list[dict], objectives: list[str]) -> dict:
    """objective × Bloom level -> task numbers; plus objectives no task covers."""
    cells: dict[str, dict[str, list[int]]] = {}
    for number, task in enumerate(tasks, 1):
        idx = task.get("objective_index")
        if idx is None:
            continue
        cells.setdefault(str(idx), {}).setdefault(task.get("bloom_level", "apply"), []).append(number)
    return {
        "objectives": objectives,
        "levels": BLOOM_LEVELS,
        "level_labels": BLOOM_LABELS,
        "cells": cells,
        "uncovered": [o for i, o in enumerate(objectives) if str(i) not in cells],
    }


# --- mock exam ----------------------------------------------------------------------
class ExamTask(BaseModel):
    title: str
    points: int
    statement: str
    solution: str = Field(description="Model solution with grading scheme")
    bloom_level: str = Field(description="remember|understand|apply|analyze|evaluate|create")
    objective_index: int = Field(description="Index into the numbered learning objectives, -1 if none")


class ExamDraft(BaseModel):
    title: str
    intro: str = Field(description="Cover text: duration, allowed aids, like the old exam")
    tasks: list[ExamTask]


async def _exam_sources(db: AsyncSession, course_id: int) -> list[Hit]:
    rows = (
        await db.execute(
            select(Chunk, Document)
            .join(Document, Document.id == Chunk.document_id)
            .where(
                Chunk.course_id == course_id,
                Document.status == "ready",
                Document.kind.in_(["exam", "exercise"]),
                Document.is_homework.is_(False),
                Document.in_knowledge_base.is_(True),
            )
            .order_by(Document.kind, Document.id, Chunk.page, Chunk.chunk_index)
        )
    ).all()
    return [
        Hit(c.id, d.id, d.title, d.kind, d.lecture_number, c.page, c.heading, c.text, 1.0, d.is_homework)
        for c, d in rows
    ]


def _unique_pages(hits: list[Hit]) -> list[dict]:
    seen, out = set(), []
    for i, hit in enumerate(hits, 1):
        if (hit.document_id, hit.page) not in seen:
            seen.add((hit.document_id, hit.page))
            out.append(hit.source(f"S{i}"))
    return out


def _points(heading: str) -> int | None:
    match = re.search(r"\((\d+)\s*(points?|Punkte?)\)", heading)
    return int(match.group(1)) if match else None


def offline_exam(sources: list[Hit], objectives: list[str], duration: int) -> dict:
    tasks = []
    for hit in sources:
        task_lines, solution = split_task(hit)
        if not task_lines or not re.match(r"(Aufgabe|Exercise|Task)\s*\d", hit.heading):
            continue  # skip cover pages
        statement = "\n".join(task_lines)
        tasks.append(
            {
                "title": re.sub(r"\s*\(\d+\s*(points?|Punkte?)\)", "", hit.heading),
                "points": _points(hit.heading) or 10,
                "statement": statement,
                "solution": "\n".join(s.split(":", 1)[-1].strip() for s in solution) or "–",
                "bloom_level": classify_bloom(statement),
                "source": hit.label,
            }
        )
    return {
        "title": "Mock exam",
        "intro": f"Working time: {duration} minutes. Compiled from old exam and exercise tasks.",
        "tasks": tasks,
    }


async def generate_exam(
    db: AsyncSession, course: Course, *, duration: int = 90, created_by: int | None = None
) -> Material:
    objective_rows = await learning_objectives(db, course.id)
    objectives = [o["text"] for o in objective_rows]
    sources = await _exam_sources(db, course.id)
    focus = (
        await db.scalars(
            select(Cluster.title)
            .where(Cluster.course_id == course.id, Cluster.status == "open")
            .order_by(Cluster.priority.desc())
            .limit(5)
        )
    ).all()

    async def offline(_):
        return offline_exam(sources, objectives, duration)

    result = await assistant.run_task(
        db,
        course,
        task="mock_exam",
        system=f"LECTURER STYLE:\n{style_brief(course)}",
        prompt=f"Create a mock exam ({duration} minutes) in the style, structure and point scheme of the old exam. "
        "New tasks, no copies. Cover as many learning objectives and different Bloom levels as possible. "
        "Weight the students' current problem topics more strongly.\n"
        "LEARNING OBJECTIVES (index: text):\n" + "\n".join(f"{i}: {o}" for i, o in enumerate(objectives)) + "\n"
        "CURRENT PROBLEM TOPICS:\n"
        + "\n".join(f"- {t}" for t in focus)
        + "\n\nSOURCES (old exam/exercises):\n"
        + "\n\n".join(f"[S{i}] ({h.label} – {h.heading})\n{h.text}" for i, h in enumerate(sources, 1)),
        output=ExamDraft,
        offline=offline,
        known_sources=sources,
        summary=f"{duration} minutes",
    )
    engine = result.engine
    if engine == "llm":
        content = result.output.model_dump()
        for task in content["tasks"]:
            idx = task.get("objective_index", -1)
            task["objective_index"] = idx if 0 <= idx < len(objectives) else None
            if task.get("bloom_level") not in BLOOM_LEVELS:
                task["bloom_level"] = classify_bloom(task["statement"])
    else:
        content = result.output
    await assign_objectives(db, course.id, content["tasks"], objective_rows)
    content["coverage"] = coverage_matrix(content["tasks"], objectives)
    content["total_points"] = sum(t.get("points", 0) for t in content["tasks"])
    content["duration_minutes"] = duration
    content["engine"] = engine
    material = Material(
        course_id=course.id,
        kind="exam",
        title=content.get("title") or "Mock exam",
        content=content,
        sources=_unique_pages(sources)[:6],
        minutes_saved=MINUTES_SAVED["exam"],
        created_by=created_by,
    )
    db.add(material)
    await db.commit()
    return material


# --- tutorial sheet ---------------------------------------------------------------
async def generate_tutorial(db: AsyncSession, course: Course, *, created_by: int | None = None) -> Material:
    """One task per top problem cluster plus a 90-minute run sheet for the tutor."""
    clusters = (
        await db.scalars(
            select(Cluster)
            .where(Cluster.course_id == course.id, Cluster.status == "open")
            .order_by(Cluster.priority.desc())
            .limit(3)
        )
    ).all()
    tasks, sources, engines = [], [], set()
    for cluster in clusters:
        ctx = await build_context(db, course, cluster)
        content, srcs, engine = await generate_exercise(ctx, 3)  # falls back to an offline draft by itself
        engines.add(engine)
        tasks.append(
            {
                "title": f"Task {len(tasks) + 1}: {cluster.title}",
                "statement": content["statement"],
                "solution": content["solution"],
                "hints": content["hints"],
                "bloom_level": content.get("bloom_level", "apply"),
                "misconception": cluster.misconception,
                "questions": ctx.questions[:3],
            }
        )
        sources += srcs
    plan, minute = [], 0
    plan.append({"minutes": 10, "activity": "Warm-up: read out this week's most common problems from the board"})
    for task in tasks:
        plan.append({"minutes": 20, "activity": f"{task['title']} in small groups, give hints step by step only"})
        plan.append({"minutes": 5, "activity": "Short plenary discussion, address the typical misconception"})
    plan.append({"minutes": 5, "activity": "Wrap-up: collect open questions privately in LernLoop"})
    for step in plan:
        step["start"] = minute
        minute += step["minutes"]
    intro = "Tutorial sheet on this week's top problems: " + ", ".join(c.title for c in clusters)
    material = Material(
        course_id=course.id,
        kind="tutorial",
        title="Tutorial sheet: problems of the week",
        content={
            "intro": intro,
            "tasks": tasks,
            "plan": plan,
            "engine": "llm" if "llm" in engines else "offline",
        },
        sources=sources[:6],
        minutes_saved=MINUTES_SAVED["tutorial"],
        created_by=created_by,
    )
    db.add(material)
    await db.commit()
    return material
