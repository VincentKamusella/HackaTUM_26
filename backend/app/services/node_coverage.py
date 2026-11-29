"""Does the lecturer's material already explain a knowledge-map node? (staff side panel of the map)

"Mentioned" is not "explained": every candidate passage from the knowledge base is judged as
- direct:     it explains this skill (what is needed to resolve the students' problem is there),
- brief:      it mentions it, but does not explain the step students get stuck on,
- related:    a nearby topic, not an explanation of this skill,
- irrelevant: a false match (dropped).
The overall verdict is covered | partly | not_covered | uncertain. Each shown passage keeps its exact location
(document, page or slide) and a verbatim excerpt; for PDFs the excerpt is also located on the page image.

Runs only when the lecturer asks (a button), is cached on the node and marked stale when the knowledge base
changes. Student examples go into the search only from MIN_GROUP affected students on (privacy).
"""

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import pymupdf
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, ConceptNode, ConceptState, Course, Document
from app.services import llm
from app.services.embedding_service import tokenize
from app.services.rag_service import Hit, retrieve

MIN_GROUP = 3  # anonymised student examples are shown and used only from this many affected students on
LEVELS = ("direct", "brief", "related")  # shown, strongest first


class Passage(BaseModel):
    ref: str = Field(description="The passage's label, e.g. P2")
    level: Literal["direct", "brief", "related", "irrelevant"]
    excerpt: str = Field(description="The decisive sentence(s), copied verbatim from the passage, at most 300 chars")
    why: str = Field(description="One sentence: what this passage does and does not explain")


class Coverage(BaseModel):
    overall: Literal["covered", "partly", "not_covered", "uncertain"]
    summary: str = Field(description="One or two sentences for the lecturer")
    missing: str = Field(description="What the material does not explain yet, in one sentence; empty if covered")
    passages: list[Passage]


SYSTEM = (
    "You help a lecturer check their own course material. For one skill on the course's knowledge map, where "
    "students get stuck, judge each numbered passage of the material: direct = it explains the skill and the "
    "point students get wrong; brief = it mentions it but does not explain that point; related = a nearby topic, "
    "no explanation of this skill; irrelevant = a false match. Be strict: a formula or a heading alone is at most "
    "brief. excerpt: the decisive sentence(s) copied verbatim from the passage. overall: covered if at least one "
    "passage is direct and addresses the typical mistake; partly if it is only mentioned or explained without the "
    "point students get wrong; not_covered if nothing relevant; uncertain if you cannot tell. Answer in English."
)


async def kb_signature(db: AsyncSession, course_id: int) -> str:
    """Changes whenever documents enter or leave the knowledge base or are re-ingested."""
    row = (
        await db.execute(
            select(func.count(Chunk.id), func.max(Chunk.id), func.count(func.distinct(Chunk.document_id)))
            .join(Document, Document.id == Chunk.document_id)
            .where(Chunk.course_id == course_id, Document.in_knowledge_base.is_(True), Document.status == "ready")
        )
    ).one()
    return hashlib.sha1(":".join(map(str, row)).encode()).hexdigest()[:12]


async def affected_students(db: AsyncSession, node: ConceptNode) -> int:
    return await db.scalar(
        select(func.count(ConceptState.id)).where(ConceptState.node_id == node.id, ConceptState.state == "gap")
    ) or 0


async def student_examples(db: AsyncSession, node: ConceptNode) -> list[str]:
    """Anonymised examples (the last evidence of each affected student), only from MIN_GROUP students on."""
    rows = (
        await db.scalars(select(ConceptState).where(ConceptState.node_id == node.id, ConceptState.state == "gap"))
    ).all()
    if len(rows) < MIN_GROUP:
        return []
    return [r.evidence[-1]["text"] for r in rows if r.evidence and r.evidence[-1].get("text")][:6]


async def _candidates(db: AsyncSession, course: Course, node: ConceptNode, examples: list[str]) -> list[Hit]:
    """The node's own linked pages first, then the best matches for skill + typical mistake + examples."""
    from app.services.concept_map import ref_sources  # node refs are text such as "Lecture 5, slide 9"

    hits: list[Hit] = []
    for ref in await ref_sources(db, course.id, node.refs or []):
        if ref.get("document_id") and ref.get("page"):
            rows = (
                await db.execute(
                    select(Chunk, Document)
                    .join(Document, Document.id == Chunk.document_id)
                    .where(
                        Chunk.document_id == ref["document_id"],
                        Chunk.page == ref["page"],
                        Document.in_knowledge_base.is_(True),
                    )
                    .order_by(Chunk.chunk_index)
                    .limit(1)
                )
            ).all()
            hits += [
                Hit(c.id, d.id, d.title, d.kind, d.lecture_number, c.page, c.heading, c.text, 1.0, d.is_homework)
                for c, d in rows
            ]
    mistakes = " ".join(m.get("label", "") for m in node.misconceptions or [])
    query = " ".join([node.title, node.description or "", mistakes, *examples[:3]])
    for h in await retrieve(db, course.id, query, k=8):
        if not h.is_overview and all(x.chunk_id != h.chunk_id for x in hits):
            hits.append(h)
    return hits[:8]


