from fastapi import APIRouter, Query
from sqlalchemy import delete, select

from app.agents import tutor
from app.api.deps import DB, CurrentUser, course_access
from app.core.ratelimit import rate_limit
from app.models import TutorMessage
from app.schemas import SearchHit, TutorAsk, TutorMessageOut
from app.services.rag_service import retrieve

router = APIRouter(prefix="/courses/{course_id}", tags=["tutor"])


@router.post("/tutor/ask", response_model=TutorMessageOut, dependencies=[rate_limit("tutor", 20)])
async def ask_tutor(course_id: int, body: TutorAsk, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    previous = await db.scalars(
        select(TutorMessage)
        .where(
            TutorMessage.course_id == course_id,
            TutorMessage.user_id == user.id,
            TutorMessage.session == body.session,
            TutorMessage.mode == "tutor",
        )
        .order_by(TutorMessage.id.desc())
        .limit(6)
    )
    history = [(m.role, m.content) for m in reversed(previous.all())]

    db.add(TutorMessage(course_id=course_id, user_id=user.id, session=body.session, role="user", content=body.question))
    result = await tutor.answer(
        db, course, body.question, user_id=user.id, history=history, style=body.style, persona=body.persona
    )
    reply = TutorMessage(
        course_id=course_id,
        user_id=user.id,
        session=body.session,
        role="assistant",
        content=result["answer"],
        sources=result["sources"],
        meta={
            k: result[k]
            for k in ("covered", "homework_mode", "verification", "engine", "topic", "research_used", "focus", "run_id")
        }
        | {"style": body.style, "persona": body.persona},
    )
    db.add(reply)
    await db.commit()
    return reply


@router.get("/tutor/history", response_model=list[TutorMessageOut])
async def tutor_history(course_id: int, user: CurrentUser, db: DB, session: str = "default"):
    await course_access(db, user, course_id)
    rows = await db.scalars(
        select(TutorMessage)
        .where(
            TutorMessage.course_id == course_id,
            TutorMessage.user_id == user.id,
            TutorMessage.session == session,
            TutorMessage.mode == "tutor",
        )
        .order_by(TutorMessage.id)
    )
    return rows.all()


@router.delete("/tutor/history", status_code=204)
async def clear_history(course_id: int, user: CurrentUser, db: DB, session: str = "default"):
    await course_access(db, user, course_id)
    await db.execute(
        delete(TutorMessage).where(
            TutorMessage.course_id == course_id,
            TutorMessage.user_id == user.id,
            TutorMessage.session == session,
            TutorMessage.mode == "tutor",
        )
    )
    await db.commit()


@router.get("/search", response_model=list[SearchHit])
async def search(course_id: int, user: CurrentUser, db: DB, q: str = Query(min_length=2), k: int = 8):
    """'Where did the professor say that?' – jump to slide/page."""
    await course_access(db, user, course_id)
    hits = await retrieve(db, course_id, q, k=min(k, 20))
    return [
        SearchHit(
            document_id=h.document_id,
            document_title=h.document_title,
            kind=h.kind,
            page=h.page,
            label=h.label,
            heading=h.heading,
            snippet=h.text[:300],
            score=round(h.score, 3),
        )
        for h in hits
    ]
