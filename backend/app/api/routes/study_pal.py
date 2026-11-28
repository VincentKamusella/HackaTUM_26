"""Study Pal API. Responses carry only the peer reply, the state and a source hint; the analysis stays server-side."""

from fastapi import APIRouter, HTTPException, status

from app.agents import study_pal
from app.api.deps import DB, CurrentUser, course_access
from app.core.ratelimit import rate_limit
from app.schemas import StudyPalReply, StudyPalStart

router = APIRouter(prefix="/courses/{course_id}/study-pal", tags=["study-pal"])


@router.post("", status_code=201, dependencies=[rate_limit("study-pal-start", 10)])
async def start(course_id: int, body: StudyPalStart, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    session, msg = await study_pal.start(
        db, course, user.id, body.topic, body.depth, body.language, body.document_id, body.page
    )
    return {**study_pal.public_turn(session, msg), "topic": body.topic, "depth": body.depth, "sources": msg.sources}


@router.post("/{session}", dependencies=[rate_limit("study-pal", 30)])
async def turn(course_id: int, session: str, body: StudyPalReply, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    try:
        msg = await study_pal.reply(db, course, user.id, session, body.text)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found") from exc
    except PermissionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This session has ended") from exc
    return study_pal.public_turn(session, msg)


@router.post("/{session}/end")
async def end(course_id: int, session: str, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    try:
        return await study_pal.end(db, course, user.id, session)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found") from exc


@router.get("/{session}")
async def get(course_id: int, session: str, user: CurrentUser, db: DB):
    """Reload a session: transcript and state, plus the summary once it has ended."""
    await course_access(db, user, course_id)
    try:
        rows = await study_pal.history(db, course_id, user.id, session)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found") from exc
    setup, state = rows[0].meta["setup"], study_pal._state(rows)
    return {
        "session_id": session,
        "topic": setup["topic"],
        "depth": setup["depth"],
        "state": state.get("state", "listen"),
        "transcript": study_pal.transcript(rows),
        "sources": study_pal.public_sources(setup),
        "summary": state.get("summary"),
    }
