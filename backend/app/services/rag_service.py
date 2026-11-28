"""Retrieval over the course knowledge base (vector search + BM25 rerank) and lexical grounding checks.

The tutor agent (app.agents.tutor) builds its answers on top of this module.
"""

import math
import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Chunk, Document
from app.services.embedding_service import embed, tokenize

EXPLANATION_STYLES = {
    "standard": "Explain clearly and precisely at the level of the lecture.",
    "simple": "Explain in plain language: short sentences, no technical term without an explanation.",
    "example": "Explain step by step with a small worked example in the lecture's notation.",
    "deeper": "Give a more detailed explanation that connects the topic to the rest of the lecture.",
}


def source_label(kind: str, page: int, lecture_number: int | None, title: str, heading: str = "") -> str:
    """Human-readable reference, e.g. "Slide 23, Lecture 5", "Recording L5, from 12:40", "Old exam, p. 2"."""
    if kind == "recording":
        where = heading if heading.startswith("from ") else f"part {page}"
        return f"Recording L{lecture_number}, {where}" if lecture_number else f"{title}, {where}"
    if kind == "slides":
        return f"Slide {page}, Lecture {lecture_number}" if lecture_number else f"Slide {page}, {title}"
    return f"{title}, p. {page}"


@dataclass
class Hit:
    chunk_id: int
    document_id: int
    document_title: str
    kind: str
    lecture_number: int | None
    page: int
    heading: str
    text: str
    score: float
    is_homework: bool

    @property
    def label(self) -> str:
        return source_label(self.kind, self.page, self.lecture_number, self.document_title, self.heading)

    @property
    def is_overview(self) -> bool:
        return is_overview(self.kind, self.page, self.heading)

    def source(self, ref: str) -> dict:
        return {
            "ref": ref,
            "document_id": self.document_id,
            "page": self.page,
            "label": self.label,
            "heading": self.heading,
            "kind": self.kind,
            "snippet": self.text[:220],
            "score": round(self.score, 3),
        }


_idf_cache: dict[int, tuple[int, dict[str, float]]] = {}

# Title/agenda/summary slides mention every keyword but explain nothing: rank them lower.
OVERVIEW_PENALTY = 0.75
_OVERVIEW_HEADINGS = re.compile(
    r"^(lernziele|agenda|überblick|inhalt|zusammenfassung|outline|summary|learning goals)\b", re.I
)


def is_overview(kind: str, page: int, heading: str) -> bool:
    return kind == "slides" and (page == 1 or bool(_OVERVIEW_HEADINGS.match(heading.strip())))


async def course_idf(db: AsyncSession, course_id: int) -> dict[str, float]:
    """Inverse document frequency over the course's chunks (cached until the chunk count changes)."""
    n_chunks = await db.scalar(select(func.count(Chunk.id)).where(Chunk.course_id == course_id)) or 0
    cached = _idf_cache.get(course_id)
    if cached and cached[0] == n_chunks:
        return cached[1]
    df: dict[str, int] = {}
    for heading, text in (
        await db.execute(select(Chunk.heading, Chunk.text).where(Chunk.course_id == course_id))
    ).all():
        for token in set(tokenize(f"{heading} {text}")):
            df[token] = df.get(token, 0) + 1
    idf = {t: math.log((n_chunks + 1) / (c + 1)) + 1.0 for t, c in df.items()}
    _idf_cache[course_id] = (n_chunks, idf)
    return idf


_terms_cache: dict[int, tuple[int, set[str]]] = {}


async def course_terms(db: AsyncSession, course_id: int) -> set[str]:
    """Technical vocabulary of a course: tokens of slide/script headings (cached until the chunk count changes)."""
    n_chunks = await db.scalar(select(func.count(Chunk.id)).where(Chunk.course_id == course_id)) or 0
    cached = _terms_cache.get(course_id)
    if cached and cached[0] == n_chunks:
        return cached[1]
    headings = await db.scalars(
        select(Chunk.heading)
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.course_id == course_id, Document.kind.in_(["slides", "script"]), Document.in_knowledge_base.is_(True))
    )
    terms = {t for h in headings.all() for t in tokenize(h) if len(t) >= 4}
    _terms_cache[course_id] = (n_chunks, terms)
    return terms


