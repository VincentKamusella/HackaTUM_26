"""Student learning tools: flashcards (SM-2), knowledge map with prerequisites, exam countdown plan."""

import re
from datetime import UTC, date, datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Chunk,
    Cluster,
    Course,
    Document,
    Flashcard,
    FlashcardReview,
    Question,
    Topic,
    TopicLevel,
)
from app.services import llm
from app.services.embedding_service import tokenize
from app.services.exercise_service import course_topics, make_cloze
from app.services.rag_service import course_idf, course_terms, is_overview

# --- flashcards ---------------------------------------------------------------------


async def build_flashcards(db: AsyncSession, document: Document) -> int:
    """Cloze cards from every content slide of a slide/script document (replaces previous cards)."""
    if document.kind not in ("slides", "script") or document.is_homework:
        return 0
    await db.execute(delete(Flashcard).where(Flashcard.document_id == document.id))
    idf, terms = await course_idf(db, document.course_id), await course_terms(db, document.course_id)
    chunks = (
        await db.scalars(
            select(Chunk).where(Chunk.document_id == document.id, Chunk.chunk_index == 0).order_by(Chunk.page)
        )
    ).all()
    count = 0
    for chunk in chunks:
        if is_overview(document.kind, chunk.page, chunk.heading):
            continue
        for line in [ln.strip(" -•") for ln in chunk.text.splitlines()[1:] if len(ln.strip()) > 20][:3]:
            cloze = make_cloze(line, idf, terms)
            if not cloze:
                continue
            front, answer = cloze
            db.add(
                Flashcard(
                    course_id=document.course_id,
                    document_id=document.id,
                    page=chunk.page,
                    front=f"{chunk.heading}: {front}",
                    back=f"{answer} – {line}",
                )
            )
            count += 1
    await db.commit()
    return count


def sm2(ease: float, interval: float, repetitions: int, grade: int) -> tuple[float, float, int]:
    """SuperMemo-2. grade 0..5 (0-2 = forgotten). Returns (ease, interval_days, repetitions)."""
    if grade < 3:
        return max(1.3, ease - 0.2), 1.0 / 24 * 10, 0  # again in ~10 minutes
    ease = max(1.3, ease + 0.1 - (5 - grade) * (0.08 + (5 - grade) * 0.02))
    repetitions += 1
    interval = 1.0 if repetitions == 1 else 6.0 if repetitions == 2 else round(interval * ease, 1)
    return ease, interval, repetitions


async def due_cards(db: AsyncSession, course_id: int, user_id: int, limit: int = 20) -> list[dict]:
    now = datetime.now(UTC)
    rows = (
        await db.execute(
            select(Flashcard, FlashcardReview)
            .outerjoin(
                FlashcardReview, (FlashcardReview.card_id == Flashcard.id) & (FlashcardReview.user_id == user_id)
            )
            .where(Flashcard.course_id == course_id, or_(FlashcardReview.id.is_(None), FlashcardReview.due_at <= now))
            .order_by(FlashcardReview.due_at.nulls_last(), Flashcard.id)
            .limit(limit)
        )
    ).all()
    return [
        {
            "id": card.id,
            "front": card.front,
            "back": card.back,
            "document_id": card.document_id,
            "page": card.page,
            "new": review is None,
        }
        for card, review in rows
    ]


async def review_card(db: AsyncSession, card: Flashcard, user_id: int, grade: int) -> FlashcardReview:
    review = await db.scalar(
        select(FlashcardReview).where(FlashcardReview.card_id == card.id, FlashcardReview.user_id == user_id)
    )
    if review is None:
        review = FlashcardReview(card_id=card.id, user_id=user_id, ease=2.5, interval_days=0.0, repetitions=0)
        db.add(review)
    review.ease, review.interval_days, review.repetitions = sm2(
        review.ease, review.interval_days, review.repetitions, grade
    )
    review.due_at = datetime.now(UTC) + timedelta(days=review.interval_days)
    await db.commit()
    return review


