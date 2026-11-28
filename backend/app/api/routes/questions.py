"""Private questions to the teaching team.

A student's question is visible to the student and (anonymously) to staff, never to other
students. Staff reply directly; every question also feeds the anonymous problem clusters.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import tutor
from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.core.events import hub
from app.core.ratelimit import rate_limit
from app.models import Cluster, ClusterComment, Document, Notification, Question, User
from app.schemas import QuestionIn, QuestionOut, RelatedProblem, StaffReplyIn
from app.services.clustering_service import assign_question, question_embedding
from app.services.rag_service import source_label

router = APIRouter(tags=["questions"])

RELATED_THRESHOLD = 0.45


async def _labels(db: AsyncSession, questions: list[Question]) -> dict[int, str]:
    doc_ids = {q.document_id for q in questions if q.document_id}
    if not doc_ids:
        return {}
    docs = {d.id: d for d in (await db.scalars(select(Document).where(Document.id.in_(doc_ids)))).all()}
    return {
        q.id: source_label(
            docs[q.document_id].kind, q.page or 1, docs[q.document_id].lecture_number, docs[q.document_id].title
        )
        for q in questions
        if q.document_id in docs
    }


async def serialize(db: AsyncSession, user: User, questions: list[Question]) -> list[QuestionOut]:
    labels = await _labels(db, questions)
    return [
        QuestionOut(
            id=q.id,
            text=q.text,
            context=q.context,
            document_id=q.document_id,
            page=q.page,
            source_label=labels.get(q.id),
            urgency=q.urgency,
            status=q.status,
            cluster_id=q.cluster_id,
            is_mine=q.author_id == user.id,
            tutor_answer=q.tutor_answer,
            staff_reply=q.staff_reply,
            replied_at=q.replied_at,
            created_at=q.created_at,
        )
        for q in questions
    ]


async def _question(db: AsyncSession, user: User, question_id: int) -> tuple[Question, bool]:
    """The question plus whether the user is staff. Students may only access their own questions."""
    question = await db.get(Question, question_id)
    if not question:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Question not found")
    await course_access(db, user, question.course_id)
    staff = is_staff_role(await get_course_role(db, user, question.course_id))
    if not staff and question.author_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Question not found")
    return question, staff


@router.post(
    "/courses/{course_id}/questions",
    response_model=QuestionOut,
    status_code=201,
    dependencies=[rate_limit("question", 20)],
)
async def create_question(course_id: int, body: QuestionIn, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    if body.document_id:
        document = await db.get(Document, body.document_id)
        if not document or document.course_id != course_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    text = body.text.strip()
    question = Question(
        course_id=course_id,
        author_id=user.id,
        text=text,
        context=body.context,
        document_id=body.document_id,
        page=body.page if body.document_id else None,
        urgency=body.urgency,
        embedding=await question_embedding(db, course_id, text, document_id=body.document_id, page=body.page),
    )
    if body.with_answer:
        result = await tutor.answer(db, course, text, user_id=user.id)
        question.tutor_answer = {k: result[k] for k in ("answer", "sources", "covered", "homework_mode", "engine")}
    db.add(question)
    await db.commit()
    cluster = await assign_question(db, question)
    out = (await serialize(db, user, [question]))[0]
    await hub.broadcast(course_id, "question.created", {"id": question.id}, staff_only=True)
    await hub.broadcast(course_id, "cluster.updated", {"id": cluster.id})
    return out


@router.get("/courses/{course_id}/questions", response_model=list[QuestionOut])
async def list_questions(
    course_id: int,
    user: CurrentUser,
    db: DB,
    status_: str | None = Query(default=None, alias="status", pattern="^(open|answered)$"),
    cluster_id: int | None = None,
    limit: int = 100,
):
    """Students get their own questions; staff get the anonymous inbox of the whole course."""
    await course_access(db, user, course_id)
    staff = is_staff_role(await get_course_role(db, user, course_id))
    stmt = select(Question).where(Question.course_id == course_id)
    if not staff:
        stmt = stmt.where(Question.author_id == user.id)
    if status_:
        stmt = stmt.where(Question.status == status_)
    if cluster_id is not None:
        stmt = stmt.where(Question.cluster_id == cluster_id)
    order = (Question.urgency == "high").desc() if staff else Question.id.desc()
    questions = (await db.scalars(stmt.order_by(order, Question.id.desc()).limit(min(limit, 500)))).all()
    return await serialize(db, user, list(questions))


@router.get("/courses/{course_id}/questions/related", response_model=list[RelatedProblem])
async def related_problems(course_id: int, user: CurrentUser, db: DB, text: str = Query(min_length=5)):
    """While typing: open problem clusters on the same topic, so students can join the discussion."""
    await course_access(db, user, course_id)
    distance = Cluster.centroid.cosine_distance(await question_embedding(db, course_id, text))
    comments = (
        select(func.count(ClusterComment.id))
        .where(ClusterComment.cluster_id == Cluster.id)
        .correlate(Cluster)
        .scalar_subquery()
    )
    rows = (
        await db.execute(
            select(Cluster, comments.label("comments"), distance.label("d"))
            .where(Cluster.course_id == course_id, Cluster.status == "open")
            .order_by(distance)
            .limit(3)
        )
    ).all()
    return [
        RelatedProblem(id=c.id, title=c.title, size=c.size, comment_count=n, score=round(1 - float(d), 3))
        for c, n, d in rows
        if 1 - float(d) >= RELATED_THRESHOLD
    ]


@router.post("/questions/{question_id}/reply", response_model=QuestionOut)
async def reply(question_id: int, body: StaffReplyIn, user: CurrentUser, db: DB):
    """Staff answer a private question; only the (unknown) author is notified."""
    question, staff = await _question(db, user, question_id)
    if not staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the teaching team can reply")
    question.staff_reply = body.text.strip()
    question.replied_by = user.id
    question.replied_at = datetime.now(UTC)
    question.status = "answered"
    if question.author_id:
        db.add(
            Notification(
                user_id=question.author_id,
                course_id=question.course_id,
                question_id=question.id,
                text=f"The teaching team answered your question: {question.text[:80]}",
            )
        )
    await db.commit()
    if question.author_id:
        await hub.broadcast(question.course_id, "question.answered", {"id": question.id}, user_id=question.author_id)
    return (await serialize(db, user, [question]))[0]


@router.patch("/questions/{question_id}", response_model=QuestionOut)
async def set_status(
    question_id: int, user: CurrentUser, db: DB, status_: str = Query(alias="status", pattern="^(open|answered)$")
):
    question, staff = await _question(db, user, question_id)
    if not staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the teaching team can change the status")
    question.status = status_
    await db.commit()
    return (await serialize(db, user, [question]))[0]


@router.delete("/questions/{question_id}", status_code=204)
async def delete_question(question_id: int, user: CurrentUser, db: DB):
    question, _ = await _question(db, user, question_id)
    course_id = question.course_id
    await db.delete(question)
    await db.commit()
    await hub.broadcast(course_id, "question.deleted", {"id": question_id}, staff_only=True)
