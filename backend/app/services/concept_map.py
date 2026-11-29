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
from sqlalchemy import delete, select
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
    Enrollment,
    ExamTask,
)
from app.services import llm

log = logging.getLogger(__name__)

MAX_DEPTH = 5
MAX_EVIDENCE = 8
MIN_CONFIDENCE = 0.6
STATES = ("unknown", "gap", "partly", "mastered")
# the student's own estimate sets the colour on the map; only a right check answer proves it
RATING_STATE = {"not_yet": "gap", "partly": "partly", "got_it": "mastered"}
PROOF = "check question"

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
    type: Literal["slide", "exam", "web", "script", "book"]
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
    """gap (own), affected (a prerequisite below is a gap), partly, mastered, or unknown."""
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


async def cohort(db: AsyncSession, course_id: int) -> dict:
    """Anonymous class numbers per node: who has a gap, who mastered it, how students rate themselves."""
    students = set(
        (
            await db.scalars(
                select(Enrollment.user_id).where(Enrollment.course_id == course_id, Enrollment.role == "student")
            )
        ).all()
    )
    rows = (
        await db.execute(
            select(ConceptState.node_id, ConceptState.user_id, ConceptState.state, ConceptState.self_rating).where(
                ConceptState.course_id == course_id
            )
        )
    ).all()
    gap: dict[int, set[int]] = {}
    mastered: dict[int, set[int]] = {}
    ratings: dict[int, dict[str, int]] = {}
    for node_id, uid, state, rating in rows:
        if uid not in students:
            continue
        if state == "gap":
            gap.setdefault(node_id, set()).add(uid)
        elif state == "mastered":
            mastered.setdefault(node_id, set()).add(uid)
        if rating:
            r = ratings.setdefault(node_id, {})
            r[rating] = r.get(rating, 0) + 1
    return {"students": students, "gap": gap, "mastered": mastered, "ratings": ratings}


def cohort_node(g: Graph, c: dict, node_id: int) -> dict:
    """The class on one node: students stuck on it, and students stuck on it or anything it builds on."""
    total = len(c["students"]) or 1
    own = c["gap"].get(node_id, set())
    below = set(own)
    for d in g.descendants(node_id):
        below |= c["gap"].get(d, set())
    return {
        "students_with_gap": len(own),
        "gap_share": round(len(own) / total, 3),
        "students_below": len(below),
        "below_share": round(len(below) / total, 3),
        "students_mastered": len(c["mastered"].get(node_id, set())),
        "ratings": c["ratings"].get(node_id, {}),
    }


