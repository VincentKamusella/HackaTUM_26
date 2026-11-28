"""Source-grounded tutor: retrieve course chunks, answer only from them, verify before showing.

Pipeline (README §9.6): retrieve -> generate with numbered sources -> second agent verifies
the answer against the sources -> answer + source references go to the frontend.
"""

import math
import re
from dataclasses import dataclass

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Chunk, Course, Document
from app.services import llm
from app.services.embedding_service import embed, tokenize

EXPLANATION_STYLES = {
    "standard": "Erkläre klar und präzise auf dem Niveau der Vorlesung.",
    "simple": "Erkläre in leichter Sprache: kurze Sätze, keine Fachbegriffe ohne Erklärung.",
    "analogy": "Erkläre mit einer anschaulichen Analogie aus dem Alltag und verknüpfe sie dann mit dem Fachbegriff.",
    "stepwise": "Erkläre Schritt für Schritt mit einem kleinen, durchgerechneten Beispiel.",
    "translate": "Antworte in der gewünschten Muttersprache des Studierenden, Fachbegriffe zusätzlich auf Deutsch.",
}


def source_label(kind: str, page: int, lecture_number: int | None, title: str, heading: str = "") -> str:
    """Human-readable reference, e.g. "Folie 23, Vorlesung 5", "Aufzeichnung VL 5, ab 12:40", "Altklausur, S. 2"."""
    if kind == "recording":
        where = heading if heading.startswith("ab ") else f"Abschnitt {page}"
        return f"Aufzeichnung VL {lecture_number}, {where}" if lecture_number else f"{title}, {where}"
    if kind == "slides":
        return f"Folie {page}, Vorlesung {lecture_number}" if lecture_number else f"Folie {page}, {title}"
    return f"{title}, S. {page}"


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
    """Exact match, or compound match for longer words ("nichtnegativ" ~ "negativ", "Rucksack" ~ "Rucksackproblem")."""
    if token in hit_tokens:
        return True
    return len(token) >= 5 and any(len(h) >= 5 and (h in token or token in h) for h in hit_tokens)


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
    weights = {t: idf_of(idf, t) for t in tokenize(query)}
    distance = Chunk.embedding.cosine_distance(embed(query, weights))
    stmt = (
        select(Chunk, Document, distance.label("distance"))
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.course_id == course_id, Document.status == "ready")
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


_HOMEWORK_WORDS = re.compile(r"\b(aufgabe|blatt|übung|uebung|hausaufgabe|abgabe|exercise|task)\b", re.I)


def is_homework_question(question: str, hits: list[Hit]) -> bool:
    """Homework mode if the best hit is a graded assignment, or the student refers to a task
    and a graded assignment is among the top hits."""
    if not hits:
        return False
    if _HOMEWORK_WORDS.search(question) and any(h.is_homework for h in hits[:3]):
        return True
    best_other = next((h.score for h in hits if not h.is_homework), 0.0)
    return hits[0].is_homework and hits[0].score >= 1.15 * best_other


# --- structured outputs -------------------------------------------------------
class TutorAnswer(BaseModel):
    covered: bool = Field(description="False if the sources do not contain the answer")
    answer: str = Field(description="Markdown answer; every factual statement cites a source like [S1]")
    used_sources: list[str] = Field(description="Refs of sources actually used, e.g. ['S1', 'S3']")


class Verification(BaseModel):
    supported: bool = Field(description="True if every claim is backed by the sources")
    unsupported_claims: list[str]
    corrected_answer: str = Field(description="Answer with unsupported claims removed; empty if supported")


def _context_block(hits: list[Hit]) -> str:
    return "\n\n".join(f"[S{i}] ({h.label} – {h.heading})\n{h.text}" for i, h in enumerate(hits, start=1))


def _system_prompt(course: Course, homework: bool, style: str, language: str | None) -> str:
    profile = course.style_profile or {}
    lang = "Deutsch" if profile.get("language", "de") == "de" else "Englisch"
    rules = [
        f"Du bist der KI-Tutor des Kurses „{course.title}“. Antworte auf {lang}, "
        "außer der Erklärstil verlangt eine andere Sprache.",
        "Nutze ausschließlich die nummerierten Quellen [S1], [S2], … aus dem Kursmaterial. Kein Allgemeinwissen.",
        "Belege jede fachliche Aussage mit der Quelle in eckigen Klammern, z. B. [S2].",
        "Wenn die Quellen die Frage nicht beantworten: setze covered=false und sage ehrlich, dass das Kursmaterial "
        "das nicht abdeckt. Rate nicht.",
        "Führe zum Selbstverstehen: erkläre das Prinzip, rechne Aufgaben nicht komplett vor.",
        f"Erklärstil: {EXPLANATION_STYLES.get(style, EXPLANATION_STYLES['standard'])}",
        f"Verwende die Notation der Vorlesung ({', '.join(profile.get('notation', [])) or 'wie in den Quellen'}).",
    ]
    if language and style == "translate":
        rules.append(f"Zielsprache: {language}.")
    if homework:
        rules.append(
            "HAUSAUFGABEN-MODUS: Die Frage betrifft eine aktuell bewertete Aufgabe. Gib nur Hinweise "
            "(Richtung, relevante Methode, wo in den Folien nachlesen), niemals die Lösung oder Zwischenergebnisse."
        )
    return "\n".join(f"- {r}" for r in rules)


