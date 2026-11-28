"""The whole course as context for the chatbot.

The tutor does not pre-filter questions with a keyword search any more. Every question goes to the model,
together with everything the lecturer put into the knowledge base, so the model itself knows what is part of
the course and what is not.

- `load()` returns every chunk of the knowledge base in reading order (lecture by lecture, page by page).
- If that fits the budget (`TUTOR_CONTEXT_CHARS`), all of it is given in full and every page is a citable
  source [S#].
- A larger course is given as a complete table of contents (every document, every page heading) plus the
  full text of the pages that matter most for the question; the model reads further pages with its tools.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Document
from app.services.rag_service import Hit

KIND_LABEL = {
    "slides": "lecture slides",
    "script": "script",
    "exercise": "exercise sheet",
    "exam": "old exam",
    "recording": "lecture recording",
    "other": "document",
}


async def load(db: AsyncSession, course_id: int) -> list[Hit]:
    """Every chunk of the course's knowledge base, in reading order."""
    rows = (
        await db.execute(
            select(Chunk, Document)
            .join(Document, Document.id == Chunk.document_id)
            .where(Chunk.course_id == course_id, Document.status == "ready", Document.in_knowledge_base.is_(True))
            .order_by(Document.lecture_number.nulls_last(), Document.id, Chunk.page, Chunk.chunk_index)
        )
    ).all()
    return [
        Hit(c.id, d.id, d.title, d.kind, d.lecture_number, c.page, c.heading, c.text, 0.0, d.is_homework)
        for c, d in rows
    ]


def select_full(everything: list[Hit], ranked: list[Hit], budget: int) -> list[Hit]:
    """The chunks given in full: all of them if they fit, else the best-ranked ones up to the budget."""
    if sum(len(h.text) for h in everything) <= budget:
        return everything
    chosen, used = set(), 0
    for h in ranked:
        if h.chunk_id in chosen or used + len(h.text) > budget:
            continue
        chosen.add(h.chunk_id)
        used += len(h.text)
    return [h for h in everything if h.chunk_id in chosen]  # reading order again


def render(everything: list[Hit], refs: dict[int, str]) -> tuple[str, bool]:
    """The course as text. `refs` maps chunk id -> "S7" for the chunks given in full.

    Returns (text, complete): complete is False when some pages appear only as a heading.
    """
    if not everything:
        return "(The knowledge base of this course is empty: the lecturer has not uploaded any material yet.)", True
    parts, document, complete = [], None, True
    pages: dict[int, set[int]] = {}
    for h in everything:
        pages.setdefault(h.document_id, set()).add(h.page)
    for h in everything:
        if h.document_id != document:
            document = h.document_id
            graded = " · GRADED ASSIGNMENT: hints only, never the solution" if h.is_homework else ""
            lecture = f"Lecture {h.lecture_number} · " if h.lecture_number else ""
            parts.append(
                f"\n=== {h.document_title} · {lecture}{KIND_LABEL.get(h.kind, h.kind)} · "
                f"{len(pages[h.document_id])} pages{graded} ==="
            )
        ref = refs.get(h.chunk_id)
        if ref:
            parts.append(f"[{ref}] ({h.label} – {h.heading})\n{h.text}")
        else:
            complete = False
            parts.append(f"- {h.label} – {h.heading} (heading only; read the page with a tool before using it)")
    return "\n\n".join(parts).strip(), complete
