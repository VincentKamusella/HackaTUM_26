"""Concept map: a course's knowledge as a DAG from exam topics down to atomic skills.

Where it comes from:
- `MapSpec` is the validated exchange format. The seed ships a hand-written spec per demo course;
  `build_spec()` asks Claude to derive one from the research agent's bundle (slides, old exams, web).
- Old-exam subtasks are linked to the nodes they need (`ConceptLink`).

How a student moves on it:
- `diagnose()` reads an uploaded solution, finds the wrong step and walks down the map to the
  deepest node that explains it (e.g. Balance equations -> Integrals -> Closed integral).
- The node becomes a gap; every ancestor shows as "affected". A short check question on the
  node closes the gap again (`check_answer()`).
"""

from __future__ import annotations

import base64
import logging
import re
from collections import deque
from datetime import UTC, datetime
from typing import Literal

import pymupdf
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import analyst
from app.models import (
    Cluster,
    ConceptEdge,
    ConceptLink,
    ConceptNode,
    ConceptState,
    Course,
    Diagnosis,
    Document,
    ExamTask,
)
from app.services import llm

log = logging.getLogger(__name__)

MAX_DEPTH = 5
MAX_EVIDENCE = 8
MIN_CONFIDENCE = 0.6
STATES = ("unknown", "gap", "mastered")

# --- exchange format -----------------------------------------------------------------------------


class Misconception(BaseModel):
    id: str = Field(min_length=1, max_length=60)
    label: str = Field(min_length=3, max_length=300, description="What the student wrongly believes or skips")
    type: Literal["gap", "misconception"] = "misconception"
    signals: list[str] = Field(default_factory=list, description="Regexes that reveal it in a written step")


class Check(BaseModel):
    question: str = Field(min_length=5)
    answer: str = Field(min_length=1, description="Model answer shown after the attempt")
    accept: list[str] = Field(default_factory=list, description="Regexes; one match counts as correct offline")


class NodeSpec(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9_]{2,80}$")
    title: str = Field(min_length=2, max_length=200)
    kind: Literal["topic", "concept", "atom"]
    description: str = ""
    refs: list[str] = Field(default_factory=list)
    misconceptions: list[Misconception] = Field(default_factory=list)
    check: Check | None = None


class LinkSpec(BaseModel):
    task: int = Field(ge=1)
    part: str = Field(pattern=r"^[a-z]$")
    nodes: list[str] = Field(min_length=1)
    slips: list[str] = Field(default_factory=list, description="Regexes of known calculation slips (no gap)")


