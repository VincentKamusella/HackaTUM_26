"""Error-analysis agent: analyse an uploaded solution, demo cases, results, and the map-growth review."""

from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel

from app.agents import error_analysis
from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.core.ratelimit import rate_limit
from app.models import ExamTask
from app.models.analysis import ErrorAnalysis
from app.services import concept_growth

router = APIRouter(tags=["error analysis"])

UPLOAD_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}
MAX_UPLOAD = 8 * 1024 * 1024
MAX_FILES = 4


async def _read(files: list[UploadFile] | None) -> list[tuple[bytes, str]]:
    out = []
    for f in (files or [])[:MAX_FILES]:
        if not f.filename:
            continue
        media_type = f.content_type or ""
        if media_type not in UPLOAD_TYPES:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Upload photos (JPEG, PNG, WebP) or PDFs")
        data = await f.read()
        if len(data) > MAX_UPLOAD:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large (max 8 MB)")
        out.append((data, media_type))
    return out


async def _run(coro):
    try:
        return await coro
    except RuntimeError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post("/exam-tasks/{task_id}/analyse", dependencies=[rate_limit("analyse", 6)])
async def analyse_task(
    task_id: int,
    user: CurrentUser,
    db: DB,
    text: Annotated[str, Form()] = "",
    files: Annotated[list[UploadFile] | None, File()] = None,
):
    """Analyse a solution to an old-exam task (typed steps and/or photos/PDF)."""
    task = await db.get(ExamTask, task_id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exam task not found")
    course = await course_access(db, user, task.course_id)
    data = await _read(files)
    if not data and not text.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Paste your steps or upload a file")
    return await _run(error_analysis.analyse(db, course, user.id, task=task, student_text=text[:8000], files=data))


@router.post("/courses/{course_id}/analyses", dependencies=[rate_limit("analyse", 6)])
async def analyse_free(
    course_id: int,
    user: CurrentUser,
    db: DB,
    task_text: Annotated[str, Form()] = "",
    text: Annotated[str, Form()] = "",
    files: Annotated[list[UploadFile] | None, File()] = None,
):
    """Analyse any task (tutorial sheet, other old exam): task and solution as text and/or photos/PDF."""
    course = await course_access(db, user, course_id)
    data = await _read(files)
    if not data and not (task_text.strip() and text.strip()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Upload the task and your solution, or paste both")
    return await _run(
        error_analysis.analyse(db, course, user.id, task_text=task_text[:8000], student_text=text[:8000], files=data)
    )


@router.post("/courses/{course_id}/analyses/demo/{case}")
async def analyse_demo(course_id: int, case: Literal["kinematics", "thermodynamics"], user: CurrentUser, db: DB):
    """Worked demo case (works offline): gear pair or rocket turbine."""
    course = await course_access(db, user, course_id)
    return await _run(error_analysis.analyse_demo(db, course, user.id, case))


@router.get("/courses/{course_id}/analyses/latest")
async def latest_analysis(course_id: int, task_id: int, user: CurrentUser, db: DB):
    """The signed-in student's newest analysis of an old-exam task (for "See your analysis" links), or 404."""
    from sqlalchemy import select

    await course_access(db, user, course_id)
    row = await db.scalar(
        select(ErrorAnalysis)
        .where(ErrorAnalysis.course_id == course_id, ErrorAnalysis.user_id == user.id, ErrorAnalysis.task_id == task_id)
        .order_by(ErrorAnalysis.id.desc())
        .limit(1)
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No analysis for this task yet")
    return {"id": row.id, "status": row.status, "verified": row.verified, "created_at": row.created_at}


@router.get("/analyses/{analysis_id}")
async def get_analysis(analysis_id: int, user: CurrentUser, db: DB):
    row = await db.get(ErrorAnalysis, analysis_id)
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Analysis not found")
    await course_access(db, user, row.course_id)
    if row.user_id != user.id and not is_staff_role(await get_course_role(db, user, row.course_id) or ""):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not your analysis")
    return error_analysis.result_json(row)


class ReviewIn(BaseModel):
    action: Literal["confirm", "reject", "merge"]
    into: int | None = None


@router.get("/courses/{course_id}/concept-proposals")
async def proposals(course_id: int, user: CurrentUser, db: DB):
    """Staff: nodes the error-analysis agent added to the map, most evidence first."""
    await course_access(db, user, course_id, staff=True)
    return await concept_growth.proposals(db, course_id)


@router.post("/courses/{course_id}/concept-proposals/{node_id}")
async def review(course_id: int, node_id: int, body: ReviewIn, user: CurrentUser, db: DB):
    """Staff: confirm, reject or merge a proposed node (human confirmation before the map changes for all)."""
    await course_access(db, user, course_id, staff=True)
    try:
        node = await concept_growth.review(db, course_id, node_id, body.action, body.into)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return {"id": node.id, "status": node.status, "merged_into_id": node.merged_into_id}
