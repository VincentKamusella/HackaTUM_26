"""Extract text from course documents while keeping page/slide references, then chunk + embed."""

import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from pptx import Presentation
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Chunk, Course, Document
from app.services.embedding_service import embed, keywords

log = logging.getLogger(__name__)

MAX_CHUNK_CHARS = 1100
SUPPORTED_SUFFIXES = {".pdf", ".pptx", ".txt", ".md"}


@dataclass
class Page:
    number: int  # 1-based
    heading: str
    text: str


def _clean(text: str) -> str:
    # Some PDF fonts encode unsupported glyphs (notably subscripts) as NUL when
    # extracted. PostgreSQL text fields reject NUL, so remove it before a page
    # becomes a chunk or an embedding input.
    text = text.replace("\x00", "").replace("\u00ad", "-")
    text = text.replace(" ", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:200]
    return ""


def extract_pdf(path: Path) -> list[Page]:
    """One line per text block, so bullets wrapped over several visual lines stay together."""
    pages = []
    with pymupdf.open(path) as doc:
        for i, page in enumerate(doc, start=1):
            blocks = page.get_text("blocks", sort=True)
            lines = [" ".join(b[4].split()) for b in blocks if b[6] == 0 and b[4].strip()]
            text = _clean("\n".join(lines))
            pages.append(Page(i, _first_line(text), text))
    return pages


def extract_pptx(path: Path) -> list[Page]:
    pages = []
    for i, slide in enumerate(Presentation(str(path)).slides, start=1):
        title = slide.shapes.title.text_frame.text.strip() if slide.shapes.title is not None else ""
        parts = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape != slide.shapes.title:
                for para in shape.text_frame.paragraphs:
                    line = "".join(run.text for run in para.runs).strip()
                    if line:
                        parts.append(("  " * para.level) + "- " + line)
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append(f"Notes: {notes}")
        body = "\n".join(parts)
        text = _clean(f"{title}\n{body}" if title else body)
        pages.append(Page(i, title or _first_line(text), text))
    return pages


