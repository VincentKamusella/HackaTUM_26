"""From the knowledge base to the base map, and the lecturer's edits on it.

The lecturer's flow:
1. upload everything into the knowledge base and, optionally, describe what else belongs to the course
   ("also the content of Baehr/Kabelac, Thermodynamik, chapters 1-4");
2. `collect()` reads the knowledge base (headings of slides and scripts, tasks of old exams),
   `research()` lets the research agent outline the extra sources;
3. the map is built (`cm.build_spec` for a first map, `additions()` when a map exists) and merged in as a
   DRAFT: new nodes are `approved = False`, visible to staff only. The published map and every student's
   state stay untouched;
4. the lecturer edits (`update_node`, `add_node`, `delete_node`), then publishes (`/concept-map/approve`)
   or discards the draft. The published map is the default for every student.

The research step has no web access yet: the model outlines a named source from what it knows and says so
when it does not know it. Without a model the draft is an outline from the slide headings.
"""

import asyncio
import logging
import re
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, ConceptEdge, ConceptLink, ConceptNode, Course, Document, ExamTask
from app.services import concept_growth, llm
from app.services import concept_map as cm
from app.services.embedding_service import normalize

log = logging.getLogger(__name__)

JOBS: dict[int, dict] = {}  # course id -> state of the last build (in memory: one backend process)
SKIP_HEADINGS = re.compile(
    r"^(agenda|outline|overview|summary|recap|questions\??|thank you|references|contents)$", re.I
)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", normalize(text)).strip("_")[:60] or "node"


# --- 1. the knowledge base -----------------------------------------------------------------------------------


async def collect(db: AsyncSession, course: Course) -> tuple[cm.ResearchBundle | None, dict]:
    """Everything the lecturer marked as part of the knowledge base, condensed for the map builder."""
    docs = (
        await db.scalars(
            select(Document)
            .where(Document.course_id == course.id, Document.status == "ready", Document.in_knowledge_base.is_(True))
            .order_by(Document.lecture_number.nulls_last(), Document.id)
        )
    ).all()
    topics, used = [], []
    for d in docs:
        if d.kind not in ("slides", "script", "recording", "other"):
            continue
        rows = (
            await db.execute(
                select(Chunk.page, Chunk.heading)
                .where(Chunk.document_id == d.id)
                .order_by(Chunk.page, Chunk.chunk_index)
            )
        ).all()
        seen, lines = set(), []
        for page, heading in rows:
            h = (heading or "").strip()
            if len(h) < 3 or h.lower() in seen or SKIP_HEADINGS.match(h):
                continue
            seen.add(h.lower())
            ref = f"Lecture {d.lecture_number}, slide {page}" if d.lecture_number else f"{d.title}, page {page}"
            lines.append((h, ref))
        if not lines:
            continue
        used.append({"id": d.id, "title": d.title, "kind": d.kind, "headings": len(lines)})
        topics.append(
            cm.ResearchTopic(
                title=d.title,
                summary="; ".join(f"{h} ({ref})" for h, ref in lines[:40])[:2400],
                sources=[cm.ResearchSource(type="slide" if d.kind == "slides" else "script", ref=d.title)],
            )
        )
    tasks = (await db.scalars(select(ExamTask).where(ExamTask.course_id == course.id).order_by(ExamTask.number))).all()
    questions = [
        {
            "task": t.number,
            "part": p.get("label", ""),
            "text": f"{t.title}. {p.get('text', '')}"[:500],
            "solution": (p.get("solution") or "")[:500],
        }
        for t in tasks
        for p in t.parts
    ]
    stats = {"documents": used, "exam_tasks": len(tasks), "exam_parts": len(questions)}
    if not topics:
        return None, stats
    return cm.ResearchBundle(course=f"{course.code} {course.title}", topics=topics, exam_questions=questions), stats


# --- 2. the research agent on the lecturer's extra wishes ----------------------------------------------------