async def _verify(hits: list[Hit], answer: str) -> dict:
    """Second agent: check the answer against the sources before it is shown."""
    result = await llm.structured(
        "Du bist ein strenger Faktenprüfer. Prüfe, ob jede Aussage der Antwort durch die Quellen gedeckt ist. "
        "Allgemeine Überleitungen und Fragen an den Studierenden sind erlaubt.",
        f"QUELLEN:\n{_context_block(hits)}\n\nANTWORT:\n{answer}",
        Verification,
        effort="low",
    )
    if result is not None:
        return {"method": "llm", **result.model_dump()}
    return lexical_verification(hits, answer)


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


def _best_lines(hit: Hit, query_tokens: set[str], limit: int = 3) -> list[str]:
    lines = [ln.strip(" -•") for ln in hit.text.splitlines()[1:] if len(ln.strip()) > 3]
    scored = sorted(lines, key=lambda ln: -len(query_tokens & set(tokenize(ln))))
    best = [ln for ln in scored[:limit] if query_tokens & set(tokenize(ln))]
    return best or lines[:2]


def offline_answer(question: str, hits: list[Hit], homework: bool) -> str:
    query_tokens = set(tokenize(question))
    parts = []
    if homework:
        parts.append(
            "**Hausaufgaben-Modus:** Diese Frage betrifft eine bewertete Aufgabe, deshalb bekommst du nur "
            "Hinweise, wo du im Material nachlesen solltest."
        )
        for i, hit in enumerate(hits, start=1):
            if not hit.is_homework:
                parts.append(f"- Schau dir {hit.label} („{hit.heading}“) an [S{i}].")
        parts.append(
            "**Tipp:** Überlege zuerst, welche Methode aus diesen Folien zur Aufgabe passt, "
            "und formuliere dann den ersten Schritt selbst."
        )
        return "\n".join(parts)
    parts.append("Das steht dazu im Kursmaterial:")
    for i, hit in enumerate(hits[:3], start=1):
        parts.append(f"**{hit.label} – {hit.heading}**")
        parts.extend(f"- {line} [S{i}]" for line in _best_lines(hit, query_tokens))
    return "\n".join(parts)


NOT_COVERED = (
    "Dazu finde ich nichts im Kursmaterial. Ich möchte nicht raten. "
    "Du kannst die Frage anonym an die Lehrenden weitergeben, dann fließt sie ins Dashboard ein."
)


async def answer_question(
    db: AsyncSession,
    course: Course,
    question: str,
    *,
    history: list[tuple[str, str]] | None = None,
    style: str = "standard",
    language: str | None = None,
) -> dict:
    idf = await course_idf(db, course.id)
    hits = relevant_hits(question, await retrieve(db, course.id, question), idf)
    if not hits:
        return {
            "answer": NOT_COVERED,
            "sources": [],
            "covered": False,
            "homework_mode": False,
            "verification": None,
            "engine": "claude" if llm.enabled() else "offline",
        }

    homework = is_homework_question(question, hits)
    if homework:
        # Point to the lecture concepts the assignment needs instead of the assignment itself.
        task = next(h for h in hits if h.is_homework)
        concepts = await retrieve(db, course.id, task.text, k=4, kinds=["slides", "script"], exclude_homework=True)
        hits = [*[c for c in concepts if c.score >= concepts[0].score * 0.6][:3], task]

    convo = "\n".join(f"{role}: {text}" for role, text in (history or [])[-6:])
    prompt = (
        f"QUELLEN:\n{_context_block(hits)}\n\n"
        + (f"BISHERIGER VERLAUF:\n{convo}\n\n" if convo else "")
        + f"FRAGE DES STUDIERENDEN:\n{question}"
    )
    result = await llm.structured(_system_prompt(course, homework, style, language), prompt, TutorAnswer)

    if result is not None:
        engine = "claude"
        covered = result.covered
        text = result.answer if covered else NOT_COVERED
        used = {r.strip("[]") for r in result.used_sources} or {f"S{i}" for i in range(1, len(hits) + 1)}
    else:
        engine = "offline"
        covered = True
        text = offline_answer(question, hits, homework)
        used = set(re.findall(r"S\d+", text))

    sources = [h.source(f"S{i}") for i, h in enumerate(hits, start=1) if f"S{i}" in used]
    verification = None
    if covered:
        verification = await _verify(hits, text) if engine == "claude" else lexical_verification(hits, text)
        if not verification["supported"] and verification.get("corrected_answer"):
            text = verification["corrected_answer"]
    return {
        "answer": text,
        "sources": sources if covered else [],
        "covered": covered,
        "homework_mode": homework,
        "verification": verification,
        "engine": engine,
    }