class MapSpec(BaseModel):
    nodes: list[NodeSpec] = Field(min_length=1)
    edges: list[list[str]] = Field(default_factory=list, description="[parent, child]: parent requires child")
    links: list[LinkSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> MapSpec:
        keys = [n.key for n in self.nodes]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate node keys")
        known = set(keys)
        for edge in self.edges:
            if len(edge) != 2:
                raise ValueError(f"edge {edge} must be [parent, child]")
            parent, child = edge
            if parent not in known or child not in known:
                raise ValueError(f"edge {parent} -> {child} references an unknown node")
            if parent == child:
                raise ValueError(f"self-loop on {parent}")
        for link in self.links:
            missing = [k for k in link.nodes if k not in known]
            if missing:
                raise ValueError(f"task {link.task}{link.part} links unknown nodes {missing}")
        children: dict[str, list[str]] = {k: [] for k in keys}
        for parent, child in self.edges:
            children[parent].append(child)
        # acyclic and not deeper than MAX_DEPTH
        depth: dict[str, int] = {}
        visiting: set[str] = set()

        def walk(k: str) -> int:
            if k in depth:
                return depth[k]
            if k in visiting:
                raise ValueError(f"cycle through {k}")
            visiting.add(k)
            depth[k] = 1 + max((walk(c) for c in children[k]), default=0)
            visiting.discard(k)
            return depth[k]

        if max(walk(k) for k in keys) > MAX_DEPTH:
            raise ValueError(f"map is deeper than {MAX_DEPTH} levels")
        for node in self.nodes:
            if node.kind == "atom" and children[node.key]:
                raise ValueError(f"atom {node.key} must not have children")
            for m in node.misconceptions:
                for s in m.signals:
                    re.compile(s)
        return self


class ResearchSource(BaseModel):
    type: Literal["slide", "exam", "web", "script"]
    ref: str


class ResearchTopic(BaseModel):
    title: str
    summary: str = ""
    sources: list[ResearchSource] = Field(default_factory=list)


class ResearchBundle(BaseModel):
    """What the research agent hands over: course knowledge from slides, old exams and the web."""

    course: str
    topics: list[ResearchTopic] = Field(min_length=1)
    exam_questions: list[dict] = Field(default_factory=list, description="[{task, part, text, solution}]")


# --- storing and reading the map -----------------------------------------------------------------


async def load_spec(db: AsyncSession, course: Course, spec: MapSpec, *, source: str = "seed") -> int:
    """Replace the course's map with `spec`. Student states on removed nodes are dropped."""
    await db.execute(delete(ConceptLink).where(ConceptLink.course_id == course.id))
    await db.execute(delete(ConceptEdge).where(ConceptEdge.course_id == course.id))
    await db.execute(delete(ConceptNode).where(ConceptNode.course_id == course.id))
    ids: dict[str, int] = {}
    for order, n in enumerate(spec.nodes):
        row = ConceptNode(
            course_id=course.id,
            key=n.key,
            title=n.title,
            description=n.description,
            kind=n.kind,
            order=order,
            refs=n.refs,
            misconceptions=[m.model_dump() for m in n.misconceptions],
            check=n.check.model_dump() if n.check else {},
            source=source,
            approved=source != "research",
        )
        db.add(row)
        await db.flush()
        ids[n.key] = row.id
    for parent, child in spec.edges:
        db.add(ConceptEdge(course_id=course.id, parent_id=ids[parent], child_id=ids[child]))
    for link in spec.links:
        for key in link.nodes:
            db.add(
                ConceptLink(
                    course_id=course.id, task_number=link.task, part_label=link.part, node_id=ids[key], slips=link.slips
                )
            )
    await db.commit()
    return len(spec.nodes)


class Graph:
    def __init__(self, nodes: list[ConceptNode], edges: list[ConceptEdge]):
        self.nodes = {n.id: n for n in nodes}
        self.children: dict[int, list[int]] = {n.id: [] for n in nodes}
        self.parents: dict[int, list[int]] = {n.id: [] for n in nodes}
        for e in edges:
            self.children[e.parent_id].append(e.child_id)
            self.parents[e.child_id].append(e.parent_id)

    def descendants(self, start: int) -> set[int]:
        seen, todo = set(), [start]
        while todo:
            for c in self.children[todo.pop()]:
                if c not in seen:
                    seen.add(c)
                    todo.append(c)
        return seen

    def ancestors(self, start: int) -> set[int]:
        seen, todo = set(), [start]
        while todo:
            for p in self.parents[todo.pop()]:
                if p not in seen:
                    seen.add(p)
                    todo.append(p)
        return seen

    def path_down(self, starts: list[int], target: int) -> list[int]:
        """Shortest path from one of `starts` down to `target` (inclusive); the topic chain shown to the student."""
        for s in starts:
            if s == target:
                return self.path_to_root(target)
        queue = deque([[s] for s in starts])
        seen = set(starts)
        while queue:
            path = queue.popleft()
            for c in self.children[path[-1]]:
                if c == target:
                    return self.path_to_root(path[0])[:-1] + path + [c]
                if c not in seen:
                    seen.add(c)
                    queue.append(path + [c])
        return self.path_to_root(target)

    def path_to_root(self, node: int) -> list[int]:
        """node's chain up to a topic, following the first parent (topic first)."""
        chain = [node]
        while self.parents[chain[-1]] and len(chain) <= MAX_DEPTH:
            chain.append(self.parents[chain[-1]][0])
        return list(reversed(chain))


async def graph(db: AsyncSession, course_id: int) -> Graph:
    nodes = (
        await db.scalars(select(ConceptNode).where(ConceptNode.course_id == course_id).order_by(ConceptNode.order))
    ).all()
    edges = (await db.scalars(select(ConceptEdge).where(ConceptEdge.course_id == course_id))).all()
    return Graph(list(nodes), list(edges))


async def _states(db: AsyncSession, course_id: int, user_id: int) -> dict[int, ConceptState]:
    rows = (
        await db.scalars(
            select(ConceptState).where(ConceptState.course_id == course_id, ConceptState.user_id == user_id)
        )
    ).all()
    return {r.node_id: r for r in rows}


def derived_state(g: Graph, states: dict[int, str], node_id: int) -> str:
    """gap (own), affected (a prerequisite below is a gap), mastered, or unknown."""
    own = states.get(node_id, "unknown")
    if own == "gap":
        return "gap"
    if any(states.get(d) == "gap" for d in g.descendants(node_id)):
        return "affected"
    return own


def node_json(n: ConceptNode) -> dict:
    return {
        "id": n.id,
        "key": n.key,
        "title": n.title,
        "kind": n.kind,
        "description": n.description,
        "refs": n.refs,
        "has_check": bool(n.check),
        "approved": n.approved,
    }


_REF = re.compile(r"Lecture\s*(\d+)(?:\s*,\s*slides?\s*(\d+))?", re.I)


async def ref_sources(db: AsyncSession, course_id: int, refs: list) -> list[dict]:
    """'Lecture 2, slide 4' -> {document_id, page, label} for the slide panel; unknown refs are dropped."""
    lectures = dict(
        (
            await db.execute(
                select(Document.lecture_number, Document.id).where(
                    Document.course_id == course_id, Document.kind == "slides", Document.lecture_number.is_not(None)
                )
            )
        ).all()
    )
    out = []
    for ref in refs:
        for m in _REF.finditer(ref if isinstance(ref, str) else ""):
            doc = lectures.get(int(m.group(1)))
            if doc:
                page = int(m.group(2) or 1)
                out.append({"document_id": doc, "page": page, "label": f"L{m.group(1)} · slide {page}"})
    return out


def progress(g: Graph, states: dict[int, str], node_id: int) -> dict:
    """Over the node and everything it builds on: how many are mastered, how many are gaps."""
    ids = {node_id} | g.descendants(node_id)
    return {
        "total": len(ids),
        "mastered": sum(states.get(i) == "mastered" for i in ids),
        "gaps": sum(states.get(i) == "gap" for i in ids),
    }


async def concept_map(db: AsyncSession, course: Course, user_id: int, *, staff: bool = False) -> dict:
    from app.services.concept_growth import hide_from  # map growth: proposed nodes are not public yet

    full = await graph(db, course.id)
    hidden = await hide_from(db, full, user_id, staff=staff)
    g = full
    if hidden:
        keep = [n for i, n in full.nodes.items() if i not in hidden]
        edges = (await db.scalars(select(ConceptEdge).where(ConceptEdge.course_id == course.id))).all()
        g = Graph(keep, [e for e in edges if e.parent_id not in hidden and e.child_id not in hidden])
    own = {k: v.state for k, v in (await _states(db, course.id, user_id)).items()}
    gaps: dict[int, int] = {}
    if staff:  # anonymous counts: how many students have a gap on each node
        rows = (
            await db.execute(
                select(ConceptState.node_id, func.count())
                .where(ConceptState.course_id == course.id, ConceptState.state == "gap")
                .group_by(ConceptState.node_id)
            )
        ).all()
        gaps = dict(rows)
    links = (await db.scalars(select(ConceptLink).where(ConceptLink.course_id == course.id))).all()
    exam_refs: dict[int, list[str]] = {}
    for link in links:
        exam_refs.setdefault(link.node_id, []).append(f"Task {link.task_number}{link.part_label}")
    nodes = []
    for n in g.nodes.values():
        item = node_json(n)
        item["state"] = derived_state(g, own, n.id)
        item["exam"] = sorted(set(exam_refs.get(n.id, [])))
        item["progress"] = progress(g, own, n.id)
        item["also_in"] = [{"id": p, "title": g.nodes[p].title} for p in g.parents[n.id]]
        item["reflection"] = ""
        item["status"] = n.status
        if staff:
            item["students_with_gap"] = gaps.get(n.id, 0)
        nodes.append(item)
    states = await _states(db, course.id, user_id)
    for item in nodes:
        if item["id"] in states:
            item["reflection"] = states[item["id"]].reflection
            item["evidence"] = states[item["id"]].evidence[-3:]
    roots = [n.id for n in g.nodes.values() if not g.parents[n.id]]
    if staff:  # the topics with the most students in trouble first
        roots.sort(key=lambda r: -sum(gaps.get(i, 0) for i in {r} | g.descendants(r)))
    return {
        "course": {
            "title": course.title,
            "code": course.code,
            "total": len(g.nodes),
            "mastered": sum(s == "mastered" for s in own.values()),
            "gaps": sum(s == "gap" for s in own.values()),
            "students_with_gap": sum(gaps.values()) if staff else None,
        },
        "nodes": nodes,
        "edges": [[p, c] for p, cs in g.children.items() for c in cs],
        "roots": roots,
        # proposed nodes from map growth do not count as "lecturer still reviewing the whole map"
        "approved": all(n.approved for n in g.nodes.values() if n.status != "proposed"),
    }


async def set_state(
    db: AsyncSession, course_id: int, user_id: int, node_id: int, state: str, *, source: str, text: str
) -> ConceptState:
    assert state in STATES
    row = await db.scalar(select(ConceptState).where(ConceptState.user_id == user_id, ConceptState.node_id == node_id))
    if row is None:
        row = ConceptState(user_id=user_id, course_id=course_id, node_id=node_id, evidence=[])
        db.add(row)
    row.state = state
    row.evidence = [*row.evidence, {"source": source, "text": text[:300], "at": datetime.now(UTC).isoformat()}][
        -MAX_EVIDENCE:
    ]
    return row


# --- diagnosis of an uploaded solution -----------------------------------------------------------

ErrorType = Literal["gap", "misconception", "slip", "follow_on"]


class StepFinding(BaseModel):
    step: int = Field(ge=1, description="1-based number of the transcribed step")
    verdict: Literal["correct", "wrong"]
    error_type: ErrorType | None = Field(None, description="Only for wrong steps")
    explanation: str = Field("", description="What is wrong, without giving away the official result")
    node_key: str | None = Field(None, description="Deepest map node that explains the error; null for slips")
    confidence: float = Field(0.0, ge=0.0, le=1.0)


class DiagnosisOut(BaseModel):
    steps: list[str] = Field(description="The student's solution as numbered steps, transcribed verbatim")
    findings: list[StepFinding]
    summary: str = Field(description="Two sentences for the student: what went wrong and what to work on")


def split_steps(text: str) -> list[str]:
    steps = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:\(?\d+[.)]|[-•*]|step\s*\d+:?)\s*", "", line.strip(), flags=re.I)
        if len(line) >= 2:
            steps.append(line)
    return steps


