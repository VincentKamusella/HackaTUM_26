"""Course slide-style selection and provenance.

The course profile describes the common language and notation.  This service records the
lecturer's *intentional* visual source separately, so generated material never silently
mixes two uploaded decks.  A PPTX source can be exported with its master/layout (template
native); a PDF is an explicitly approximate, visually-derived source; no source is only
course-consistent.
"""

from pathlib import Path

from pptx import Presentation
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Course, Document


def _layouts(document: Document) -> list[dict]:
    """Safe, small metadata for layouts a lecturer may choose from a PPTX deck."""
    if not document.filename.lower().endswith(".pptx") or not Path(document.path).exists():
        return []
    try:
        presentation = Presentation(document.path)
    except (OSError, ValueError, KeyError):
        return []
    layouts = []
    for index, layout in enumerate(presentation.slide_layouts):
        placeholders = list(layout.placeholders)
        has_title = any(getattr(shape, "is_placeholder", False) and shape.placeholder_format.idx == 0 for shape in placeholders)
        has_body = any(getattr(shape, "is_placeholder", False) and shape.placeholder_format.idx == 1 for shape in placeholders)
        layouts.append(
            {
                "index": index,
                "name": layout.name or f"Layout {index + 1}",
                "usable": has_title and has_body,
            }
        )
    return layouts


def _recommended_layout(layouts: list[dict]) -> int | None:
    if not layouts:
        return None
    return next((item["index"] for item in layouts if item["usable"]), layouts[0]["index"])


async def sources(db: AsyncSession, course: Course) -> list[dict]:
    """Slide decks that may deliberately become the course's visual source."""
    docs = (
        await db.scalars(
            select(Document)
            .where(
                Document.course_id == course.id,
                Document.kind == "slides",
                Document.status == "ready",
                Document.in_knowledge_base.is_(True),
            )
            .order_by(Document.lecture_number.nulls_last(), Document.id)
        )
    ).all()
    out = []
    for doc in docs:
        layouts = _layouts(doc)
        out.append(
            {
                "id": doc.id,
                "title": doc.title,
                "filename": doc.filename,
                "lecture_number": doc.lecture_number,
                "is_pptx": doc.filename.lower().endswith(".pptx"),
                "layouts": layouts,
            }
        )
    return out


def _selection(profile: dict, decks: list[dict]) -> dict:
    """Resolve the selected source, falling back safely when an upload was removed."""
    # ``course_consistent`` is a deliberate lecturer choice, distinct from an
    # automatically built profile before a deck has been uploaded.
    if profile.get("style_source_mode") == "course_consistent":
        return {
            "fidelity": "course_consistent",
            "source_document_id": None,
            "source_title": "",
            "source_filename": "",
            "layout_index": None,
            "layout_name": "",
            "template_document_id": None,
        }
    requested = profile.get("style_source_document_id") or profile.get("template_document_id")
    deck = next((item for item in decks if item["id"] == requested), None)
    if deck is None:
        deck = next((item for item in decks if item["is_pptx"]), None) or (decks[0] if decks else None)
    if deck is None:
        return {
            "fidelity": "course_consistent",
            "source_document_id": None,
            "source_title": "",
            "source_filename": "",
            "layout_index": None,
            "layout_name": "",
            "template_document_id": None,
        }

    layout_index = profile.get("template_layout_index") if deck["is_pptx"] else None
    usable = {item["index"] for item in deck["layouts"] if item["usable"]}
    if layout_index not in usable:
        layout_index = _recommended_layout(deck["layouts"])
    layout = next((item for item in deck["layouts"] if item["index"] == layout_index), None)
    return {
        "fidelity": "template_native" if deck["is_pptx"] else "visually_derived",
        "source_document_id": deck["id"],
        "source_title": deck["title"],
        "source_filename": deck["filename"],
        "layout_index": layout_index,
        "layout_name": layout["name"] if layout else "",
        "template_document_id": deck["id"] if deck["is_pptx"] else None,
    }


async def current(db: AsyncSession, course: Course) -> dict:
    return _selection(course.style_profile or {}, await sources(db, course))


async def describe(db: AsyncSession, course: Course) -> dict:
    """The selection plus possible decks, for the knowledge-base setup screen."""
    decks = await sources(db, course)
    return {"selection": _selection(course.style_profile or {}, decks), "decks": decks}


async def select_source(
    db: AsyncSession, course: Course, *, source_document_id: int | None, layout_index: int | None
) -> dict:
    """Store an explicit style source.  ``None`` clears it back to course-consistent output."""
    decks = await sources(db, course)
    if source_document_id is None:
        profile = {**(course.style_profile or {})}
        profile.update(
            {
                "style_source_document_id": None,
                "style_source_mode": "course_consistent",
                "template_document_id": None,
                "template_layout_index": None,
                "template_layout_name": "",
            }
        )
        course.style_profile = profile
        await db.commit()
        return {"selection": _selection(profile, decks), "decks": decks}

    deck = next((item for item in decks if item["id"] == source_document_id), None)
    if deck is None:
        raise ValueError("Choose a ready slide deck that is in the knowledge base.")
    if deck["is_pptx"]:
        usable = {item["index"] for item in deck["layouts"] if item["usable"]}
        if layout_index not in usable:
            layout_index = _recommended_layout(deck["layouts"])
    else:
        layout_index = None
    layout = next((item for item in deck["layouts"] if item["index"] == layout_index), None)
    profile = {
        **(course.style_profile or {}),
        "style_source_document_id": deck["id"],
        "style_source_mode": "selected",
        "template_document_id": deck["id"] if deck["is_pptx"] else None,
        "template_layout_index": layout_index,
        "template_layout_name": layout["name"] if layout else "",
    }
    course.style_profile = profile
    await db.commit()
    return {"selection": _selection(profile, decks), "decks": decks}
