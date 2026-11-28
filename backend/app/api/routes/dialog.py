from fastapi import APIRouter, HTTPException, status

from app.api.deps import DB, CurrentUser, course_access
from app.core.ratelimit import rate_limit
from app.schemas import DialogReply, DialogStart, TutorMessageOut
from app.services import dialog_service

router = APIRouter(prefix="/courses/{course_id}/dialog", tags=["dialog"])


@router.post("", status_code=201, dependencies=[rate_limit("dialog-start", 10)])
async def start_dialog(course_id: int, body: DialogStart, user: CurrentUser, db: DB):
    """Feynman mode or oral exam simulator."""
    course = await course_access(db, user, course_id)
    session, message = await dialog_service.start(db, course, user.id, body.mode, body.topic)
    return {"session": session, "message": TutorMessageOut.model_validate(message)}


@router.post("/{session}", response_model=TutorMessageOut, dependencies=[rate_limit("dialog", 30)])
async def reply(course_id: int, session: str, body: DialogReply, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    try:
        return await dialog_service.reply(db, course, user.id, session, body.text)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sitzung nicht gefunden") from exc


@router.get("/{session}/summary")
async def summary(course_id: int, session: str, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    try:
        return await dialog_service.summary(db, course, user.id, session)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sitzung nicht gefunden") from exc