class ExtraKnowledge(BaseModel):
    known: bool = Field(description="False if you do not know the named sources well enough to outline them")
    note: str = Field(default="", description="What you covered and what you could not, two sentences")
    topics: list[cm.ResearchTopic] = Field(default_factory=list)


RESEARCH_SYSTEM = (
    "You are the research agent of a university course. The lecturer describes further knowledge that should be "
    "part of the course, for example a textbook or prerequisites from school. You cannot browse here: outline, "
    "from what you reliably know, the content that matters for THIS course as topics (title, a 2-4 sentence "
    "summary with the central definitions and formulas, sources = [{type: 'book' or 'web', ref: the source's "
    "name}]). Stay within what the lecturer asked for. If you do not know a named source well enough, set "
    "known=false and say so in note. Never invent chapter or page numbers."
)


async def research(course: Course, instructions: str, bundle: cm.ResearchBundle | None) -> ExtraKnowledge | None:
    if not instructions.strip() or not llm.enabled():
        return None
    have = "\n".join(f"- {t.title}" for t in (bundle.topics if bundle else [])) or "(nothing uploaded)"
    return await llm.structured(
        RESEARCH_SYSTEM,
        f"COURSE: {course.code} {course.title}\nALREADY IN THE KNOWLEDGE BASE:\n{have}\n\n"
        f"THE LECTURER ALSO WANTS:\n{instructions[:3000]}",
        ExtraKnowledge,
        role="research",
        effort="medium",
        max_tokens=6000,
    )


# --- 3. building ---------------------------------------------------------------------------------------------


class Additions(BaseModel):
    nodes: list[cm.NodeSpec] = Field(default_factory=list, description="Only nodes the map does not have yet")
    edges: list[list[str]] = Field(
        default_factory=list, description="[parent, child] with keys of new or existing nodes: parent requires child"
    )
    links: list[cm.LinkSpec] = Field(default_factory=list)
    note: str = Field(default="", description="One or two sentences on what you added and why")


ADD_SYSTEM = (
    "You extend the prerequisite map of a university course (exam topics -> concepts -> atomic skills; an edge "
    "[parent, child] means the parent requires the child). You get the EXISTING MAP and NEW MATERIAL. Return only "
    "what is missing: new nodes (snake_case keys that do not exist yet) and edges that connect each new node to "
    "an existing or new parent. Never repeat an existing node; reuse its key in edges instead. Kinds: 'topic' "
    "for a whole new exam topic, 'concept' in between, 'atom' for one checkable skill (atoms have no children, "
    "get a short check question with a model answer and 1-2 typical misconceptions). Include the basic "
    f"mathematical skills the new material needs if they are missing. At most {cm.MAX_DEPTH} levels. If the map "
    "already covers the material, return empty lists and say so in note."
)


async def additions(
    db: AsyncSession, course: Course, bundle: cm.ResearchBundle | None, extra: ExtraKnowledge | None, instructions: str
) -> Additions | None:
    g = await cm.graph(db, course.id)
    nodes = {i: n for i, n in g.nodes.items() if n.status in ("confirmed", "proposed")}
    lines = "\n".join(
        f"{n.key} | {n.kind} | {n.title} | under: "
        + (", ".join(g.nodes[p].key for p in g.parents[i] if p in nodes) or "-")
        for i, n in nodes.items()
    )
    material = []
    if extra and extra.topics:
        material.append(
            "FROM THE RESEARCH AGENT (the lecturer's extra sources):\n"
            + "\n".join(f"- {t.title}: {t.summary} [{', '.join(s.ref for s in t.sources)}]" for t in extra.topics)
        )
    if bundle:
        material.append("FROM THE KNOWLEDGE BASE:\n" + "\n".join(f"- {t.title}: {t.summary}" for t in bundle.topics))
    prompt = (
        f"COURSE: {course.code} {course.title}\n\nEXISTING MAP (key | kind | title | under):\n{lines}\n\n"
        + (f"THE LECTURER ASKED FOR: {instructions[:2000]}\n\n" if instructions.strip() else "")
        + "NEW MATERIAL:\n"
        + "\n\n".join(material)
    )
    for attempt in range(2):  # None when the model's map fails validation (e.g. a key with a capital letter)
        out = await llm.structured(ADD_SYSTEM, prompt, Additions, role="analyst", effort="medium", max_tokens=16000)
        if out is not None:
            return out
        log.warning("map additions unavailable or invalid (attempt %s)", attempt + 1)
    return None


