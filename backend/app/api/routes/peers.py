from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app.api.deps import DB, CurrentUser, course_access
from app.api.routes.exercises import _exercise
from app.core.ratelimit import rate_limit
from app.models import StudyGroupOptIn
from app.services import llm
from app.services.peer_service import ALLOWED_IMAGE_TYPES, MAX_IMAGE_BYTES, analyze_photo, study_matches

router = APIRouter(tags=["peers"])


@router.post("/exercises/{exercise_id}/photo", dependencies=[rate_limit("photo", 5)])
async def photo_feedback(exercise_id: int, user: CurrentUser, db: DB, file: Annotated[UploadFile, File()]):
    """Photo error analysis: first wrong step of a handwritten solution, without revealing the solution."""
    exercise = await _exercise(db, user, exercise_id)
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Please upload a photo (JPEG, PNG, WebP)")
    data = await file.read()
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Photo too large (max. 5 MB)")
    if not llm.enabled():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Photo analysis needs a model: configure AWS Bedrock or ANTHROPIC_API_KEY",
        )
    result = await analyze_photo(exercise, data, file.content_type)
    if result is None:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Analysis failed, please try again")
    return result


class OptIn(BaseModel):
    note: str = Field(default="", max_length=200)


@router.get("/courses/{course_id}/study-groups")
async def my_study_group(course_id: int, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    optin = await db.scalar(
        select(StudyGroupOptIn).where(StudyGroupOptIn.user_id == user.id, StudyGroupOptIn.course_id == course_id)
    )
    if optin is None:
        return {"opted_in": False, "matches": []}
    return {"opted_in": True, "note": optin.note, "matches": await study_matches(db, course, user)}


@router.post("/courses/{course_id}/study-groups/opt-in")
async def opt_in(course_id: int, body: OptIn, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    optin = await db.scalar(
        select(StudyGroupOptIn).where(StudyGroupOptIn.user_id == user.id, StudyGroupOptIn.course_id == course_id)
    )
    if optin is None:
        db.add(StudyGroupOptIn(user_id=user.id, course_id=course_id, note=body.note))
    else:
        optin.note = body.note
    await db.commit()
    return await my_study_group(course_id, user, db)


@router.delete("/courses/{course_id}/study-groups/opt-in", status_code=204)
async def opt_out(course_id: int, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    await db.execute(
        delete(StudyGroupOptIn).where(StudyGroupOptIn.user_id == user.id, StudyGroupOptIn.course_id == course_id)
    )
    await db.commit()
