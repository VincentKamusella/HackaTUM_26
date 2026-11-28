"""Real exam practice: old exam documents become tasks with subtasks, points, official solutions and topics.

Parsing runs at ingestion of every `exam` document. Each subtask is mapped to the lecture slide it
needs (its "required topic"), which is what the analysing agent checks a student's readiness against.
"""

import re

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Document, ExamTask
from app.services.agent_service import first_step_hint
from app.services.embedding_service import tokenize
from app.services.rag_service import retrieve

_TASK = re.compile(r"^(?:Task|Aufgabe|Exercise)\s+(\d+)\s*:\s*(.+?)\s*(?:\((\d+)\s*(?:points?|Punkte?)\))?$", re.I)
_PART = re.compile(r"^([a-z])\)\s*(.+)$")
_SOLUTION = re.compile(r"^(?:Solution|Lösung)\s*([a-z])?\)?\s*:\s*(.+)$", re.I)
_POINTS = re.compile(r"\s*\((\d+)\s*(?:points?|Punkte?)\)\s*$", re.I)


def parse_task(heading: str, text: str) -> dict | None:
    """One exam page -> {number, title, points, preamble, parts}. Cover pages and non-tasks return None."""
    match = _TASK.match(heading.strip())
    if not match:
        return None
    number, title, points = int(match.group(1)), match.group(2).strip(), int(match.group(3) or 0)
    preamble, parts, solutions = [], [], {}
    for line in [ln.strip() for ln in text.splitlines()[1:] if ln.strip()]:
        if sol := _SOLUTION.match(line):
            solutions[(sol.group(1) or "a").lower()] = sol.group(2).strip()
        elif part := _PART.match(line):
            body = part.group(2)
            pts = _POINTS.search(body)
            parts.append(
                {
                    "label": part.group(1),
                    "text": _POINTS.sub("", body).strip(),
                    "points": int(pts.group(1)) if pts else 0,
                }
            )
        elif not parts:
            preamble.append(line)
    if not parts:
        return None
    unassigned = points - sum(p["points"] for p in parts)
    for part in parts:
        if not part["points"]:  # split remaining points evenly over subtasks without their own points
            part["points"] = max(1, unassigned // max(1, sum(1 for p in parts if not p["points"])))
        part["solution"] = solutions.get(part["label"], "")
    return {
        "number": number,
        "title": title,
        "points": points or sum(p["points"] for p in parts),
        "preamble": "\n".join(preamble),
        "parts": parts,
    }


async def _part_topic(db: AsyncSession, course_id: int, query: str, part_text: str) -> dict | None:
    """The lecture slide a subtask needs. A slide whose heading names something the subtask mentions
    ("Run Dijkstra …" -> "Dijkstra's algorithm") beats a generally similar one ("Problem statement")."""
    hits: dict[int, object] = {}
    for q in (query, part_text):  # with the task's given data, and the subtask on its own
        for h in await retrieve(db, course_id, q, k=5, kinds=["slides", "script"]):
            if not h.is_overview and (h.chunk_id not in hits or hits[h.chunk_id].score < h.score):
                hits[h.chunk_id] = h
    if not hits:
        return None
    named = set(tokenize(part_text))

    def score(hit) -> float:
        heading_terms = {t for t in tokenize(hit.heading) if len(t) >= 4}
        return hit.score + 0.3 * len(heading_terms & named) / max(1, len(heading_terms))

    hit = max(hits.values(), key=score)
    return {"name": hit.heading, "document_id": hit.document_id, "page": hit.page, "label": hit.label}


async def extract_tasks(db: AsyncSession, document: Document) -> int:
    """(Re)build the exam tasks of an exam document; each subtask gets its required lecture topic."""
    await db.execute(delete(ExamTask).where(ExamTask.document_id == document.id))
    rows = (
        await db.execute(
            select(Chunk.page, Chunk.heading, Chunk.text)
            .where(Chunk.document_id == document.id, Chunk.chunk_index == 0)
            .order_by(Chunk.page)
        )
    ).all()
    count = 0
    for page, heading, text in rows:
        task = parse_task(heading, text)
        if not task:
            continue
        topics: list[dict] = []
        for part in task["parts"]:
            query = f"{task['title']} {task['preamble']} {part['text']}"
            topic = await _part_topic(db, document.course_id, query, part["text"])
            part["topic"] = topic["name"] if topic else ""
            if topic and all(t["name"] != topic["name"] for t in topics):
                topics.append(topic)
        db.add(ExamTask(course_id=document.course_id, document_id=document.id, page=page, topics=topics, **task))
        count += 1
    await db.commit()
    return count


def part_by_label(task: ExamTask, label: str) -> dict | None:
    return next((p for p in task.parts if p["label"] == label), None)


def hints_for(task: ExamTask, part: dict, slide_text: str) -> list[str]:
    """Graduated hints: 1 direction (which lecture topic), 2 method (the key slide line), 3 first step."""
    topic = next((t for t in task.topics if t["name"] == part.get("topic")), None)
    where = f'{topic["label"]} ("{topic["name"]}")' if topic else "the lecture"
    part_tokens = set(tokenize(f"{task.preamble} {part['text']}"))
    lines = [ln.strip(" -•") for ln in slide_text.splitlines()[1:] if len(ln.strip()) > 8]
    method = max(lines, key=lambda ln: len(part_tokens & set(tokenize(ln))), default="")
    return [
        f"Direction: this subtask is about {where}.",
        f"Method: {method}" if method else "Method: write down what is given and what is asked for.",
        f"First step: {first_step_hint(part['solution'])}" if part.get("solution") else "First step: –",
    ]