def outline(bundle: cm.ResearchBundle) -> Additions:
    """No model: one topic per document, one concept per slide heading. A starting point to edit."""
    nodes, edges, keys = [], [], set()

    def key_for(text: str) -> str:
        base, k, i = _slug(text), _slug(text), 2
        while k in keys or len(k) < 2:
            k, i = f"{base}_{i}", i + 1
        keys.add(k)
        return k

    for t in bundle.topics:
        title = re.sub(r"^(lecture|vorlesung)\s*\d+\s*[:–-]\s*", "", t.title, flags=re.I).strip() or t.title
        tk = key_for(title)
        nodes.append(cm.NodeSpec(key=tk, title=title[:200], kind="topic", description=f"From {t.title}."))
        for part in t.summary.split("; "):
            m = re.match(r"^(.*) \((.*)\)$", part)
            heading, ref = (m.group(1), m.group(2)) if m else (part, "")
            if len(heading) < 3 or normalize(heading) == normalize(title):
                continue
            ck = key_for(heading)
            nodes.append(cm.NodeSpec(key=ck, title=heading[:200], kind="concept", refs=[ref] if ref else []))
            edges.append([tk, ck])
    return Additions(nodes=nodes, edges=edges, note="Outline from the slide headings (no model available).")


def _longest(children: dict[int, set[int]], start: int, seen: frozenset = frozenset()) -> int:
    if start in seen:
        return 99  # cycle
    return 1 + max((_longest(children, c, seen | {start}) for c in children.get(start, ())), default=0)


async def merge(
    db: AsyncSession,
    course: Course,
    nodes: list[cm.NodeSpec],
    edges: list[list[str]],
    links: list[cm.LinkSpec],
    *,
    source: str = "research",
) -> dict:
    """Add what is new as draft nodes; existing nodes (same key or near-duplicate title) are reused untouched."""
    g = await cm.graph(db, course.id)
    live = {i: n for i, n in g.nodes.items() if n.status in ("confirmed", "proposed")}
    ids = {n.key: i for i, n in live.items()}
    order = max((n.order for n in g.nodes.values()), default=0)
    taken = {n.key for n in g.nodes.values()}
    created: dict[int, ConceptNode] = {}
    reused = 0
    for spec in nodes:
        if spec.key in ids:
            reused += 1
            continue
        match, score = concept_growth.best_match(g, spec.title, spec.description) if live else (None, 0.0)
        if match and (
            score >= concept_growth.DUPLICATE
            or concept_growth._title_sim(spec.title, match.title) >= concept_growth.TITLE_DUPLICATE
        ):
            ids[spec.key] = match.id
            reused += 1
            continue
        key, i = spec.key, 2
        while key in taken:
            key, i = f"{spec.key[:70]}_{i}", i + 1
        taken.add(key)
        order += 1
        row = ConceptNode(
            course_id=course.id,
            key=key,
            title=spec.title,
            description=spec.description,
            kind=spec.kind,
            order=order,
            refs=spec.refs,
            misconceptions=[m.model_dump() for m in spec.misconceptions],
            check=spec.check.model_dump() if spec.check else {},
            source=source,
            approved=False,
            status="confirmed",
        )
        db.add(row)
        await db.flush()
        ids[spec.key] = row.id
        created[row.id] = row
    kinds = {i: n.kind for i, n in live.items()} | {i: n.kind for i, n in created.items()}
    children: dict[int, set[int]] = {i: set(g.children.get(i, ())) for i in kinds}
    added_edges = 0
    for edge in edges:
        if len(edge) != 2 or edge[0] not in ids or edge[1] not in ids:
            continue
        p, c = ids[edge[0]], ids[edge[1]]
        if p == c or c in children[p] or kinds[p] == "atom" or (p not in created and c not in created):
            continue  # the draft only attaches new nodes; it never rewires the published map
        children[p].add(c)
        roots = [i for i in kinds if not any(i in cs for cs in children.values())]
        if not roots or max(_longest(children, r) for r in roots) > cm.MAX_DEPTH:
            children[p].discard(c)  # would close a cycle or make the map too deep
            continue
        db.add(ConceptEdge(course_id=course.id, parent_id=p, child_id=c, reason=""))
        added_edges += 1
    # a new concept or atom nobody requires would float around as a fake topic
    has_parent = {c for cs in children.values() for c in cs}
    skipped = 0
    for i, row in list(created.items()):
        if row.kind != "topic" and i not in has_parent:
            await db.execute(delete(ConceptEdge).where(ConceptEdge.parent_id == i))
            await db.delete(row)
            del created[i]
            skipped += 1
    have = {
        (ln.task_number, ln.part_label, ln.node_id)
        for ln in (await db.scalars(select(ConceptLink).where(ConceptLink.course_id == course.id))).all()
    }
    for link in links:
        for key in link.nodes:
            nid = ids.get(key)
            if nid and (nid in created or nid in live) and (link.task, link.part, nid) not in have:
                have.add((link.task, link.part, nid))
                db.add(
                    ConceptLink(
                        course_id=course.id, task_number=link.task, part_label=link.part, node_id=nid, slips=link.slips
                    )
                )
    await db.commit()
    return {"added": len(created), "reused": reused, "edges": added_edges, "skipped": skipped}