def extract_text_file(path: Path) -> list[Page]:
    """Plain text / markdown: pages separated by form feeds or '---' lines."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    blocks = [b for b in re.split(r"\f|\n-{3,}\n", raw) if b.strip()]
    return [Page(i, _first_line(b).lstrip("# "), _clean(b)) for i, b in enumerate(blocks, start=1)]


def strip_repeated_lines(pages: list[Page], min_share: float = 0.6, edge: int = 2) -> list[Page]:
    """Remove running headers/footers: lines near the top/bottom edge (digits ignored) present on most pages."""
    if len(pages) < 3:
        return pages

    def norm(line: str) -> str:
        return re.sub(r"\d+", "#", line.strip().lower())

    def edge_lines(page: Page) -> set[str]:
        lines = [ln for ln in page.text.splitlines() if ln.strip()]
        return {norm(ln) for ln in lines[:edge] + lines[-edge:]}

    counts: dict[str, int] = {}
    for page in pages:
        for key in edge_lines(page):
            counts[key] = counts.get(key, 0) + 1
    repeated = {k for k, c in counts.items() if c / len(pages) >= min_share}
    if not repeated:
        return pages
    for page in pages:
        lines = page.text.splitlines()
        non_empty = [i for i, ln in enumerate(lines) if ln.strip()]
        edge_idx = set(non_empty[:edge] + non_empty[-edge:])
        page.text = "\n".join(ln for i, ln in enumerate(lines) if not (i in edge_idx and norm(ln) in repeated)).strip()
        if norm(page.heading) in repeated:
            page.heading = _first_line(page.text)
    return pages


_TIMESTAMP = re.compile(r"^\s*[\[(]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\])]?\s*(.*)")


def _seconds(stamp: str) -> int:
    parts = [int(p) for p in stamp.split(":")]
    return sum(v * 60**i for i, v in enumerate(reversed(parts)))


def _stamp(seconds: int) -> str:
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def extract_transcript(text: str, window: int = 120) -> list[Page] | None:
    """Lecture recording transcript with [mm:ss] markers -> one page per ~2-minute segment ("from 12:40")."""
    entries = []
    for line in text.splitlines():
        match = _TIMESTAMP.match(line)
        if match:
            entries.append([_seconds(match.group(1)), match.group(2).strip()])
        elif entries and line.strip():
            entries[-1][1] += " " + line.strip()
    if len(entries) < 3:
        return None
    pages: list[Page] = []
    start, lines = entries[0][0], []
    for seconds, content in entries:
        if lines and seconds - start >= window:
            pages.append(Page(len(pages) + 1, f"from {_stamp(start)}", f"from {_stamp(start)}\n" + "\n".join(lines)))
            start, lines = seconds, []
        lines.append(f"[{_stamp(seconds)}] {content}")
    pages.append(Page(len(pages) + 1, f"from {_stamp(start)}", f"from {_stamp(start)}\n" + "\n".join(lines)))
    return pages


def extract(path: Path) -> list[Page]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        pages = extract_pdf(path)
    elif suffix == ".pptx":
        pages = extract_pptx(path)
    elif suffix in (".txt", ".md"):
        transcript = extract_transcript(path.read_text(encoding="utf-8", errors="replace"))
        if transcript:
            return transcript
        pages = extract_text_file(path)
    else:
        raise ValueError(f"Unsupported format: {suffix}")
    return strip_repeated_lines(pages)


_TASK_START = re.compile(r"^(Aufgabe|Exercise|Task)\s+\d", re.IGNORECASE)


def _split_tasks(page: Page) -> list[str] | None:
    """Exercise sheets: one chunk per task ("Exercise 6.2: ..."), each prefixed with the page heading."""
    lines = page.text.splitlines()
    starts = [i for i, ln in enumerate(lines) if _TASK_START.match(ln.strip())]
    if len(starts) < 2:
        return None
    chunks = []
    for a, b in zip(starts, [*starts[1:], len(lines)], strict=False):
        chunks.append(f"{page.heading}\n" + "\n".join(lines[a:b]).strip())
    return chunks


def chunk_page(page: Page) -> list[str]:
    """One chunk per page; task lists split per task; long pages split on paragraph boundaries."""
    tasks = _split_tasks(page)
    if tasks:
        return tasks
    if len(page.text) <= MAX_CHUNK_CHARS:
        return [page.text] if page.text else []
    chunks, current = [], ""
    for para in re.split(r"\n\s*\n|\n(?=[-•])", page.text):
        if current and len(current) + len(para) > MAX_CHUNK_CHARS:
            chunks.append(current.strip())
            current = f"{page.heading}\n" if page.heading else ""
        current += para + "\n"
    if current.strip():
        chunks.append(current.strip())
    return chunks


async def ingest_document(db: AsyncSession, document: Document) -> int:
    """Extract, chunk and embed a document. Returns the number of chunks."""
    try:
        pages = extract(Path(document.path))
        await db.execute(delete(Chunk).where(Chunk.document_id == document.id))
        count = 0
        for page in pages:
            for idx, text in enumerate(chunk_page(page)):
                db.add(
                    Chunk(
                        document_id=document.id,
                        course_id=document.course_id,
                        page=page.number,
                        chunk_index=idx,
                        heading=page.heading,
                        text=text,
                        embedding=embed(f"{page.heading}\n{text}"),
                    )
                )
                count += 1
        document.page_count = len(pages)
        document.status = "ready"
        document.error = None
        await db.commit()
        log.info("Ingested %s: %d pages, %d chunks", document.filename, len(pages), count)
        return count
    except Exception as exc:  # report any parsing failure on the document instead of crashing
        await db.rollback()
        log.exception("Ingestion failed for %s", document.filename)
        document.status = "failed"
        document.error = str(exc)
        await db.commit()
        return 0


def render_page_png(path: Path, page_number: int, cache_dir: Path, zoom: float = 1.5) -> Path:
    """Render a PDF page to PNG (cached)."""
    out = cache_dir / f"page-{page_number}.png"
    if out.exists():
        return out
    cache_dir.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(path) as doc:
        if not 1 <= page_number <= doc.page_count:
            raise IndexError("page out of range")
        pix = doc[page_number - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        pix.save(out)
    return out


def _is_accent(rgb: tuple[float, float, float]) -> bool:
    """Saturated, not near-white/black: a plausible brand/accent color."""
    hi, lo = max(rgb), min(rgb)
    return hi - lo > 0.2 and hi > 0.15


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{round(c * 255):02x}" for c in rgb)


def extract_accent_color(path: Path, max_pages: int = 6) -> str | None:
    """Dominant accent color of a slide deck: largest filled area (PDF) or title text color (PPTX)."""
    try:
        if path.suffix.lower() == ".pdf":
            area: dict[tuple, float] = {}
            with pymupdf.open(path) as doc:
                for page in list(doc)[:max_pages]:
                    for drawing in page.get_drawings():
                        fill = drawing.get("fill")
                        if fill and len(fill) == 3 and _is_accent(fill):
                            key = tuple(round(c, 2) for c in fill)
                            area[key] = area.get(key, 0.0) + drawing["rect"].width * drawing["rect"].height
            return _hex(max(area, key=area.get)) if area else None
        if path.suffix.lower() == ".pptx":
            for slide in list(Presentation(str(path)).slides)[:max_pages]:
                title = slide.shapes.title
                if title is None:
                    continue
                for para in title.text_frame.paragraphs:
                    for run in para.runs:
                        if run.font.color and run.font.color.type is not None and run.font.color.rgb is not None:
                            rgb = run.font.color.rgb
                            color = (rgb[0] / 255, rgb[1] / 255, rgb[2] / 255)
                            if _is_accent(color):
                                return _hex(color)
    except Exception:  # a broken file must never break the style profile
        log.exception("Accent color extraction failed for %s", path)
    return None


_NOTATION_PATTERNS = {
    "O notation": r"\b[OΘΩ]\([^)]+\)",
    "sum notation": r"[∑Σ]",
    "recurrences T(n)": r"\bT\(n\)",
    "pseudocode": r"\b(for|while|return|if)\b.*:",
    "set notation": r"[∈∪∩⊆]",
}


def analyze_style(pages: list[Page]) -> dict:
    """Heuristic style profile of a lecturer's slides (language, density, notation, wording)."""
    if not pages:
        return {}
    text = "\n".join(p.text for p in pages)
    words = re.findall(r"\w+", text.lower())
    german_markers = sum(words.count(w) for w in ("und", "der", "die", "das", "ist", "nicht", "wir"))
    english_markers = sum(words.count(w) for w in ("and", "the", "is", "not", "we", "of"))
    lines_per_page = [max(0, len([ln for ln in p.text.splitlines() if ln.strip()]) - 1) for p in pages]
    words_per_page = [len(re.findall(r"\w+", p.text)) for p in pages]
    notation = [name for name, pat in _NOTATION_PATTERNS.items() if re.search(pat, text)]
    headings = [p.heading for p in pages if p.heading][:12]
    return {
        "language": "de" if german_markers >= english_markers else "en",
        "avg_points_per_slide": round(sum(lines_per_page) / len(pages), 1),
        "avg_words_per_slide": round(sum(words_per_page) / len(pages)),
        "notation": notation,
        "example_headings": headings,
        "key_terms": keywords([p.text for p in pages], top=12),
        "addresses_students_as": "we" if re.search(r"\b(wir|we)\b", text, re.I) else "neutral",
        "uses_examples": bool(re.search(r"\bBeispiel\b|\bexample\b", text, re.I)),
    }


