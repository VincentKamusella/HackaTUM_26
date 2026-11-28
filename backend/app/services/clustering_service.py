"""Group student questions into topic clusters and map them to slides, chapters and learning goals.

Incremental assignment keeps the dashboard live; `recluster()` rebuilds all clusters with
average-linkage agglomerative clustering when the lecturer asks for it.
"""

import logging

import numpy as np
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Chunk, Cluster, Course, Document, Question, Vote
from app.services import llm
from app.services.embedding_service import embed, keywords, tokenize
from app.services.rag_service import best_topic_hit, course_idf, relevant_hits, retrieve, source_label

log = logging.getLogger(__name__)

URGENCY_WEIGHT = {"low": 0.7, "normal": 1.0, "high": 1.6}
GROUNDING_WEIGHT = 0.6  # share of the related slide's embedding mixed into a question embedding
RELABEL_SIZES = {2, 3, 5, 8, 13, 21}  # ask the LLM for a fresh label when a cluster reaches these sizes


def _normalize(vec) -> list[float]:
    arr = np.asarray(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    return (arr / norm).tolist() if norm else arr.tolist()


async def question_embedding(
    db: AsyncSession,
    course_id: int,
    text: str,
    *,
    document_id: int | None = None,
    page: int | None = None,
) -> list[float]:
    """Embed a question grounded in the course material.

    The question vector is mixed with the embedding of the slide it is attached to (or the best
    retrieved slide). Questions about the same slide then cluster together even when students
    phrase them with different words.
    """
    base = np.asarray(embed(text), dtype=np.float32)
    anchor = None
    if document_id:
        anchor = await db.scalar(
            select(Chunk.embedding)
            .where(Chunk.document_id == document_id, Chunk.page == (page or 1))
            .order_by(Chunk.chunk_index)
            .limit(1)
        )
    else:
        hits = relevant_hits(text, await retrieve(db, course_id, text, k=3), await course_idf(db, course_id))
        topic = best_topic_hit(hits)
        if topic:
            anchor = await db.scalar(select(Chunk.embedding).where(Chunk.id == topic.chunk_id))
    if anchor is not None:
        base = base + GROUNDING_WEIGHT * np.asarray(anchor, dtype=np.float32)
    return _normalize(base)


async def _members(db: AsyncSession, cluster_id: int) -> list[Question]:
    return list((await db.scalars(select(Question).where(Question.cluster_id == cluster_id))).all())


EXAM_SIMILARITY_FULL = 0.3  # centroid-to-exam-chunk similarity that counts as fully exam relevant


async def _exam_relevance(db: AsyncSession, course_id: int, centroid: list[float]) -> float:
    """How strongly the topic appears in old exams: best similarity of the (slide-grounded) centroid to exam chunks."""
    distance = Chunk.embedding.cosine_distance(centroid)
    best = await db.scalar(
        select(1 - distance)
        .join(Document, Document.id == Chunk.document_id)
        .where(Chunk.course_id == course_id, Document.kind == "exam")
        .order_by(distance)
        .limit(1)
    )
    return round(max(0.0, min(1.0, float(best) / EXAM_SIMILARITY_FULL)), 3) if best is not None else 0.0


async def _learning_goals(db: AsyncSession, document_id: int | None) -> list[str]:
    """Goal lines from the "Lernziele"/"Learning goals" slide of the lecture the cluster maps to."""
    if not document_id:
        return []
    texts = (
        await db.scalars(
            select(Chunk.text).where(
                Chunk.document_id == document_id,
                func.lower(Chunk.heading).regexp_match("^(lernziel|learning (goal|objective))"),
            )
        )
    ).all()
    return [ln.strip("-• ") for text in texts for ln in text.splitlines()[1:] if ln.strip()]


class ClusterLabel(BaseModel):
    title: str = Field(description="Short topic title in the course language, max 8 words")
    summary: str = Field(description="1-2 sentences: what exactly students struggle with")
    learning_objective: str = Field(description="The learning objective the cluster belongs to")
    misconception: str = Field(description="Typical misconception behind the questions, empty if none is visible")


async def _label(db: AsyncSession, course: Course, cluster: Cluster, members: list[Question]) -> None:
    texts = [q.text for q in members]
    heading = ""
    if cluster.document_id and cluster.page:
        heading = (
            await db.scalar(
                select(Chunk.heading)
                .where(Chunk.document_id == cluster.document_id, Chunk.page == cluster.page)
                .limit(1)
            )
            or ""
        )
    goals = await _learning_goals(db, cluster.document_id)
    result = await llm.structured(
        "Du analysierst anonyme Studierendenfragen für Lehrende. Fasse das gemeinsame Verständnisproblem präzise "
        "zusammen. Antworte auf Deutsch.",
        f"Kurs: {course.title}\nZugeordnete Folie: {heading}\n"
        "Lernziele der Vorlesung:\n"
        + "\n".join(f"- {g}" for g in goals)
        + "\n\nFragen:\n"
        + "\n".join(f"- {t}" for t in texts[:25]),
        ClusterLabel,
        effort="low",
    )
    if result is not None:
        cluster.title = result.title[:250]
        cluster.summary = result.summary
        cluster.learning_objective = result.learning_objective
        cluster.misconception = result.misconception
    else:
        real = [q.text for q in members if not q.is_marker] or texts
        terms = keywords(real, top=3)
        cluster.title = (heading or " · ".join(terms) or real[0][:60])[:250]
        n_markers = sum(q.is_marker for q in members)
        cluster.summary = f"{len(members) - n_markers} Fragen, {n_markers} Markierungen. Beispiel: „{real[0][:140]}“"
        topic = {t for t in tokenize(" ".join(real) + " " + heading) if len(t) >= 5}
        scored = sorted(goals, key=lambda g: -len(topic & set(tokenize(g))))
        cluster.learning_objective = scored[0] if scored and topic & set(tokenize(scored[0])) else heading
    cluster.labeled_size = len(members)


async def refresh_cluster(db: AsyncSession, course: Course, cluster: Cluster, *, force_label: bool = False) -> None:
    """Recompute centroid, slide mapping, stats and priority of a cluster."""
    members = await _members(db, cluster.id)
    if not members:
        await db.delete(cluster)
        return
    cluster.centroid = _normalize(np.mean([np.asarray(q.embedding) for q in members], axis=0))
    cluster.size = len(members)

    # Map to the slide most questions point at, else the best-matching chunk.
    attached = [(q.document_id, q.page) for q in members if q.document_id]
    if attached:
        cluster.document_id, cluster.page = max(set(attached), key=attached.count)
    else:
        hits = await retrieve(db, course.id, " ".join(q.text for q in members[:10]), k=4, kinds=["slides", "script"])
        topic = best_topic_hit(hits)
        if topic:
            cluster.document_id, cluster.page = topic.document_id, topic.page
    if cluster.document_id:
        doc = await db.get(Document, cluster.document_id)
        cluster.chapter = doc.title if doc else ""

    votes = await db.scalar(select(func.count(Vote.id)).where(Vote.question_id.in_([q.id for q in members]))) or 0
    cluster.exam_relevance = await _exam_relevance(db, course.id, cluster.centroid)
    urgency = float(np.mean([URGENCY_WEIGHT.get(q.urgency, 1.0) for q in members]))
    weight = sum(0.5 if q.is_marker else 1.0 for q in members) + votes
    cluster.priority = round(weight * urgency * (0.6 + cluster.exam_relevance), 2)

    if force_label or not cluster.title or (cluster.size in RELABEL_SIZES and cluster.size != cluster.labeled_size):
        await _label(db, course, cluster, members)


async def assign_question(db: AsyncSession, question: Question) -> Cluster:
    """Attach a new question to the nearest open cluster, or open a new one."""
    course = await db.get(Course, question.course_id)
    distance = Cluster.centroid.cosine_distance(question.embedding)
    row = (
        await db.execute(
            select(Cluster, distance.label("d"))
            .where(Cluster.course_id == question.course_id, Cluster.status == "open")
            .order_by(distance)
            .limit(1)
        )
    ).first()
    if row and 1 - float(row.d) >= get_settings().cluster_threshold:
        cluster = row.Cluster
    else:
        cluster = Cluster(course_id=question.course_id, title="", centroid=question.embedding)
        db.add(cluster)
        await db.flush()
    question.cluster_id = cluster.id
    await db.flush()
    await refresh_cluster(db, course, cluster)
    await db.commit()
    return cluster


def agglomerate(vectors: np.ndarray, threshold: float) -> list[list[int]]:
    """Average-linkage agglomerative clustering on cosine similarity; merge while similarity >= threshold."""
    clusters = [[i] for i in range(len(vectors))]
    if len(vectors) < 2:
        return clusters
    sim = vectors @ vectors.T
    while True:
        best, pair = threshold, None
        for a in range(len(clusters)):
            for b in range(a + 1, len(clusters)):
                s = float(sim[np.ix_(clusters[a], clusters[b])].mean())
                if s >= best:
                    best, pair = s, (a, b)
        if pair is None:
            return clusters
        a, b = pair
        clusters[a] += clusters.pop(b)


async def recluster(db: AsyncSession, course: Course) -> int:
    """Rebuild all open clusters from scratch. Addressed clusters keep their questions."""
    questions = list(
        (
            await db.scalars(
                select(Question)
                .outerjoin(Cluster, Cluster.id == Question.cluster_id)
                .where(Question.course_id == course.id, (Cluster.status == "open") | (Question.cluster_id.is_(None)))
            )
        ).all()
    )
    await db.execute(update(Question).where(Question.id.in_([q.id for q in questions])).values(cluster_id=None))
    old = (await db.scalars(select(Cluster).where(Cluster.course_id == course.id, Cluster.status == "open"))).all()
    for cluster in old:
        await db.delete(cluster)
    await db.flush()
    if not questions:
        await db.commit()
        return 0

    vectors = np.asarray([q.embedding for q in questions], dtype=np.float32)
    groups = agglomerate(vectors, get_settings().cluster_threshold)
    for group in groups:
        cluster = Cluster(course_id=course.id, title="", centroid=_normalize(vectors[group].mean(axis=0)))
        db.add(cluster)
        await db.flush()
        for idx in group:
            questions[idx].cluster_id = cluster.id
        await db.flush()
        await refresh_cluster(db, course, cluster, force_label=True)
    await db.commit()
    log.info("Reclustered %d questions into %d clusters", len(questions), len(groups))
    return len(groups)


def cluster_reference(cluster: Cluster, doc: Document | None) -> str | None:
    if not doc or not cluster.page:
        return None
    return source_label(doc.kind, cluster.page, doc.lecture_number, doc.title)
