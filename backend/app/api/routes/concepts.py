"""Concept map: map view, solution upload with error diagnosis, check questions, research import."""

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.core.ratelimit import rate_limit
from app.models import ConceptNode, ConceptState, ExamTask
from app.services import concept_map as cm
from app.services import llm

router = APIRouter(tags=["concept map"])

UPLOAD_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}
MAX_UPLOAD = 8 * 1024 * 1024


class AnswerIn(BaseModel):
    answer: str = Field(min_length=1, max_length=2000)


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


@router.post("/courses/{course_id}/concept-map/reset")
async def reset_my_map(course_id: int, user: CurrentUser, db: DB):
    """Back to the start for this student: every node "not tested yet". Removes their states, self-ratings,
    evidence and reflections in this course; the map itself and other students are untouched."""
    from sqlalchemy import delete

    course = await course_access(db, user, course_id)
    done = await db.execute(
        delete(ConceptState).where(ConceptState.user_id == user.id, ConceptState.course_id == course.id)
    )
    await db.commit()
    return {"reset": done.rowcount}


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
    staff = is_staff_role(await get_course_role(db, user, course.id) or "")
    return await cm.node_detail(db, course, user.id, node, staff=staff)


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


class RateIn(BaseModel):
    rating: str = Field(pattern="^(not_yet|partly|got_it)$")


@router.post("/concepts/{node_id}/rate")
async def rate(node_id: int, body: RateIn, user: CurrentUser, db: DB):
    """The student's own estimate; it sets the node's state. A right check answer proves it."""
    node, course = await _node(db, user, node_id)
    return await cm.rate_node(db, course, user.id, node, body.rating)


class AssessItem(BaseModel):
    node_id: int
    rating: str = Field(pattern="^(not_yet|partly|got_it)$")


class AssessIn(BaseModel):
    ratings: list[AssessItem] = Field(min_length=1, max_length=200)


class AssessText(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/courses/{course_id}/concept-map/self-assessment")
async def self_assessment(course_id: int, body: AssessIn, user: CurrentUser, db: DB):
    """The start of an empty map: the student says what they can already do. The tutor adapts to it at once."""
    from app.services import learner_profile

    course = await course_access(db, user, course_id)
    return await learner_profile.assess(db, course, user.id, [(r.node_id, r.rating) for r in body.ratings])


@router.post("/courses/{course_id}/concept-map/self-assessment/draft", dependencies=[rate_limit("assess-draft", 10)])
async def self_assessment_draft(course_id: int, body: AssessText, user: CurrentUser, db: DB):
    """The student's own words mapped onto the map as a proposal. Nothing is saved until they confirm it."""
    from app.services import learner_profile

    course = await course_access(db, user, course_id)
    return {"items": await learner_profile.draft(db, course, user.id, body.text)}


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


# --- lecturer: build the map from the knowledge base, edit it, publish it -------------------------------------


class BuildIn(BaseModel):
    instructions: str = Field(default="", max_length=3000)


@router.post("/courses/{course_id}/concept-map/build", dependencies=[rate_limit("concept-build", 4)])
async def build_map(course_id: int, body: BuildIn, user: CurrentUser, db: DB):
    """Staff: read the knowledge base (plus what the lecturer describes) and add a draft to the map."""
    from app.services import map_builder

    course = await course_access(db, user, course_id, staff=True)
    return await map_builder.start(db, course, body.instructions)


@router.get("/courses/{course_id}/concept-map/build")
async def build_status(course_id: int, user: CurrentUser, db: DB):
    """Staff: state of the last build, and what the knowledge base currently offers."""
    from app.services import map_builder

    course = await course_access(db, user, course_id, staff=True)
    job = map_builder.status(course_id)
    if job.get("status") != "running":
        _, stats = await map_builder.collect(db, course)
        job = {**job, "knowledge_base": stats}
    return {**job, "model": llm.enabled()}


@router.post("/courses/{course_id}/concept-map/discard-draft")
async def discard_draft(course_id: int, user: CurrentUser, db: DB):
    from app.services import map_builder

    await course_access(db, user, course_id, staff=True)
    return {"deleted": await map_builder.discard_drafts(db, course_id)}


class NodeIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    kind: str = Field(default="concept", pattern="^(topic|concept|atom)$")
    parent_id: int | None = None


class NodePatch(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


@router.post("/courses/{course_id}/concepts", status_code=201)
async def add_node(course_id: int, body: NodeIn, user: CurrentUser, db: DB):
    from app.services import map_builder

    course = await course_access(db, user, course_id, staff=True)
    try:
        node = await map_builder.add_node(
            db, course, title=body.title, description=body.description, kind=body.kind, parent_id=body.parent_id
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return cm.node_json(node)


@router.patch("/concepts/{node_id}")
async def edit_node(node_id: int, body: NodePatch, user: CurrentUser, db: DB):
    from app.services import map_builder

    node = await db.get(ConceptNode, node_id)
    if not node:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Node not found")
    await course_access(db, user, node.course_id, staff=True)
    return cm.node_json(await map_builder.update_node(db, node, title=body.title, description=body.description))


@router.delete("/concepts/{node_id}")
async def remove_node(node_id: int, user: CurrentUser, db: DB):
    from app.services import map_builder

    node = await db.get(ConceptNode, node_id)
    if not node:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Node not found")
    course = await course_access(db, user, node.course_id, staff=True)
    try:
        return await map_builder.delete_node(db, course, node)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


# --- staff: is this node already explained in the material, and clarification slides for it -----------------


async def _staff_node(db: DB, user: CurrentUser, node_id: int):
    node = await db.get(ConceptNode, node_id)
    if not node:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Node not found")
    return node, await course_access(db, user, node.course_id, staff=True)


@router.post("/concepts/{node_id}/coverage", dependencies=[rate_limit("node-coverage", 20)])
async def check_coverage(node_id: int, user: CurrentUser, db: DB):
    """Staff: judge where the knowledge base explains this node (direct / brief / related), with exact locations."""
    from app.services import node_coverage

    node, course = await _staff_node(db, user, node_id)
    return await node_coverage.check(db, course, node)


@router.post("/concepts/{node_id}/slides", status_code=201, dependencies=[rate_limit("generate", 10)])
async def create_slides(node_id: int, user: CurrentUser, db: DB):
    """Staff: a draft of 2-3 clarification slides for this node; students see it only once it is approved."""
    from app.core.events import hub
    from app.schemas import MaterialOut
    from app.services import agent_service, node_coverage

    node, course = await _staff_node(db, user, node_id)
    coverage = await node_coverage.cached(db, course, node)
    examples = await node_coverage.student_examples(db, node)
    material = await agent_service.generate_node_slides(
        db, course, node, coverage=coverage, examples=examples, created_by=user.id
    )
    await hub.broadcast(course.id, "material.updated", {"id": material.id}, staff_only=True)
    return MaterialOut.model_validate(material)