async def refresh_style_profile(db: AsyncSession, course: Course) -> dict:
    """Recompute the course style profile from all slide/script documents in the knowledge base."""
    previous = course.style_profile or {}
    rows = await db.execute(
        select(Chunk.document_id, Chunk.page, Chunk.heading, Chunk.text, Document.filename)
        .join(Document, Document.id == Chunk.document_id)
        .where(
            Chunk.course_id == course.id,
            Document.kind.in_(["slides", "script"]),
            Document.status == "ready",
            Document.in_knowledge_base.is_(True),
        )
        .order_by(Chunk.document_id, Chunk.page, Chunk.chunk_index)
    )
    pages: dict[tuple[int, int], Page] = {}
    slide_docs = (
        await db.scalars(
            select(Document)
            .where(
                Document.course_id == course.id, Document.kind == "slides", Document.status == "ready", Document.in_knowledge_base.is_(True)
            )
            .order_by(Document.id)
        )
    ).all()
    default_template_id = next((doc.id for doc in reversed(slide_docs) if doc.filename.lower().endswith(".pptx")), None)
    accent = next((c for d in slide_docs if (c := extract_accent_color(Path(d.path)))), None)
    for doc_id, page_no, heading, text, filename in rows.all():
        key = (doc_id, page_no)
        if key in pages:
            pages[key].text += "\n" + text
        else:
            pages[key] = Page(page_no, heading, text)
    profile = analyze_style(list(pages.values()))
    if profile:
        # Keep a deliberate deck/layout selection when that deck remains usable.  The old
        # behaviour picked whichever PPTX happened to be processed last, which could mix
        # visual languages after a lecturer uploaded another deck.
        eligible = {doc.id: doc for doc in slide_docs}
        deliberately_cleared = previous.get("style_source_mode") == "course_consistent"
        # Only an explicit lecturer selection pins a deck.  Automatic profiles may
        # temporarily point at a PDF while the first files are being ingested; they
        # must still adopt a usable PPTX once one is uploaded.
        selected_id = (
            previous.get("style_source_document_id") or previous.get("template_document_id")
            if previous.get("style_source_mode") == "selected"
            else None
        )
        selected = None if deliberately_cleared else eligible.get(selected_id)
        if selected is None and not deliberately_cleared:
            selected = eligible.get(default_template_id) or (slide_docs[0] if slide_docs else None)
        is_pptx = bool(selected and selected.filename.lower().endswith(".pptx"))
        profile["style_source_document_id"] = selected.id if selected else None
        if deliberately_cleared:
            profile["style_source_mode"] = "course_consistent"
        elif previous.get("style_source_mode") == "selected":
            profile["style_source_mode"] = "selected"
        profile["template_document_id"] = selected.id if is_pptx else None
        if is_pptx and selected.id == selected_id:
            profile["template_layout_index"] = previous.get("template_layout_index")
            profile["template_layout_name"] = previous.get("template_layout_name", "")
        else:
            profile["template_layout_index"] = None
            profile["template_layout_name"] = ""
        profile["accent_color"] = accent
        # keep an LLM-written description if one exists
        profile["description"] = previous.get("description", "")
    course.style_profile = profile
    await db.commit()
    return profile


