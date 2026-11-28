from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.core.events import hub
from app.models import Chunk, Document, Question, User, Vote
from app.schemas import QuestionIn, QuestionOut, SimilarQuestion
from app.services.embedding_service import embed
from app.services.rag_service import answer_question, source_label

router = APIRouter(tags=["questions"])

SIMILAR_THRESHOLD = 0.4
MARKER_TEXT = "Hier verstehe ich nichts"


def _vote_count():
    return select(func.count(Vote.id)).where(Vote.question_id == Question.id).correlate(Question).scalar_subquery()


async def _labels(db: AsyncSession, questions: list[Question]) -> dict[int, str]:
    doc_ids = {q.document_id for q in questions if q.document_id}
    if not doc_ids:
        return {}
    docs = {d.id: d for d in (await db.scalars(select(Document).where(Document.id.in_(doc_ids)))).all()}
    return {
        q.id: source_label(docs[q.document_id].kind, q.page or 1, docs[q.document_id].lecture_number,
                           docs[q.document_id].title)
        for q in questions if q.document_id in docs
    }


async def serialize(db: AsyncSession, user: User, questions: list[Question]) -> list[QuestionOut]:
    if not questions:
        return []
    ids = [q.id for q in questions]
    counts = dict((await db.execute(
        select(Vote.question_id, func.count(Vote.id)).where(Vote.question_id.in_(ids)).group_by(Vote.question_id)
    )).all())
    mine = set(await db.scalars(select(Vote.question_id).where(Vote.question_id.in_(ids), Vote.user_id == user.id)))
    labels = await _labels(db, questions)
    return [
        QuestionOut(
            id=q.id, text=q.text, context=q.context, document_id=q.document_id, page=q.page,
            source_label=labels.get(q.id), urgency=q.urgency, is_marker=q.is_marker, status=q.status,
            cluster_id=q.cluster_id, votes=counts.get(q.id, 0), has_voted=q.id in mine,
            is_mine=q.author_id == user.id, tutor_answer=q.tutor_answer, created_at=q.created_at,
        )
        for q in questions
    ]


async def _page_context(db: AsyncSession, document_id: int, page: int) -> tuple[str, str]:
    """Heading and text of a slide, used to embed markers/questions attached to that slide."""
    rows = (await db.execute(
        select(Chunk.heading, Chunk.text).where(Chunk.document_id == document_id, Chunk.page == page)
        .order_by(Chunk.chunk_index)
    )).all()
    if not rows:
        return "", ""
    return rows[0][0], " ".join(text for _, text in rows)