async def run(db: AsyncSession, course: Course, instructions: str, job: dict | None = None) -> dict:
    """The whole build. Returns {added, reused, notes, engine}; raises RuntimeError when nothing can be built."""
    job = job if job is not None else {}
    notes: list[str] = []
    job["step"] = "Reading the knowledge base"
    bundle, stats = await collect(db, course)
    job["knowledge_base"] = stats
    extra = None
    if instructions.strip():
        if llm.enabled():
            job["step"] = "Research agent: looking into what you described"
            extra = await research(course, instructions, bundle)
            if extra is None:
                notes.append("The research agent did not answer; the draft uses the knowledge base only.")
            else:
                if extra.note:
                    notes.append(f"Research agent: {extra.note}")
                if not extra.known:
                    notes.append("The research agent does not know the named source well enough. Upload it instead.")
                notes.append("Extra sources come from the model's knowledge, not from a file or the web. Check them.")
        else:
            notes.append("Your description was not used: researching extra sources needs a model.")
    if bundle is None and not (extra and extra.topics):
        raise RuntimeError("The knowledge base has no readable slides or scripts yet. Upload material first.")
    has_map = bool(
        await db.scalar(
            select(ConceptNode.id).where(ConceptNode.course_id == course.id, ConceptNode.status == "confirmed").limit(1)
        )
    )
    job["step"] = "Building the draft map"
    engine = "llm"
    if not llm.enabled():
        add, engine = outline(bundle), "offline"
    elif has_map:
        add = await additions(db, course, bundle, extra, instructions)
    else:
        full = bundle or cm.ResearchBundle(course=course.title, topics=extra.topics)
        if bundle and extra:
            full = bundle.model_copy(update={"topics": [*bundle.topics, *extra.topics]})
        spec = await cm.build_spec(full)
        add = Additions(nodes=spec.nodes, edges=spec.edges, links=spec.links) if spec else None
    if add is None:
        raise RuntimeError("The model did not return a valid map. Try again.")
    if add.note:
        notes.append(add.note)
    result = await merge(db, course, add.nodes, add.edges, add.links)
    return {**result, "notes": notes, "engine": engine, "knowledge_base": stats}


def status(course_id: int) -> dict:
    return JOBS.get(course_id, {"status": "idle"})