def storage_root() -> Path:
    return Path(get_settings().storage_dir)


async def store_and_ingest(
    db: AsyncSession,
    course: Course,
    *,
    filename: str,
    data: bytes,
    title: str,
    kind: str,
    lecture_number: int | None = None,
    is_homework: bool = False,
    uploaded_by: int | None = None,
    in_knowledge_base: bool = True,
    visible_to_students: bool = True,
) -> Document:
    """Persist an uploaded file and ingest it. Pages are always extracted (preview, practice tasks); the
    agents only read it and the style profile only learns from it while it is in the knowledge base."""
    target_dir = storage_root() / str(course.id)
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(filename).name.replace(" ", "_")
    path = target_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"
    path.write_bytes(data)
    document = Document(
        course_id=course.id,
        title=title or Path(filename).stem,
        kind=kind,
        filename=safe_name,
        path=str(path),
        lecture_number=lecture_number,
        is_homework=is_homework,
        uploaded_by=uploaded_by,
        in_knowledge_base=in_knowledge_base,
        visible_to_students=visible_to_students,
    )
    db.add(document)
    await db.commit()
    await ingest_document(db, document)
    if kind in ("slides", "script") and document.status == "ready" and in_knowledge_base:
        await refresh_style_profile(db, course)
        from app.services.learning_service import build_flashcards

        await build_flashcards(db, document)
    if kind == "exam" and document.status == "ready":
        from app.services.exam_practice import extract_tasks

        await extract_tasks(db, document)
    return document