@router.post("/courses/{course_id}/questions", response_model=QuestionOut, status_code=201)
async def create_question(course_id: int, body: QuestionIn, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    heading, page_text = "", ""
    if body.document_id:
        document = await db.get(Document, body.document_id)
        if not document or document.course_id != course_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Dokument nicht gefunden")
        heading, page_text = await _page_context(db, body.document_id, body.page or 1)

    text = body.text.strip()
    if body.is_marker:
        if not body.document_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Markierungen brauchen eine Folie")
        text = f"{MARKER_TEXT}: {heading}" if not text else text
        embed_text = f"{heading} {page_text[:500]}"
    else:
        if len(text) < 5:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Bitte formuliere die Frage etwas genauer")
        embed_text = f"{text} {heading}".strip()

    question = Question(
        course_id=course_id, author_id=user.id, text=text, context="slide" if body.document_id else body.context,
        document_id=body.document_id, page=body.page if body.document_id else None, urgency=body.urgency,
        is_marker=body.is_marker, embedding=embed(embed_text),
    )
    if body.with_answer and not body.is_marker:
        result = await answer_question(db, course, text)
        question.tutor_answer = {k: result[k] for k in ("answer", "sources", "covered", "homework_mode", "engine")}
    db.add(question)
    await db.commit()
    out = (await serialize(db, user, [question]))[0]
    await hub.broadcast(course_id, "question.created", {"id": question.id, "is_marker": question.is_marker,
                                                        "document_id": question.document_id, "page": question.page})
    return out


@router.get("/courses/{course_id}/questions", response_model=list[QuestionOut])
async def list_questions(
    course_id: int, user: CurrentUser, db: DB,
    sort: str = Query(default="top", pattern="^(top|new)$"),
    document_id: int | None = None, page: int | None = None,
    mine: bool = False, include_markers: bool = False, cluster_id: int | None = None, limit: int = 100,
):
    await course_access(db, user, course_id)
    stmt = select(Question).where(Question.course_id == course_id)
    if not include_markers:
        stmt = stmt.where(Question.is_marker.is_(False))
    if document_id is not None:
        stmt = stmt.where(Question.document_id == document_id)
    if page is not None:
        stmt = stmt.where(Question.page == page)
    if mine:
        stmt = stmt.where(Question.author_id == user.id)
    if cluster_id is not None:
        stmt = stmt.where(Question.cluster_id == cluster_id)
    order = (_vote_count().desc(), Question.id.desc()) if sort == "top" else (Question.id.desc(),)
    questions = (await db.scalars(stmt.order_by(*order).limit(min(limit, 500)))).all()
    return await serialize(db, user, list(questions))


@router.get("/courses/{course_id}/questions/similar", response_model=list[SimilarQuestion])
async def similar_questions(course_id: int, user: CurrentUser, db: DB, text: str = Query(min_length=5)):
    """Suggest existing questions to upvote instead of asking a duplicate."""
    await course_access(db, user, course_id)
    distance = Question.embedding.cosine_distance(embed(text))
    rows = (await db.execute(
        select(Question, distance.label("d"))
        .where(Question.course_id == course_id, Question.is_marker.is_(False))
        .order_by(distance).limit(5)
    )).all()
    candidates = [(q, 1 - float(d)) for q, d in rows if 1 - float(d) >= SIMILAR_THRESHOLD]
    serialized = {o.id: o for o in await serialize(db, user, [q for q, _ in candidates])}
    return [
        SimilarQuestion(id=q.id, text=q.text, votes=serialized[q.id].votes, score=round(score, 3),
                        has_voted=serialized[q.id].has_voted)
        for q, score in candidates
    ]


@router.post("/questions/{question_id}/vote", response_model=QuestionOut)
async def toggle_vote(question_id: int, user: CurrentUser, db: DB):
    question = await db.get(Question, question_id)
    if not question:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Frage nicht gefunden")
    await course_access(db, user, question.course_id)
    existing = await db.scalar(select(Vote).where(and_(Vote.question_id == question_id, Vote.user_id == user.id)))
    if existing:
        await db.delete(existing)
    else:
        db.add(Vote(question_id=question_id, user_id=user.id))
    await db.commit()
    out = (await serialize(db, user, [question]))[0]
    await hub.broadcast(question.course_id, "question.voted", {"id": question.id, "votes": out.votes})
    return out


@router.patch("/questions/{question_id}", response_model=QuestionOut)
async def set_status(question_id: int, user: CurrentUser, db: DB, status_: str = Query(alias="status",
                     pattern="^(open|answered)$")):
    question = await db.get(Question, question_id)
    if not question:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Frage nicht gefunden")
    await course_access(db, user, question.course_id, staff=True)
    question.status = status_
    await db.commit()
    return (await serialize(db, user, [question]))[0]


@router.delete("/questions/{question_id}", status_code=204)
async def delete_question(question_id: int, user: CurrentUser, db: DB):
    question = await db.get(Question, question_id)
    if not question:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Frage nicht gefunden")
    role = await get_course_role(db, user, question.course_id)
    if question.author_id != user.id and not (role and is_staff_role(role)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Nur eigene Fragen löschen")
    await db.delete(question)
    await db.commit()
    await hub.broadcast(question.course_id, "question.deleted", {"id": question_id})