def idf_of(idf: dict[str, float], token: str) -> float:
    """Unknown tokens get the maximum IDF (they never occur in the course)."""
    return idf.get(token, max(idf.values(), default=1.0) + 0.5)


def _bm25(q_tokens: list[str], doc_tokens: list[str], idf: dict[str, float], avg_len: float) -> float:
    k1, b = 1.2, 0.75
    tf: dict[str, int] = {}
    for t in doc_tokens:
        tf[t] = tf.get(t, 0) + 1
    norm = k1 * (1 - b + b * len(doc_tokens) / max(avg_len, 1.0))
    return sum(idf_of(idf, t) * tf[t] * (k1 + 1) / (tf[t] + norm) for t in set(q_tokens) if t in tf)


def _hybrid_rerank(query: str, hits: list["Hit"], idf: dict[str, float]) -> None:
    """Blend vector similarity with BM25 over the candidates (in place, sorted best first).

    The final score stays on the cosine scale so thresholds keep their meaning.
    """
    q_tokens = tokenize(query)
    docs = [tokenize(f"{h.heading} {h.text}") for h in hits]
    if not hits or not q_tokens:
        return
    avg_len = sum(map(len, docs)) / len(docs)
    bm25 = [_bm25(q_tokens, d, idf, avg_len) for d in docs]
    top_bm25 = max(bm25) or 1.0
    top_cos = max(h.score for h in hits) or 1.0
    for h, lexical in zip(hits, bm25, strict=True):
        h.score = 0.5 * h.score + 0.5 * top_cos * lexical / top_bm25
    hits.sort(key=lambda h: -h.score)


def term_coverage(query: str, hits: list["Hit"], idf: dict[str, float]) -> float:
    """IDF-weighted share of the query's content terms that appear in the hits."""
    q_tokens = set(tokenize(query))
    if not q_tokens:
        return 0.0
    hit_tokens = set(tokenize(" ".join(f"{h.heading} {h.text}" for h in hits)))
    total = sum(idf_of(idf, t) for t in q_tokens)
    return sum(idf_of(idf, t) for t in q_tokens if _token_covered(t, hit_tokens)) / total


def _token_covered(token: str, hit_tokens: set[str]) -> bool:
    """Exact match, or compound match for longer words ("nonnegative" ~ "negative", "knapsack" ~ "knapsacks")."""
    if token in hit_tokens:
        return True
    return len(token) >= 5 and any(len(h) >= 5 and (h in token or token in h) for h in hit_tokens)


def expand_query(query: str, idf: dict[str, float]) -> str:
    """Add course terms contained in unknown query words ("nonnegative" -> "negative", "knapsacks" -> "knapsack").

    Feature hashing cannot match a word the course never uses; its known part still carries the meaning.
    """
    extra = []
    for token in set(tokenize(query)):
        if token in idf or len(token) < 6:
            continue
        parts = [t for t in idf if len(t) >= 5 and t in token]
        if parts:
            extra.append(max(parts, key=len))
    return f"{query} {' '.join(extra)}" if extra else query