def _verbatim(excerpt: str, text: str) -> str:
    """The excerpt if it really appears in the passage, else the passage's best matching sentence."""
    norm = lambda s: " ".join(s.split()).lower()  # noqa: E731
    if excerpt and norm(excerpt) in norm(text):
        return excerpt.strip()[:300]
    words = set(tokenize(excerpt))
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", text) if len(s.strip()) > 12]
    best = max(sentences, key=lambda s: len(words & set(tokenize(s))), default=text[:200])
    return best[:300]


def _highlight(path: str, page: int, excerpt: str) -> list[list[float]]:
    """Boxes of the excerpt on a PDF page, as fractions of the page size (for an overlay on the page image)."""
    if not path.lower().endswith(".pdf") or not Path(path).exists():
        return []
    try:
        with pymupdf.open(path) as doc:
            p = doc[page - 1]
            w, h = p.rect.width, p.rect.height
            words = excerpt.split()
            rects = p.search_for(" ".join(words[:8])) or p.search_for(" ".join(words[:4]))
            return [[round(r.x0 / w, 4), round(r.y0 / h, 4), round(r.x1 / w, 4), round(r.y1 / h, 4)] for r in rects][:4]
    except (RuntimeError, ValueError, IndexError):
        return []


def _offline(node: ConceptNode, hits: list[Hit]) -> Coverage:
    """Lexical fallback: how many of the skill's terms (and of its typical mistake) a passage contains."""
    terms = {t for t in tokenize(f"{node.title} {node.description or ''}") if len(t) >= 4}
    mistake = {t for m in node.misconceptions or [] for t in tokenize(m.get("label", "")) if len(t) >= 4}
    passages = []
    for i, h in enumerate(hits, 1):
        words = set(tokenize(f"{h.heading} {h.text}"))
        share = len(terms & words) / len(terms) if terms else 0
        level = "direct" if share >= 0.6 and (not mistake or mistake & words) else "brief" if share >= 0.35 else (
            "related" if share > 0 else "irrelevant"
        )
        excerpt = _verbatim(" ".join(sorted(terms)), h.text)
        passages.append(Passage(ref=f"P{i}", level=level, excerpt=excerpt, why="Matched by the skill's terms."))
    levels = {p.level for p in passages}
    overall = "covered" if "direct" in levels else "partly" if "brief" in levels else "not_covered"
    return Coverage(
        overall=overall,
        summary="Estimated from matching terms (no model available); open the passages to judge yourself.",
        missing="",
        passages=passages,
    )


async def check(db: AsyncSession, course: Course, node: ConceptNode) -> dict:
    """Judge the material for this node, store the result on the node and return it."""
    examples = await student_examples(db, node)
    hits = await _candidates(db, course, node, examples)
    result = None
    if llm.enabled() and hits:
        passages = "\n\n".join(f"[P{i}] ({h.label} – {h.heading})\n{h.text[:1400]}" for i, h in enumerate(hits, 1))
        mistakes = "; ".join(m.get("label", "") for m in node.misconceptions or []) or "-"
        result = await llm.structured(
            SYSTEM,
            f"SKILL: {node.title}\nDESCRIPTION: {node.description or '-'}\nTYPICAL MISTAKE: {mistakes}\n"
            + ("WHAT STUDENTS WROTE (anonymous):\n" + "\n".join(f"- {e[:200]}" for e in examples) + "\n" if examples
               else "")
            + f"\nPASSAGES FROM THE KNOWLEDGE BASE:\n{passages}",
            Coverage,
            role="assistant",
            effort="low",
            max_tokens=3000,
        )
    engine = "llm" if result else "offline"
    result = result or _offline(node, hits)
    by_ref = {f"P{i}": h for i, h in enumerate(hits, 1)}
    docs = {d.id: d for d in (await db.scalars(select(Document).where(Document.id.in_({h.document_id for h in hits}))))}
    shown = []
    for p in result.passages:
        h = by_ref.get(p.ref.strip("[] "))
        if h is None or p.level == "irrelevant":
            continue
        excerpt = _verbatim(p.excerpt, h.text)
        doc = docs.get(h.document_id)
        shown.append({
            "level": p.level,
            "label": h.label,
            "heading": h.heading,
            "document_id": h.document_id,
            "page": h.page,
            "excerpt": excerpt,
            "why": p.why,
            "highlight": _highlight(doc.path, h.page, excerpt) if doc else [],
            "renderable": bool(doc and doc.filename.lower().endswith(".pdf")),
        })
    shown.sort(key=lambda s: LEVELS.index(s["level"]))
    overall = result.overall
    if not hits:
        overall = "not_covered"
    elif overall == "covered" and not any(s["level"] == "direct" for s in shown):
        overall = "partly"  # never "covered" without a passage that explains it
    coverage = {
        "overall": overall,
        "summary": result.summary,
        "missing": result.missing,
        "passages": shown,
        "engine": engine,
        "checked_at": datetime.now(UTC).isoformat(),
        "kb": await kb_signature(db, course.id),
    }
    node.explanation = {**(node.explanation or {}), "coverage": coverage}
    await db.commit()
    return coverage


async def cached(db: AsyncSession, course: Course, node: ConceptNode) -> dict | None:
    """The stored result, marked stale when the knowledge base changed since."""
    coverage = (node.explanation or {}).get("coverage")
    if not coverage:
        return None
    return {**coverage, "stale": coverage.get("kb") != await kb_signature(db, course.id)}