async def concept_map(db: AsyncSession, course: Course, user_id: int, *, staff: bool = False) -> dict:
    from app.services.concept_growth import hide_from  # map growth: proposed nodes are not public yet

    full = await graph(db, course.id)
    hidden = await hide_from(db, full, user_id, staff=staff)
    # a draft from the research agent (not approved yet) is staff-only; the published map stays as it is
    drafts = {i for i, n in full.nodes.items() if n.status == "confirmed" and not n.approved}
    if not staff:
        hidden |= drafts
    g = full
    if hidden:
        keep = [n for i, n in full.nodes.items() if i not in hidden]
        edges = (await db.scalars(select(ConceptEdge).where(ConceptEdge.course_id == course.id))).all()
        g = Graph(keep, [e for e in edges if e.parent_id not in hidden and e.child_id not in hidden])
    own = {k: v.state for k, v in (await _states(db, course.id, user_id)).items()}
    klass = await cohort(db, course.id) if staff else None  # anonymous class numbers, never names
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
            item.update(cohort_node(g, klass, n.id))
            item["evidence_count"] = n.evidence_count
            item["draft"] = n.id in drafts
        nodes.append(item)
    states = await _states(db, course.id, user_id)
    for item in nodes:
        item["self_rating"] = None
        if item["id"] in states:
            item["reflection"] = states[item["id"]].reflection
            item["evidence"] = states[item["id"]].evidence[-3:]
            item["self_rating"] = states[item["id"]].self_rating
    # exam subtasks for the "what do I need for task 1a?" filter
    task_ids = dict(
        (await db.execute(select(ExamTask.number, ExamTask.id).where(ExamTask.course_id == course.id))).all()
    )
    by_label: dict[str, dict] = {}
    for link in sorted(links, key=lambda x: (x.task_number, x.part_label)):
        if link.node_id not in g.nodes:
            continue
        label = f"{link.task_number}{link.part_label}"
        entry = by_label.setdefault(label, {"label": label, "task_id": task_ids.get(link.task_number), "nodes": []})
        entry["nodes"].append(link.node_id)
    roots = [n.id for n in g.nodes.values() if not g.parents[n.id]]
    if staff:  # the topics with the most students in trouble first
        below = {item["id"]: item["students_below"] for item in nodes}
        roots.sort(key=lambda r: -below.get(r, 0))
    return {
        "course": {
            "title": course.title,
            "code": course.code,
            "total": len(g.nodes),
            "mastered": sum(s == "mastered" for s in own.values()),
            "gaps": sum(s == "gap" for s in own.values()),
            "students_with_gap": sum(len(u) for u in klass["gap"].values()) if staff else None,
            "students": len(klass["students"]) if staff else None,
            "students_stuck": len(set().union(*klass["gap"].values()))
            if staff and klass["gap"]
            else (0 if staff else None),
            "proposals": sum(n.status == "proposed" for n in g.nodes.values()) if staff else None,
            "drafts": len(drafts) if staff else None,
        },
        "nodes": nodes,
        "edges": [[p, c] for p, cs in g.children.items() for c in cs],
        "roots": roots,
        "tasks": list(by_label.values()),
        # proposed nodes from map growth do not count as "lecturer still reviewing the whole map"
        # staff: are there unpublished draft nodes? students: is there a published map at all?
        "approved": not drafts if staff else (bool(g.nodes) or not drafts),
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


class NewSkill(BaseModel):
    # no length limits: strict structured output drops them
    title: str = Field(
        description="Short name of the basic skill, at most 6 words, in the language of the map's node titles, "
        "e.g. 'Multiplying fractions'"
    )
    description: str = Field(description="What the skill is, one sentence, in the language of the map")
    reason: str = Field(description="Why the step's map node needs this skill, one sentence")
    typical_mistake: str = Field(default="", description="The mistake the student made, one sentence")


class StepFinding(BaseModel):
    step: int = Field(ge=1, description="1-based number of the transcribed step")
    verdict: Literal["correct", "wrong"]
    error_type: ErrorType | None = Field(None, description="Only for wrong steps")
    explanation: str = Field("", description="What is wrong, without giving away the official result")
    node_key: str | None = Field(None, description="Deepest map node that explains the error; null for slips")
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    skill: str = Field(
        default="",
        description="Only for wrong steps: the basic operation that went wrong, at most 6 words, in the language "
        "of the map's node titles, "
        "e.g. 'Multiplying fractions', 'Sign of work', 'Unit conversion kJ to J'. Also for slips.",
    )
    new_skill: NewSkill | None = Field(
        default=None,
        description="Only for gap/misconception whose root cause is a basic skill that NO given node covers "
        "(e.g. fraction arithmetic in a thermodynamics task); node_key is then the node the step belongs to",
    )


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
        "not the topic. Use only the given node keys. Never reveal the official result. Answer in English.\n"
        "Errors outside the course material count too: if the student applies a basic rule wrongly that the "
        "course takes for granted (e.g. multiplies fractions by adding numerators, drops a sign, converts units "
        "wrongly), that is a 'gap' or 'misconception', not a slip, as soon as the mistake is systematic (the "
        "wrong rule itself, or the same mistake in several steps). Then set new_skill for it when no given node "
        "covers it, and node_key to the node the step belongs to. Also set new_skill when the deepest given node "
        "is broader than the exact mistake (node 'Ideal gas', mistake: using c_v where c_p belongs): the exact "
        "misconception becomes its own node under that node. A one-off typo or a wrong digit stays a slip. "
        "For every wrong step name the basic operation in `skill`, so a repeated slip can be recognised.",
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
    if first is not None:
        # a basic skill outside the map (a systematic error, or the same slip again) becomes a shared node
        finding = next((f for f in findings if f.step == first["step"] and f.verdict == "wrong"), None)
        grown = await _grow_from_upload(db, course, user_id, g, first, finding, evidence) if finding else None
        if grown is not None:
            node_id, path_ids = grown
            if first["error_type"] == "slip":  # the model called it a slip; the same slip twice is a gap
                summary = (
                    f"Step {first['step']}: {finding.skill.strip()} went wrong again, like last time. "
                    "That is a skill to practise, so it is on your knowledge map now."
                )
            first.update(
                error_type="gap" if first["error_type"] == "slip" else first["error_type"],
                node_id=node_id,
                uncertain=False,
                path=[{"id": i, "title": t, "kind": k} for i, t, k in path_ids],
            )
            g = await graph(db, course.id)  # the map now has the new node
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


async def _grow_from_upload(
    db: AsyncSession, course: Course, user_id: int, g: Graph, first: dict, f: StepFinding, evidence: str
) -> tuple[int, list[tuple[int, str, str]]] | None:
    """Errors outside the course material: the first wrong step's basic skill goes on the map.

    - gap/misconception with `new_skill` (no node covers it): at once, as a proposed node under the step's node;
    - a slip with a named `skill`: only the second time (the same skill again within gap_checks.EXPIRY_DAYS),
      the first time it is a private candidate. One wrong digit is no knowledge gap; the same one twice is.
    The node is shared course-wide (concept_growth): hidden from the others until they make the same mistake,
    then counted on the same node, so the lecturer sees one number. Returns (node id, path) or None.
    """
    from app.services import concept_growth, gap_checks

    skill = f.new_skill
    if f.error_type == "slip":
        name = f.skill.strip()
        if not name:
            return None
        earlier = await gap_checks.similar_candidate(db, user_id, course.id, name)
        if earlier is None:
            await analyst.record(
                db,
                user_id=user_id,
                course_id=course.id,
                topic=name[:200],
                kind="gap",
                description=f"{name}: {f.explanation}"[:300],
                source="exam upload",
                evidence=evidence,
                refs=[],
                status="candidate",
            )
            return None
        earlier.status = "open"  # the second signal: the suspicion is confirmed
        skill = NewSkill(
            title=name,
            description=f"The rule behind '{name}', applied correctly.",
            reason=f"This step needs {name.lower()}.",
            typical_mistake=f.explanation,
        )
    elif f.error_type not in ("gap", "misconception") or skill is None or f.confidence < MIN_CONFIDENCE:
        return None
    # the parent: the step's own node, else the node the task is linked to; walk up if the map is full there
    anchor = first.get("node_id") or next((i for i in g.nodes if g.nodes[i].key == f.node_key), None)
    if anchor is None:
        return None
    node = None
    for parent_id in [anchor, *g.path_to_root(anchor)[:-1][::-1]]:
        try:
            node, _ = await concept_growth.propose(
                db,
                course,
                title=skill.title.strip()[:120],
                description=skill.description.strip()[:600] or skill.title,
                parent=g.nodes[parent_id].key,
                reason=skill.reason.strip()[:300] or "Needed for this step.",
                typical_mistake=skill.typical_mistake.strip()[:300],
            )
            break
        except (LookupError, ValueError):
            continue
    if node is None:  # no course node can take it: the course's Foundations root
        try:
            node, _ = await concept_growth.propose(
                db,
                course,
                title=skill.title.strip()[:120],
                description=skill.description.strip()[:600] or skill.title,
                parent=concept_growth.FOUNDATIONS_PARENT,
                reason=skill.reason.strip()[:300] or "Needed for this step.",
                typical_mistake=skill.typical_mistake.strip()[:300],
            )
        except (LookupError, ValueError):
            log.info("upload: no place on the map for the skill %r", skill.title)
            return None
    full = await graph(db, course.id)
    path = [(i, full.nodes[i].title, full.nodes[i].kind) for i in full.path_to_root(node.id)]
    return node.id, path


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
        await set_state(db, course.id, user_id, node.id, "mastered", source=PROOF, text=answer)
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


async def node_detail(
    db: AsyncSession, course: Course, user_id: int, node: ConceptNode, *, staff: bool = False
) -> dict:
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
    item["explanation"] = await explain_node(db, course, node)
    item["evidence"] = await node_evidence(db, course, user_id, node)
    row = (await _states(db, course.id, user_id)).get(node.id)
    item["self_rating"] = row.self_rating if row else None
    item["proven"] = proven(row)
    item["status"] = node.status
    if staff:
        from app.services import node_coverage, slide_style

        item["cohort"] = await cohort_detail(db, course.id, g, node)
        item["coverage"] = await node_coverage.cached(db, course, node)
        item["node_materials"] = await node_materials(db, course.id, node.id)
        item["style"] = await slide_style.current(db, course)
    return item


async def node_materials(db: AsyncSession, course_id: int, node_id: int) -> list[dict]:
    """Materials the teaching assistant made for this node (the node is recorded in the material's content)."""
    from app.models import Material

    rows = (
        await db.scalars(
            select(Material).where(Material.course_id == course_id, Material.kind == "slides").order_by(Material.id)
        )
    ).all()
    return [
        {"id": m.id, "title": m.title, "status": m.status, "slides": len(m.content.get("slides", []))}
        for m in rows
        if (m.content or {}).get("node_id") == node_id
    ]


async def cohort_detail(db: AsyncSession, course_id: int, g: Graph, node: ConceptNode) -> dict:
    """Staff view of one node: class numbers, where the gaps came from, anonymous examples, the proposal."""
    klass = await cohort(db, course_id)
    out = cohort_node(g, klass, node.id)
    out["students"] = len(klass["students"])
    rows = (
        await db.scalars(select(ConceptState).where(ConceptState.node_id == node.id, ConceptState.state == "gap"))
    ).all()
    examples, sources = [], {}
    for r in rows:
        if r.user_id not in klass["students"] or not r.evidence:
            continue
        e = r.evidence[-1]  # one example per student, never a name
        src = e.get("source", "")
        sources[src] = sources.get(src, 0) + 1
        if e.get("text"):
            examples.append({"source": src, "text": e["text"], "at": e.get("at")})
    out["sources"] = sources
    # privacy in small groups: with fewer than 3 affected students an example could point to a person
    from app.services.node_coverage import MIN_GROUP

    show = len(examples) >= MIN_GROUP
    out["examples"] = sorted(examples, key=lambda e: e.get("at") or "", reverse=True)[:6] if show else []
    out["examples_hidden"] = 0 < len(examples) < MIN_GROUP
    # the weakest building blocks below: where to start in the lecture
    below = [(cohort_node(g, klass, d)["students_with_gap"], g.nodes[d]) for d in g.descendants(node.id)]
    out["hotspots"] = [
        {"id": n.id, "title": n.title, "students_with_gap": k} for k, n in sorted(below, key=lambda x: -x[0])[:4] if k
    ]
    edge = None
    if node.status == "proposed" or not node.approved:
        edge = await db.scalar(select(ConceptEdge).where(ConceptEdge.child_id == node.id))
    out["proposal"] = (
        {
            "reason": edge.reason if edge else "",
            "evidence_count": node.evidence_count,
            "typical_mistake": (node.misconceptions or [{}])[0].get("label", ""),
            "source": node.source,
        }
        if node.status == "proposed"
        else None
    )
    out["draft"] = node.status == "confirmed" and not node.approved
    return out


# --- side panel: explanation, evidence, self-assessment ----------------------------------------

RATINGS = ("not_yet", "partly", "got_it")


class NodeExplanation(BaseModel):
    text: str = Field(description="3-5 short sentences, at most 90 words, in English, using the course's own notation")
    used: list[int] = Field(default_factory=list, description="Numbers of the passages you relied on, e.g. [1, 3]")


async def explain_node(db: AsyncSession, course: Course, node: ConceptNode) -> dict:
    """A short explanation from the course material, generated once per node and cached on it."""
    if node.explanation.get("text"):
        return node.explanation
    from app.services.rag_service import retrieve

    hits = [
        h
        for h in await retrieve(db, course.id, f"{node.title} {node.description}", k=5, kinds=["slides", "script"])
        if not h.is_overview
    ][:3]
    sources = await ref_sources(db, course.id, node.refs)
    out = None
    if llm.enabled():
        passages = "\n\n".join(f"[{i}] {h.label}: {h.text[:900]}" for i, h in enumerate(hits, start=1))
        mistakes = "; ".join(m["label"] for m in node.misconceptions)
        out = await llm.structured(
            "You explain one skill of a university course to a student. Use ONLY the given course passages and the "
            "node description; keep the lecture's notation. Explain what it is, why it holds and how it is used in "
            "the exam, in 3-5 short sentences (max 90 words). Mention the typical mistake if one is given. No "
            "headings, no lists. If the passages do not cover it, explain from the description only and do not "
            "invent sources. "
            "Never mention the passages, the description or these instructions in the text.",
            f"SKILL: {node.title}\nDESCRIPTION: {node.description}\nTYPICAL MISTAKES: {mistakes or '-'}\n\n"
            f"COURSE PASSAGES:\n{passages or '(none)'}",
            NodeExplanation,
            effort="low",
            max_tokens=1500,
        )
    if out is not None:
        used = [hits[i - 1] for i in out.used if 1 <= i <= len(hits)]
        text, engine = out.text, "llm"
    else:
        used = hits[:1]
        first = next((ln.strip(" -•") for h in used for ln in h.text.splitlines()[1:] if len(ln.strip()) > 20), "")
        text = " ".join(x for x in (node.description, first) if x) or node.title
        engine = "offline"
    for h in used:
        if all((s["document_id"], s["page"]) != (h.document_id, h.page) for s in sources):
            sources.append({"document_id": h.document_id, "page": h.page, "label": h.label})
    node.explanation = {  # merged: the node also caches its coverage check here
        **(node.explanation or {}),
        "text": text,
        "sources": sources[:4],
        "engine": engine,
        "at": datetime.now(UTC).isoformat(),
    }
    await db.commit()
    return node.explanation


async def node_evidence(db: AsyncSession, course: Course, user_id: int, node: ConceptNode) -> list[dict]:
    """Why the agent believes this is missing: the uploaded step it came from, plus tutor-chat observations."""
    from app.models import StudentProblem

    out: list[dict] = []
    rows = (
        await db.scalars(
            select(Diagnosis)
            .where(Diagnosis.user_id == user_id, Diagnosis.course_id == course.id)
            .order_by(Diagnosis.id.desc())
            .limit(40)
        )
    ).all()
    for d in rows:
        f = next((x for x in d.findings if x.get("node_id") == node.id and x.get("verdict") == "wrong"), None)
        if f is None:
            continue
        task = await db.get(ExamTask, d.task_id)
        step = f.get("step") or 0
        out.append(
            {
                "source": "upload",
                "task_id": d.task_id,
                "task": task.number if task else None,
                "step": step,
                "step_text": d.steps[step - 1] if 0 < step <= len(d.steps) else "",
                "explanation": f.get("explanation", ""),
                "error_type": f.get("error_type"),
                "confidence": f.get("confidence"),
                "at": d.created_at.isoformat() if d.created_at else None,
            }
        )
        break  # the latest upload is the one that counts
    # what the analysing agent filed from the tutor chat or a step-by-step analysis (newest first)
    state = await db.scalar(
        select(ConceptState).where(ConceptState.user_id == user_id, ConceptState.node_id == node.id)
    )
    seen = set()
    for e in reversed(state.evidence if state and state.state == "gap" else []):
        if e.get("source") in ("tutor chat", "study pal", "error analysis") and e.get("text") and e["text"] not in seen:
            seen.add(e["text"])
            out.append(
                {"source": e["source"], "text": e["text"], "at": e.get("at"), "confirmed": e.get("confirmed", False)}
            )
    problems = (
        await db.scalars(
            select(StudentProblem).where(
                StudentProblem.user_id == user_id,
                StudentProblem.course_id == course.id,
                StudentProblem.topic == node.title,
                StudentProblem.status == "open",
            )
        )
    ).all()
    for p in problems:
        for e in p.evidence[-2:]:
            if e.get("source") != "exam upload" and e.get("text") not in seen:
                out.append({"source": e.get("source", "tutor"), "text": e.get("text", ""), "at": e.get("at")})
    return out


def proven(row: ConceptState | None) -> bool:
    """Mastered through a right check answer or an analysed upload, not only by the student's own estimate."""
    last = row.evidence[-1].get("source") if row and row.evidence else None
    return bool(row and row.state == "mastered" and last in (PROOF, "exam upload"))


async def rate_node(db: AsyncSession, course: Course, user_id: int, node: ConceptNode, rating: str) -> dict:
    """The student's estimate sets the node's state (No idea: gap, Partly: partly, Got it: mastered).

    "Got it" also marks every node below it; the other two ratings only touch the node itself.
    """
    if rating not in RATINGS:
        raise ValueError(f"rating must be one of {', '.join(RATINGS)}")
    row = await set_state(
        db, course.id, user_id, node.id, RATING_STATE[rating], source="self-assessment", text=rating
    )
    row.self_rating = rating
    row.self_rated_at = datetime.now(UTC)
    g = await graph(db, course.id)
    below: list[int] = []
    if rating == "got_it":
        # "Got it" on a level covers everything it builds on: a foundation takes its skills along, a concept its
        # foundations and skills, an exam topic its whole branch. What is already proven keeps its proof.
        from app.services.concept_growth import hide_from  # nodes this student cannot see stay untouched

        hidden = await hide_from(db, g, user_id, staff=False)
        hidden |= {i for i, n in g.nodes.items() if n.status == "confirmed" and not n.approved}
        states = await _states(db, course.id, user_id)
        for child in sorted(g.descendants(node.id) - hidden):
            if proven(states.get(child)):
                continue
            sub = await set_state(
                db, course.id, user_id, child, "mastered", source="self-assessment", text=f"got_it with {node.title}"
            )
            sub.self_rating = rating
            sub.self_rated_at = row.self_rated_at
            below.append(child)
    await db.commit()
    own = {k: v.state for k, v in (await _states(db, course.id, user_id)).items()}
    return {
        "self_rating": rating,
        "state": derived_state(g, own, node.id),
        "proven": proven(row),
        "also": below,  # nodes below that were marked along
    }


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
        score = (
            3 * _overlap(node_words, title)
            + _overlap(node_words, goal)
            + _ref_score(n.refs or [], lecture, cluster.page)
        )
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