async def retrieve(
    db: AsyncSession,
    course_id: int,
    query: str,
    *,
    k: int | None = None,
    kinds: list[str] | None = None,
    exclude_homework: bool = False,
) -> list[Hit]:
    settings = get_settings()
    k = k or settings.retrieval_top_k
    idf = await course_idf(db, course_id)
    query = expand_query(query, idf)
    weights = {t: idf_of(idf, t) for t in tokenize(query)}
    distance = Chunk.embedding.cosine_distance(embed(query, weights))
    stmt = (
        select(Chunk, Document, distance.label("distance"))
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.course_id == course_id, Document.status == "ready", Document.in_knowledge_base.is_(True))
        .order_by(distance)
        .limit(k * 3)  # candidates for reranking
    )
    if kinds:
        stmt = stmt.where(Document.kind.in_(kinds))
    if exclude_homework:
        stmt = stmt.where(Document.is_homework.is_(False))
    rows = await db.execute(stmt)
    hits = [
        Hit(
            chunk_id=chunk.id,
            document_id=doc.id,
            document_title=doc.title,
            kind=doc.kind,
            lecture_number=doc.lecture_number,
            page=chunk.page,
            heading=chunk.heading,
            text=chunk.text,
            score=(1.0 - float(dist)) * (OVERVIEW_PENALTY if is_overview(doc.kind, chunk.page, chunk.heading) else 1.0),
            is_homework=doc.is_homework,
        )
        for chunk, doc, dist in rows.all()
    ]
    _hybrid_rerank(query, hits, idf)
    return hits[:k]


MIN_TERM_COVERAGE = 0.5


def best_topic_hit(hits: list[Hit]) -> Hit | None:
    """The hit that best names the topic: first non-overview slide, else the top hit."""
    return next((h for h in hits if not h.is_overview), hits[0] if hits else None)


def relevant_hits(query: str, hits: list[Hit], idf: dict[str, float]) -> list[Hit]:
    """Keep hits above the absolute threshold and close to the best one.

    Returns [] ("not covered") when the hits miss most of the query's distinctive terms,
    so out-of-scope questions are answered honestly instead of with loosely related slides.
    """
    min_score = get_settings().retrieval_min_score
    if not hits or hits[0].score < min_score:
        return []
    q_tokens = set(tokenize(query))
    kept = [
        h
        for h in hits
        if h.score >= max(min_score, hits[0].score * 0.55)
        and any(_token_covered(t, set(tokenize(f"{h.heading} {h.text}"))) for t in q_tokens)
    ]
    if not kept or term_coverage(query, kept[:3], idf) < MIN_TERM_COVERAGE:
        return []
    return kept


_HOMEWORK_WORDS = re.compile(r"\b(exercise|sheet|homework|assignment|submission|task)\b", re.I)


def is_homework_question(question: str, hits: list[Hit]) -> bool:
    """Homework mode if the best hit is a graded assignment, or the student refers to a task
    and a graded assignment is among the top hits."""
    if not hits:
        return False
    if _HOMEWORK_WORDS.search(question) and any(h.is_homework for h in hits[:3]):
        return True
    best_other = next((h.score for h in hits if not h.is_homework), 0.0)
    return hits[0].is_homework and hits[0].score >= 1.15 * best_other


def lexical_verification(hits: list[Hit], answer: str) -> dict:
    """Offline verifier: each content line must share most of its terms with the sources."""
    source_tokens = set(tokenize(" ".join(f"{h.label} {h.heading} {h.text}" for h in hits)))
    unsupported = []
    checked = 0
    for line in answer.splitlines():
        cited = bool(re.search(r"\[S\d+\]", line))
        clean = re.sub(r"\[S\d+\]|\*\*|^[-•\s]+", "", line).strip()
        tokens = tokenize(clean)
        # Claims = cited lines or longer statements; framing (bold lead-ins, questions) is skipped.
        framing = line.lstrip("-• ").startswith("**") and not cited
        if framing or clean.endswith("?") or not (cited or len(tokens) >= 6):
            continue
        checked += 1
        if sum(t in source_tokens for t in tokens) / len(tokens) < 0.5:
            unsupported.append(clean)
    return {
        "method": "lexical",
        "supported": not unsupported,
        "unsupported_claims": unsupported,
        "corrected_answer": "",
        "checked_statements": checked,
    }


NOT_COVERED = (
    "I cannot find anything about this in the course material, and I do not want to guess. "
    "You can send the question privately to the teaching team."
)