def pdf_text(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return "\n".join(page.get_text() for page in doc)


async def _candidates(
    db: AsyncSession, g: Graph, task: ExamTask, label: str | None
) -> tuple[list[int], list[int], list[str]]:
    """(linked node ids, linked + all their descendants, known slip patterns) for the task or one subtask."""
    q = select(ConceptLink).where(ConceptLink.course_id == task.course_id, ConceptLink.task_number == task.number)
    if label:
        q = q.where(ConceptLink.part_label == label)
    links = (await db.scalars(q.order_by(ConceptLink.id))).all()
    linked = list(dict.fromkeys(link.node_id for link in links))
    slips = list(dict.fromkeys(s for link in links for s in link.slips))
    pool: list[int] = list(linked)
    for n in linked:
        pool += [d for d in sorted(g.descendants(n)) if d not in pool]
    return linked, pool, slips


def _offline(
    steps: list[str], g: Graph, pool: list[int], slips: list[str], solution: str
) -> tuple[list[StepFinding], str]:
    """Known error patterns from the lecturer's material, matched per step (deepest node wins)."""
    findings: list[StepFinding] = []
    deepest_first = sorted(pool, key=lambda i: -len(g.path_to_root(i)))
    for number, step in enumerate(steps, start=1):
        hit = None
        for node_id in deepest_first:
            for m in g.nodes[node_id].misconceptions:
                if any(re.search(s, step, re.I) for s in m["signals"]):
                    hit = (node_id, m)
                    break
            if hit:
                break
        if hit:
            node_id, m = hit
            findings.append(
                StepFinding(
                    step=number,
                    verdict="wrong",
                    error_type=m.get("type", "misconception"),
                    explanation=m["label"],
                    node_key=g.nodes[node_id].key,
                    confidence=0.8,
                )
            )
            break  # later steps build on this one
        if any(re.search(s, step, re.I) for s in slips):
            findings.append(
                StepFinding(
                    step=number,
                    verdict="wrong",
                    error_type="slip",
                    explanation="The method is right, but the calculation in this step is off. Recompute it.",
                    confidence=0.7,
                )
            )
            break
    if findings:
        return findings, ""
    numbers = set(re.findall(r"-?\d+(?:[.,]\d+)?", solution))
    final = set(re.findall(r"-?\d+(?:[.,]\d+)?", " ".join(steps[-2:])))
    if numbers and numbers & final:
        return [], "Your solution matches the official result. Well done."
    return [], "unclear"


async def _claude(task: ExamTask, label: str | None, g: Graph, pool: list[int], text: str, files: list[dict]):
    parts = [p for p in task.parts if not label or p["label"] == label]
    nodes = "\n".join(
        f"- {g.nodes[i].key} [{g.nodes[i].kind}] {g.nodes[i].title}: {g.nodes[i].description}"
        + "".join(f"\n    known mistake: {m['label']}" for m in g.nodes[i].misconceptions)
        for i in pool
    )
    prompt = (
        f"EXAM TASK {task.number}: {task.title}\n{task.preamble}\n"
        + "\n".join(f"{p['label']}) {p['text']}\nOFFICIAL SOLUTION (never reveal): {p['solution']}" for p in parts)
        + f"\n\nCONCEPT MAP NODES (parent topics first, atomic skills last):\n{nodes}\n\n"
        + (f"STUDENT SOLUTION (typed):\n{text}" if text else "STUDENT SOLUTION: see the attached file.")
    )
    return await llm.structured(
        "You are an expert corrector for this university course. Transcribe the student's solution into "
        "numbered steps. Mark each step correct or wrong. For the FIRST wrong step decide the error type: "
        "'slip' (method right, arithmetic wrong), 'gap' (a needed skill is missing), 'misconception' (a wrong "
        "belief), 'follow_on' (only wrong because of an earlier error). For gap/misconception pick the DEEPEST "
        "node of the concept map that explains it; walk down to the prerequisite that is actually missing, "
        "not the topic. Use only the given node keys. Never reveal the official result. Answer in English.",
        prompt,
        DiagnosisOut,
        role="analyst",
        effort="high",
        images=files,
    )


async def diagnose(
    db: AsyncSession,
    course: Course,
    user_id: int,
    task: ExamTask,
    *,
    label: str | None = None,
    text: str = "",
    file: bytes | None = None,
    media_type: str = "",
) -> dict:
    g = await graph(db, course.id)
    linked, pool, slip_rx = await _candidates(db, g, task, label)
    if not linked:
        raise LookupError("This task is not linked to the concept map yet")
    if file and media_type == "application/pdf" and not llm.enabled():
        text = pdf_text(file)
        file = None
    files = []
    if file:
        block = "document" if media_type == "application/pdf" else "image"
        files = [
            {
                "type": block,
                "source": {"type": "base64", "media_type": media_type, "data": base64.b64encode(file).decode()},
            }
        ]

    engine = "offline"
    out = await _claude(task, label, g, pool, text, files) if llm.enabled() else None
    if out is not None:
        engine = "llm"
        steps, findings, summary = out.steps, out.findings, out.summary
    else:
        if file:
            raise RuntimeError("Photos need Claude. Paste your steps as text or upload a PDF.")
        steps = split_steps(text)
        if not steps:
            raise ValueError("No steps found in your solution")
        solution = " ".join(p["solution"] for p in task.parts if not label or p["label"] == label)
        findings, summary = _offline(steps, g, pool, slip_rx, solution)

    by_key = {g.nodes[i].key: i for i in pool}
    result: list[dict] = []
    for f in findings:
        if f.step > len(steps):
            continue
        node_id = by_key.get(f.node_key or "")
        uncertain = (
            f.verdict == "wrong"
            and f.error_type in ("gap", "misconception")
            and (node_id is None or f.confidence < MIN_CONFIDENCE)
        )
        if uncertain:  # guardrail: no atom-level claim without a valid node and enough confidence
            node_id = linked[0]
        path = g.path_down(linked, node_id) if node_id else []
        result.append(
            {
                **f.model_dump(),
                "node_id": node_id,
                "uncertain": uncertain,
                "path": [{"id": i, "title": g.nodes[i].title, "kind": g.nodes[i].kind} for i in path],
            }
        )

    wrong = [r for r in result if r["verdict"] == "wrong"]
    if summary == "unclear" or (not wrong and not summary):
        summary = "I could not find the error with confidence. A tutor should look at this solution."
        status = "unclear"
    elif not wrong:
        status = "correct"
    else:
        status = "error"

    # learner state: the root-cause node becomes a gap; a correct solution masters the linked nodes
    first = wrong[0] if wrong else None
    evidence = f"Task {task.number}{label or ''}: " + (first["explanation"] if first else "solved correctly")
    if first and first["error_type"] in ("gap", "misconception") and not first["uncertain"]:
        node = g.nodes[first["node_id"]]
        await set_state(db, course.id, user_id, node.id, "gap", source="exam upload", text=evidence)
        await analyst.record(
            db,
            user_id=user_id,
            course_id=course.id,
            topic=node.title,
            kind="misconception" if first["error_type"] == "misconception" else "gap",
            description=first["explanation"],
            source="exam upload",
            evidence=evidence,
            refs=[],
            weight=0.2,
        )
        if not summary:
            chain = " → ".join(p["title"] for p in first["path"])
            summary = f"Step {first['step']} goes wrong. The cause sits deeper: {chain}."
    elif status == "correct":
        for node_id in linked:
            await set_state(db, course.id, user_id, node_id, "mastered", source="exam upload", text=evidence)
    elif first and first["error_type"] == "slip" and not summary:
        summary = f"Step {first['step']} has a calculation slip. Your method is right, no knowledge gap found."

    row = Diagnosis(
        user_id=user_id,
        course_id=course.id,
        task_id=task.id,
        engine=engine,
        steps=steps,
        findings=result,
        summary=summary,
    )
    db.add(row)
    await db.commit()
    return {
        "id": row.id,
        "engine": engine,
        "status": status,
        "steps": steps,
        "findings": result,
        "summary": summary,
        "next_node": first["node_id"] if first and first["error_type"] in ("gap", "misconception") else None,
    }


# --- closing a gap ---------------------------------------------------------------------------------


class CheckVerdict(BaseModel):
    correct: bool
    feedback: str = Field(description="One or two sentences; explain the idea if wrong")


async def check_answer(db: AsyncSession, course: Course, user_id: int, node: ConceptNode, answer: str) -> dict:
    if not node.check:
        raise LookupError("This node has no check question")
    verdict = None
    if llm.enabled():
        verdict = await llm.structured(
            "You check a student's short answer to a check question on one atomic skill. Be fair: accept "
            "equivalent formulations and notation. Answer in English.",
            f"QUESTION: {node.check['question']}\nMODEL ANSWER: {node.check['answer']}\nSTUDENT: {answer}",
            CheckVerdict,
            effort="low",
            max_tokens=2000,
        )
    if verdict is None:
        ok = any(re.search(rx, answer, re.I) for rx in node.check.get("accept", []))
        verdict = CheckVerdict(
            correct=ok, feedback="Correct." if ok else "Not quite. Compare with the model answer below."
        )
    if verdict.correct:
        await set_state(db, course.id, user_id, node.id, "mastered", source="check question", text=answer)
        await db.execute(analyst_resolve_stmt(user_id, course.id, node.title))
    await db.commit()
    g = await graph(db, course.id)
    own = {k: v.state for k, v in (await _states(db, course.id, user_id)).items()}
    remaining = [i for i, s in own.items() if s == "gap"]
    nxt = remaining[0] if remaining else None
    return {
        "correct": verdict.correct,
        "feedback": verdict.feedback,
        "model_answer": node.check["answer"],
        "state": derived_state(g, own, node.id),
        "next_gap": {"id": nxt, "title": g.nodes[nxt].title} if nxt else None,
    }


def analyst_resolve_stmt(user_id: int, course_id: int, topic: str):
    from sqlalchemy import update

    from app.models import StudentProblem

    return (
        update(StudentProblem)
        .where(StudentProblem.user_id == user_id, StudentProblem.course_id == course_id, StudentProblem.topic == topic)
        .values(status="resolved")
    )


async def reflect(db: AsyncSession, course: Course, user_id: int, node: ConceptNode, text: str) -> None:
    row = await db.scalar(select(ConceptState).where(ConceptState.user_id == user_id, ConceptState.node_id == node.id))
    if row is None:
        row = ConceptState(user_id=user_id, course_id=course.id, node_id=node.id, evidence=[])
        db.add(row)
    row.reflection = text[:1000]
    await db.commit()


async def node_detail(db: AsyncSession, course: Course, user_id: int, node: ConceptNode) -> dict:
    g = await graph(db, course.id)
    own = {k: v.state for k, v in (await _states(db, course.id, user_id)).items()}
    item = node_json(node)
    item["state"] = derived_state(g, own, node.id)
    item["path"] = [{"id": i, "title": g.nodes[i].title} for i in g.path_to_root(node.id)]
    item["children"] = [
        {"id": c, "title": g.nodes[c].title, "state": derived_state(g, own, c)} for c in g.children[node.id]
    ]
    item["check_question"] = node.check.get("question") if node.check else None
    item["misconceptions"] = [m["label"] for m in node.misconceptions]
    item["sources"] = await ref_sources(db, course.id, node.refs)
    item["progress"] = progress(g, own, node.id)
    return item


# --- building a map from the research agent's bundle -------------------------------------------


async def build_spec(bundle: ResearchBundle) -> MapSpec | None:
    """Claude turns the research bundle into a validated map; one retry with the validation error."""
    system = (
        "You build a prerequisite map for a university course, for diagnosing exam mistakes. Start with the "
        "exam topics (kind 'topic'), decompose each into the concepts it needs ('concept') and keep going "
        f"until you reach atomic skills ('atom'): one checkable skill each. At most {MAX_DEPTH} levels. Reuse "
        "one node when several topics need the same basic skill (e.g. integrals), do not duplicate it. Include "
        "mathematical and physical foundations students typically lack. Each atom gets a short check question "
        "with a model answer and 1-3 typical misconceptions. Link every exam subtask to the nodes it needs. "
        "Keys are snake_case. Edges are (parent, child) meaning parent requires child."
    )
    prompt = bundle.model_dump_json(indent=1)
    for attempt in range(2):  # llm.structured returns None when the validator rejects the map
        spec = await llm.structured(system, prompt, MapSpec, effort="high", max_tokens=32000)
        if spec is not None:
            return spec
        log.warning("map spec unavailable or invalid (attempt %s)", attempt + 1)
    return None


# --- problem board -> map ---------------------------------------------------------
_WORD = re.compile(r"[a-zäöüß0-9]+", re.I)
_SLIDE_REF = re.compile(r"Lecture\s*(\d+)(?:\s*,\s*slides?\s*(\d+)(?:\s*-\s*(\d+))?)?", re.I)


def _stems(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall(text.lower()):
        for suffix in ("ing", "es", "s"):
            if w.endswith(suffix) and len(w) - len(suffix) >= 4:
                w = w[: -len(suffix)]
                break
        if len(w) >= 4:
            out.add(w)
    return out


def _overlap(a: set[str], b: set[str]) -> int:
    """Words shared, also as part of a compound ("mergesort" contains "sort")."""
    return sum(any(x in y or y in x for y in b) for x in a)


def _ref_score(refs: list, lecture: int | None, page: int | None) -> float:
    best = 0.0
    for ref in refs:
        for m in _SLIDE_REF.finditer(ref if isinstance(ref, str) else ""):
            if lecture is None or int(m.group(1)) != lecture:
                continue
            lo = int(m.group(2)) if m.group(2) else None
            hi = int(m.group(3) or m.group(2)) if m.group(2) else None
            best = max(best, 2.0 if page and lo and lo <= page <= hi else 0.5)
    return best


def match_concept(nodes: list[ConceptNode], cluster: Cluster, doc: Document | None) -> int | None:
    """The concept-map node a problem cluster is about: shared words with the node title, plus the same slide.

    Returns None when nothing matches well enough; the board then shows no map link.
    """
    title, goal = _stems(cluster.title), _stems(cluster.learning_objective or "")
    lecture = doc.lecture_number if doc else None
    best, best_score = None, 0.0
    for n in nodes:
        node_words = _stems(n.title)
        score = 3 * _overlap(node_words, title) + _overlap(node_words, goal) + _ref_score(n.refs or [], lecture, cluster.page)
        score += 0.1 if n.kind != "topic" else 0  # on a tie prefer the more specific node
        if score > best_score:
            best, best_score = n.id, score
    return best if best_score >= 2 else None


async def map_nodes(db: AsyncSession, course_id: int) -> list[ConceptNode]:
    """Public nodes only: proposed or rejected nodes from map growth are never linked."""
    return list(
        (
            await db.scalars(
                select(ConceptNode).where(
                    ConceptNode.course_id == course_id,
                    ConceptNode.approved.is_(True),
                    ConceptNode.status == "confirmed",
                )
            )
        ).all()
    )
