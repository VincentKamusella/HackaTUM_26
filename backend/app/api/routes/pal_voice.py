"""Spoken Study Pal: the browser talks to the OpenAI realtime model; these routes mint its session, run the
silent check per spoken turn (the model's `check_explanation` tool) and store what was said in the chat."""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.agents import study_pal
from app.api.deps import DB, CurrentUser, course_access
from app.core.ratelimit import rate_limit
from app.schemas import TutorMessageOut
from app.services import realtime

router = APIRouter(prefix="/courses/{course_id}/tutor/study-pal/voice", tags=["chatbot"])


class VoiceSession(BaseModel):
    session: str = Field(max_length=64)


class VoiceTurn(BaseModel):
    session: str = Field(max_length=64)
    text: str = Field(min_length=1, max_length=4000)
    question_id: int | None = None  # the student's words, already stored as soon as they were heard (/note)


class VoiceNote(BaseModel):
    session: str = Field(max_length=64)
    role: str = Field(pattern="^(user|assistant)$")
    text: str = Field(min_length=1, max_length=4000)


class VoiceSaid(BaseModel):
    message_id: int
    text: str = Field(default="", max_length=4000)


@router.get("")
async def available(course_id: int, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    return {"enabled": realtime.enabled()}


@router.post("/session", dependencies=[rate_limit("study-pal-voice", 6)])
async def voice_session(course_id: int, body: VoiceSession, user: CurrentUser, db: DB):
    """A short-lived secret for one voice session on the chat's running Study Pal round."""
    course = await course_access(db, user, course_id)
    try:
        rows = await study_pal.history(db, course.id, user.id, body.session)
    except LookupError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start Study Pal in this chat first") from exc
    if any((m.meta or {}).get("state") == "ended" for m in rows):
        raise HTTPException(status.HTTP_409_CONFLICT, "This Study Pal session has ended; start a new one")
    try:
        return await realtime.mint(
            instructions=study_pal.voice_instructions(rows), tools=[study_pal.VOICE_TOOL], user_id=user.id
        )
    except RuntimeError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.post("/turn", dependencies=[rate_limit("tutor", 20)])
async def voice_turn(course_id: int, body: VoiceTurn, user: CurrentUser, db: DB):
    """The voice model's check_explanation call: analyse the spoken turn, pick the move, keep the record."""
    course = await course_access(db, user, course_id)
    try:
        msg = await study_pal.reply(
            db, course, user.id, body.session, body.text, voice=True, question_id=body.question_id
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start Study Pal in this chat first") from exc
    except PermissionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This Study Pal session has ended; start a new one") from exc
    return {
        "message_id": msg.id,
        "question_id": (msg.meta or {}).get("question_id"),
        "state": (msg.meta or {}).get("state"),
        "guide": study_pal.voice_guide(msg),  # goes to the voice model only; the page never shows it
    }


@router.post("/said", response_model=TutorMessageOut)
async def voice_said(course_id: int, body: VoiceSaid, user: CurrentUser, db: DB):
    """What the voice model really said for a turn, as heard in its transcript."""
    course = await course_access(db, user, course_id)
    try:
        return await study_pal.voice_said(db, course.id, user.id, body.message_id, body.text)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post("/note", response_model=TutorMessageOut, dependencies=[rate_limit("study-pal-note", 60)])
async def voice_note(course_id: int, body: VoiceNote, user: CurrentUser, db: DB):
    """A spoken sentence without a check (the student's or Study Pal's), so the chat shows everything that was said."""
    course = await course_access(db, user, course_id)
    try:
        return await study_pal.voice_note(db, course, user.id, body.session, body.role, body.text)
    except LookupError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start Study Pal in this chat first") from exc
    except PermissionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This Study Pal session has ended; start a new one") from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
