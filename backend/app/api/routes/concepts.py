"""Concept map: map view, solution upload with error diagnosis, check questions, research import."""

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.core.ratelimit import rate_limit
from app.models import ConceptNode, ExamTask
from app.services import concept_map as cm
from app.services import llm

router = APIRouter(tags=["concept map"])

UPLOAD_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}
MAX_UPLOAD = 8 * 1024 * 1024


class AnswerIn(BaseModel):
    answer: str = Field(min_length=1, max_length=2000)


class ReflectIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


async def _node(db: DB, user: CurrentUser, node_id: int) -> tuple[ConceptNode, object]:
    node = await db.get(ConceptNode, node_id)
    if not node:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Node not found")
    return node, await course_access(db, user, node.course_id)


@router.get("/courses/{course_id}/concept-map")
async def get_map(course_id: int, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    staff = is_staff_role(await get_course_role(db, user, course_id) or "")
    data = await cm.concept_map(db, course, user.id, staff=staff)
    if not staff and not data["approved"]:  # a research draft stays hidden until the lecturer approves it
        return {"nodes": [], "edges": [], "roots": [], "approved": False}
    return data


@router.get("/courses/{course_id}/concept-map/samples")
async def samples(course_id: int, user: CurrentUser, db: DB):
    """Prepared demo solutions per old-exam task (labelled as samples in the UI)."""
    from sqlalchemy import select

    from app.seed.demo import samples_for

    course = await course_access(db, user, course_id)
    by_number = samples_for(course.code)
    tasks = (await db.scalars(select(ExamTask).where(ExamTask.course_id == course.id))).all()
    return {str(t.id): by_number.get(t.number, []) for t in tasks}


@router.get("/concepts/{node_id}")
async def get_node(node_id: int, user: CurrentUser, db: DB):
    node, course = await _node(db, user, node_id)
    return await cm.node_detail(db, course, user.id, node)


@router.post("/exam-tasks/{task_id}/diagnose", dependencies=[rate_limit("diagnose", 10)])
async def diagnose(
    task_id: int,
    user: CurrentUser,
    db: DB,
    text: Annotated[str, Form()] = "",
    label: Annotated[str, Form()] = "",
    file: Annotated[UploadFile | None, File()] = None,
):
    """Upload a worked solution (text, photo or PDF); returns the wrong step and the root cause on the map."""
    task = await db.get(ExamTask, task_id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exam task not found")
    course = await course_access(db, user, task.course_id)
    data, media_type = None, ""
    if file is not None and file.filename:
        media_type = file.content_type or ""
        if media_type not in UPLOAD_TYPES:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Upload a photo (JPEG, PNG, WebP) or a PDF")
        data = await file.read()
        if len(data) > MAX_UPLOAD:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large (max 8 MB)")
    if not data and not text.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Paste your steps or upload a file")
    try:
        return await cm.diagnose(
            db, course, user.id, task, label=label or None, text=text[:8000], file=data, media_type=media_type
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


@router.post("/concepts/{node_id}/check", dependencies=[rate_limit("concept-check", 30)])
async def check(node_id: int, body: AnswerIn, user: CurrentUser, db: DB):
    node, course = await _node(db, user, node_id)
    try:
        return await cm.check_answer(db, course, user.id, node, body.answer)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post("/concepts/{node_id}/reflect")
async def reflect(node_id: int, body: ReflectIn, user: CurrentUser, db: DB):
    node, course = await _node(db, user, node_id)
    await cm.reflect(db, course, user.id, node, body.text)
    return {"ok": True}


@router.post("/courses/{course_id}/concept-map/import")
async def import_map(course_id: int, spec: cm.MapSpec, user: CurrentUser, db: DB):
    """Staff: replace the map with a validated spec (e.g. edited by hand)."""
    course = await course_access(db, user, course_id, staff=True)
    return {"nodes": await cm.load_spec(db, course, spec, source="lecturer")}


@router.post("/courses/{course_id}/concept-map/research", dependencies=[rate_limit("concept-research", 3)])
async def from_research(course_id: int, bundle: cm.ResearchBundle, user: CurrentUser, db: DB):
    """Staff: build a draft map from the research agent's bundle. Students see it after approval."""
    course = await course_access(db, user, course_id, staff=True)
    if not llm.enabled():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Building a map needs Claude (ANTHROPIC_API_KEY)")
    spec = await cm.build_spec(bundle)
    if spec is None:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Claude did not return a valid map; try again")
    return {"nodes": await cm.load_spec(db, course, spec, source="research"), "approved": False}


@router.post("/courses/{course_id}/concept-map/approve")
async def approve(course_id: int, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id, staff=True)
    from sqlalchemy import update

    await db.execute(
        update(ConceptNode)
        .where(ConceptNode.course_id == course.id, ConceptNode.status != "proposed")  # proposals need their own review
        .values(approved=True)
    )
    await db.commit()
    return {"approved": True}