async def start(db: AsyncSession, course: Course, instructions: str) -> dict:
    """Offline the build is instant and runs inline; with a model it runs in the background (poll `status`)."""
    if JOBS.get(course.id, {}).get("status") == "running":
        return JOBS[course.id]
    job = {
        "status": "running",
        "step": "Starting",
        "instructions": instructions,
        "started": datetime.now(UTC).isoformat(),
    }
    JOBS[course.id] = job

    async def work(session: AsyncSession, c: Course) -> None:
        try:
            job.update(await run(session, c, instructions, job), status="done", step="Done")
        except RuntimeError as exc:
            await session.rollback()
            job.update(status="failed", step=str(exc))
        except Exception:
            log.exception("map build failed")
            await session.rollback()
            job.update(status="failed", step="The build failed. See the backend log.")

    if not llm.enabled():
        await work(db, course)
        return job
    course_id = course.id

    async def background() -> None:
        from app.database.connection import SessionLocal

        async with SessionLocal() as session:
            await work(session, await session.get(Course, course_id))

    asyncio.get_running_loop().create_task(background())
    return job


async def discard_drafts(db: AsyncSession, course_id: int) -> int:
    rows = (
        await db.scalars(
            select(ConceptNode).where(
                ConceptNode.course_id == course_id, ConceptNode.approved.is_(False), ConceptNode.status == "confirmed"
            )
        )
    ).all()
    for r in rows:
        await db.delete(r)
    await db.commit()
    return len(rows)


# --- 4. the lecturer's edits ---------------------------------------------------------------------------------


async def update_node(
    db: AsyncSession, node: ConceptNode, *, title: str | None, description: str | None
) -> ConceptNode:
    if title is not None:
        node.title = title.strip()[:200]
    if description is not None:
        node.description = description.strip()
    node.explanation = {}  # the cached explanation was written for the old text
    await db.commit()
    return node


async def add_node(
    db: AsyncSession, course: Course, *, title: str, description: str, kind: str, parent_id: int | None
) -> ConceptNode:
    g = await cm.graph(db, course.id)
    parent = g.nodes.get(parent_id) if parent_id else None
    if kind == "topic":
        parent = None
    elif parent is None or parent.status not in ("confirmed", "proposed"):
        raise ValueError("a concept or skill needs a parent node")
    elif parent.kind == "atom":
        raise ValueError("an atomic skill cannot have building blocks; add it one level up")
    elif len(g.path_to_root(parent.id)) >= cm.MAX_DEPTH:
        raise ValueError("the map is already at its maximum depth here")
    taken = {n.key for n in g.nodes.values()}
    key, i = _slug(title), 2
    while key in taken or len(key) < 2:
        key, i = f"{_slug(title)}_{i}", i + 1
    node = ConceptNode(
        course_id=course.id,
        key=key,
        title=title.strip()[:200],
        description=description.strip(),
        kind=kind,
        order=max((n.order for n in g.nodes.values()), default=0) + 1,
        refs=[],
        misconceptions=[],
        check={},
        source="lecturer",
        approved=True,
        status="confirmed",
    )
    db.add(node)
    await db.flush()
    if parent is not None:
        db.add(ConceptEdge(course_id=course.id, parent_id=parent.id, child_id=node.id, reason="added by the lecturer"))
    await db.commit()
    return node


async def delete_node(db: AsyncSession, course: Course, node: ConceptNode) -> dict:
    """Remove a node. Building blocks that only hung below it move up to its parents."""
    g = await cm.graph(db, course.id)
    orphans = [c for c in g.children[node.id] if g.parents[c] == [node.id]]
    parents = g.parents[node.id]
    if orphans and not parents:
        raise ValueError("this topic still has building blocks; delete or move them first")
    for c in orphans:
        for p in parents:
            if c not in g.children[p]:
                db.add(ConceptEdge(course_id=course.id, parent_id=p, child_id=c, reason=""))
    await db.delete(node)
    await db.commit()
    return {"deleted": node.id, "moved": len(orphans)}
