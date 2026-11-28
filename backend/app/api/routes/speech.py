from fastapi import APIRouter, HTTPException, UploadFile, status
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, course_access
from app.core.ratelimit import rate_limit
from app.models import ConceptNode
from app.services import speech

router = APIRouter(tags=["speech"])

MAX_BYTES = 10 * 1024 * 1024  # about 10 minutes of opus audio


@router.post("/courses/{course_id}/speech/transcribe", dependencies=[rate_limit("transcribe", 30)])
async def transcribe(course_id: int, audio: UploadFile, user: CurrentUser, db: DB, language: str | None = None) -> dict:
    """Mic buttons: recorded audio in, text out. Course concept titles steer the spelling of technical terms."""
    await course_access(db, user, course_id)
    data = await audio.read()
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No audio received")
    if len(data) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Recording too long")
    titles = (
        await db.scalars(select(ConceptNode.title).where(ConceptNode.course_id == course_id).order_by(ConceptNode.order).limit(40))
    ).all()
    try:
        text = await speech.transcribe(data, language or None, ", ".join(titles))
    except Exception as exc:  # undecodable audio or model failure
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Could not transcribe the recording") from exc
    return {"text": text}