async def flashcard_stats(db: AsyncSession, course_id: int, user_id: int) -> dict:
    total = await db.scalar(select(func.count(Flashcard.id)).where(Flashcard.course_id == course_id)) or 0
    learned = (
        await db.scalar(
            select(func.count(FlashcardReview.id))
            .join(Flashcard, Flashcard.id == FlashcardReview.card_id)
            .where(
                Flashcard.course_id == course_id, FlashcardReview.user_id == user_id, FlashcardReview.repetitions > 0
            )
        )
        or 0
    )
    due = len(await due_cards(db, course_id, user_id, limit=500))
    return {"total": total, "learned": learned, "due": due}


# --- knowledge map --------------------------------------------------------------------

WEAK_MASTERY = 0.2


class PrerequisiteEdges(BaseModel):
    edges: list[list[int]] = Field(description="Pairs [prerequisite_index, topic_index]; prerequisites come first")


def _key_terms(heading: str) -> set[str]:
    return {t for t in tokenize(re.sub(r"\(.*?\)", "", heading)) if len(t) >= 4}


def heuristic_edges(topics: list[dict], texts: list[str]) -> list[tuple[int, int]]:
    """A -> B if B (later) mentions A's key terms; keeps at most 2 nearest prerequisites per topic."""
    edges = []
    for b in range(len(topics)):
        body = set(tokenize(texts[b]))
        candidates = []
        for a in range(b):
            terms = _key_terms(topics[a]["name"])
            if terms and terms <= body | set(tokenize(topics[b]["name"])) and terms != _key_terms(topics[b]["name"]):
                candidates.append(a)
        edges += [(a, b) for a in candidates[-2:]]
    # Within a lecture, consecutive slides build on each other.
    edges += [(b - 1, b) for b in range(1, len(topics)) if topics[b]["document_id"] == topics[b - 1]["document_id"]]
    return sorted(set(edges))


async def build_knowledge_map(db: AsyncSession, course: Course) -> list[Topic]:
    """(Re)build the topic graph when the set of content slides changed."""
    topics = await course_topics(db, course.id)
    existing = (await db.scalars(select(Topic).where(Topic.course_id == course.id).order_by(Topic.order))).all()
    if [t.name for t in existing] == [t["name"] for t in topics]:
        return list(existing)
    texts = []
    for t in topics:
        texts.append(
            await db.scalar(
                select(Chunk.text).where(Chunk.document_id == t["document_id"], Chunk.page == t["page"]).limit(1)
            )
            or ""
        )
    edges = heuristic_edges(topics, texts)
    result = await llm.structured(
        "Determine the prerequisites between topics of a lecture (which topic must be understood "
        "to understand another one). Only direct, important dependencies.",
        "\n".join(f"{i}: {t['name']} ({t['chapter']})" for i, t in enumerate(topics)),
        PrerequisiteEdges,
        effort="low",
    )
    if result is not None:
        edges = sorted({(a, b) for a, b in result.edges if 0 <= a < len(topics) and 0 <= b < len(topics) and a != b})
    await db.execute(delete(Topic).where(Topic.course_id == course.id))
    rows = []
    for i, t in enumerate(topics):
        row = Topic(
            course_id=course.id,
            name=t["name"],
            description=t["chapter"],
            order=i,
            exam_relevance=t["exam_relevance"],
            refs=[{"document_id": t["document_id"], "page": t["page"]}],
        )
        db.add(row)
        rows.append(row)
    await db.flush()
    for a, b in edges:
        rows[b].prerequisites = [*rows[b].prerequisites, rows[a].id]
    await db.commit()
    return rows


async def mastery(db: AsyncSession, course_id: int, user_id: int, topics: list[Topic]) -> dict[int, float]:
    """0..1 per topic: exercise level, lowered by the student's own questions/markers on that slide."""
    levels = dict(
        (
            await db.execute(
                select(TopicLevel.topic, TopicLevel.level).where(
                    TopicLevel.user_id == user_id, TopicLevel.course_id == course_id
                )
            )
        ).all()
    )
    asked = dict(
        (
            (doc, page),
            n,
        )
        for doc, page, n in (
            await db.execute(
                select(Question.document_id, Question.page, func.count(Question.id))
                .where(
                    Question.course_id == course_id, Question.author_id == user_id, Question.document_id.is_not(None)
                )
                .group_by(Question.document_id, Question.page)
            )
        ).all()
    )
    # questions without a slide count towards the slide their cluster maps to
    for doc, page, n in (
        await db.execute(
            select(Cluster.document_id, Cluster.page, func.count(Question.id))
            .join(Question, Question.cluster_id == Cluster.id)
            .where(
                Question.course_id == course_id,
                Question.author_id == user_id,
                Question.document_id.is_(None),
                Cluster.document_id.is_not(None),
            )
            .group_by(Cluster.document_id, Cluster.page)
        )
    ).all():
        asked[(doc, page)] = asked.get((doc, page), 0) + n
    out = {}
    for t in topics:
        ref = t.refs[0] if t.refs else {}
        base = (levels.get(t.name, 2.0) - 1) / 4  # level 1..5 -> 0..1
        penalty = 0.15 * asked.get((ref.get("document_id"), ref.get("page")), 0)
        out[t.id] = round(max(0.0, min(1.0, base - penalty)), 2)
    return out


async def knowledge_map(db: AsyncSession, course: Course, user_id: int) -> dict:
    topics = await build_knowledge_map(db, course)
    m = await mastery(db, course.id, user_id, topics)
    # Weak = below the untouched default (0.25): the student struggled in exercises or asked about it.
    weak = {t.id for t in topics if m[t.id] < WEAK_MASTERY}
    nodes = []
    for t in topics:
        missing = [p for p in t.prerequisites if p in weak]
        nodes.append(
            {
                "id": t.id,
                "name": t.name,
                "chapter": t.description,
                "order": t.order,
                "exam_relevance": t.exam_relevance,
                "mastery": m[t.id],
                "prerequisites": t.prerequisites,
                "missing_foundation": missing if t.id in weak else [],
                "ref": t.refs[0] if t.refs else None,
            }
        )
    return {"nodes": nodes}


# --- exam countdown plan -----------------------------------------------------------------


async def study_plan(db: AsyncSession, course: Course, user_id: int, today: date | None = None) -> dict:
    today = today or datetime.now(UTC).date()
    exam_day = course.exam_date.date() if course.exam_date else today + timedelta(days=28)
    days_left = max(1, (exam_day - today).days)
    graph = (await knowledge_map(db, course, user_id))["nodes"]
    by_id = {n["id"]: n for n in graph}

    def need(n: dict) -> float:
        return (0.3 + n["exam_relevance"]) * (1.0 - n["mastery"])

    # Weak prerequisites first (they unlock the rest), then by need.
    ranked = sorted(graph, key=lambda n: -need(n))
    ordered, seen = [], set()
    for node in ranked:
        for pid in node["missing_foundation"]:
            if pid not in seen and pid in by_id:
                ordered.append(by_id[pid])
                seen.add(pid)
        if node["id"] not in seen:
            ordered.append(node)
            seen.add(node["id"])
    ordered = [n for n in ordered if need(n) > 0.05]

    study_days = max(1, days_left - 1)  # last day: mock exam
    per_day = max(1, -(-len(ordered) // study_days))  # ceil
    days = []
    for i in range(study_days):
        new = ordered[i * per_day : (i + 1) * per_day]
        # spaced review of what was learned 3 and 7 days earlier
        review = [
            t for back in (3, 7) if i - back >= 0 for t in ordered[(i - back) * per_day : (i - back + 1) * per_day]
        ]
        if not new and not review:
            continue
        days.append(
            {
                "date": (today + timedelta(days=i)).isoformat(),
                "learn": [{"id": t["id"], "name": t["name"], "ref": t["ref"]} for t in new],
                "review": [{"id": t["id"], "name": t["name"]} for t in review],
                "flashcards": 15 if new else 25,
            }
        )
        if len(days) >= 21:
            break
    days.append(
        {
            "date": (exam_day - timedelta(days=1)).isoformat(),
            "learn": [],
            "review": [],
            "flashcards": 30,
            "mock_exam": True,
        }
    )
    return {"exam_date": exam_day.isoformat(), "days_left": days_left, "topics_open": len(ordered), "days": days}
