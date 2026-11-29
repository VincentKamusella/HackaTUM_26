from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.api.routes.documents import user_from_header_or_query
from app.core.events import hub
from app.core.ratelimit import rate_limit
from app.models import (
    Cluster,
    ClusterComment,
    Course,
    Document,
    Enrollment,
    Material,
    MaterialStatus,
    Notification,
    Question,
    Role,
    User,
)
from app.schemas import GenerateIn, MaterialOut, MaterialUpdate, NotificationOut
from app.services.agent_service import generate_material
from app.services.exam_service import generate_exam, generate_tutorial
from app.services.export_service import material_to_pptx
from app.services.variant_service import exam_tasks, generate_variants

router = APIRouter(tags=["materials"])


async def _material(db, user, material_id: int, *, staff: bool = False) -> Material:
    material = await db.get(Material, material_id)
    if not material:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Material not found")
    await course_access(db, user, material.course_id, staff=staff)
    role = await get_course_role(db, user, material.course_id)
    if material.status != MaterialStatus.published and not is_staff_role(role):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Material not found")  # drafts are invisible
    return material


@router.post(
    "/clusters/{cluster_id}/materials",
    response_model=MaterialOut,
    status_code=201,
    dependencies=[rate_limit("generate", 10)],
)
async def generate_for_cluster(cluster_id: int, body: GenerateIn, user: CurrentUser, db: DB):
    cluster = await db.get(Cluster, cluster_id)
    if not cluster:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Problem cluster not found")
    course = await course_access(db, user, cluster.course_id, staff=True)
    material = await generate_material(db, course, body.kind, cluster=cluster, created_by=user.id)
    await hub.broadcast(course.id, "material.updated", {"id": material.id}, staff_only=True)
    return material


class ExamIn(BaseModel):
    duration_minutes: int = Field(default=90, ge=30, le=240)


@router.post(
    "/courses/{course_id}/materials/exam",
    response_model=MaterialOut,
    status_code=201,
    dependencies=[rate_limit("generate", 10)],
)
async def generate_mock_exam(course_id: int, user: CurrentUser, db: DB, body: ExamIn | None = None):
    """Mock exam with coverage matrix (learning objectives × Bloom levels)."""
    course = await course_access(db, user, course_id, staff=True)
    material = await generate_exam(db, course, duration=(body or ExamIn()).duration_minutes, created_by=user.id)
    await hub.broadcast(course_id, "material.updated", {"id": material.id}, staff_only=True)
    return material


@router.post(
    "/courses/{course_id}/materials/tutorial",
    response_model=MaterialOut,
    status_code=201,
    dependencies=[rate_limit("generate", 10)],
)
async def generate_tutorial_sheet(course_id: int, user: CurrentUser, db: DB):
    """Tutorial sheet + run sheet from this week's top problem clusters."""
    course = await course_access(db, user, course_id, staff=True)
    material = await generate_tutorial(db, course, created_by=user.id)
    await hub.broadcast(course_id, "material.updated", {"id": material.id}, staff_only=True)
    return material


@router.get("/courses/{course_id}/exam-tasks")
async def list_exam_tasks(course_id: int, user: CurrentUser, db: DB):
    """Old exam / exercise tasks that can be turned into variants."""
    await course_access(db, user, course_id, staff=True)
    return [
        {"chunk_id": t.chunk_id, "label": t.label, "heading": t.heading, "is_homework": t.is_homework}
        for t in await exam_tasks(db, course_id)
    ]


class VariantsIn(BaseModel):
    chunk_id: int
    count: int = Field(default=3, ge=1, le=8)


@router.post(
    "/courses/{course_id}/materials/variants",
    response_model=MaterialOut,
    status_code=201,
    dependencies=[rate_limit("generate", 10)],
)
async def generate_task_variants(course_id: int, body: VariantsIn, user: CurrentUser, db: DB):
    """Task variants: several versions of one task with solution and grading scheme."""
    course = await course_access(db, user, course_id, staff=True)
    try:
        material = await generate_variants(db, course, body.chunk_id, body.count, created_by=user.id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found") from exc
    await hub.broadcast(course_id, "material.updated", {"id": material.id}, staff_only=True)
    return material


@router.get("/courses/{course_id}/materials", response_model=list[MaterialOut])
async def list_materials(
    course_id: int,
    user: CurrentUser,
    db: DB,
    cluster_id: int | None = None,
    status_: str | None = Query(default=None, alias="status", pattern="^(draft|published|rejected)$"),
):
    await course_access(db, user, course_id)
    role = await get_course_role(db, user, course_id)
    stmt = select(Material).where(Material.course_id == course_id)
    if not is_staff_role(role):
        stmt = stmt.where(Material.status == MaterialStatus.published)
    elif status_:
        stmt = stmt.where(Material.status == status_)
    if cluster_id is not None:
        stmt = stmt.where(Material.cluster_id == cluster_id)
    return (await db.scalars(stmt.order_by(Material.id.desc()))).all()


@router.get("/materials/{material_id}", response_model=MaterialOut)
async def get_material(material_id: int, user: CurrentUser, db: DB):
    return await _material(db, user, material_id)


@router.patch("/materials/{material_id}", response_model=MaterialOut)
async def edit_material(material_id: int, body: MaterialUpdate, user: CurrentUser, db: DB):
    material = await _material(db, user, material_id, staff=True)
    if body.title is not None:
        material.title = body.title
    if body.content is not None:
        material.content = {**material.content, **body.content}
    await db.commit()
    return material


@router.delete("/materials/{material_id}", status_code=204)
async def delete_material(material_id: int, user: CurrentUser, db: DB):
    material = await _material(db, user, material_id, staff=True)
    await db.delete(material)
    await db.commit()


@router.get("/materials/{material_id}/export.pptx")
async def export_pptx(material_id: int, db: DB, user: Annotated[User, Depends(user_from_header_or_query)]):
    material = await _material(db, user, material_id)
    course = await db.get(Course, material.course_id)
    # A reviewed draft keeps the deck it was made against.  Falling back to the
    # current course template preserves older, pre-selection material.
    style = (material.content or {}).get("style") or {}
    template_id = style.get("template_document_id") or (course.style_profile or {}).get("template_document_id")
    template = await db.get(Document, template_id) if template_id else None
    if template and template.course_id != course.id:
        template = None
    data = material_to_pptx(material, course, template)
    filename = f"delta_{material.kind}_{material.id}.pptx"
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


async def _notify_students(db, material: Material, lecturer: User) -> int:
    """Notify every student; those who asked or commented in the cluster get a personal message."""
    askers: dict[int, str] = {}
    if material.cluster_id:
        rows = await db.execute(
            select(Question.author_id, Question.text).where(
                Question.cluster_id == material.cluster_id, Question.author_id.is_not(None)
            )
        )
        rows = [*rows.all()]
        rows += (
            await db.execute(
                select(ClusterComment.author_id, ClusterComment.text).where(
                    ClusterComment.cluster_id == material.cluster_id,
                    ClusterComment.author_id.is_not(None),
                    ClusterComment.is_staff.is_(False),
                )
            )
        ).all()
        for author_id, text in rows:
            askers.setdefault(author_id, text)
    students = (
        await db.scalars(
            select(Enrollment.user_id).where(
                Enrollment.course_id == material.course_id, Enrollment.role == Role.student
            )
        )
    ).all()
    kind = {
        "slide": "a new explanatory slide",
        "slides": "new clarification slides",
        "exercise": "a new exercise",
        "faq": "an FAQ entry",
        "exam": "a mock exam",
        "tutorial": "a tutorial sheet",
    }.get(material.kind, "new material")
    for student_id in students:
        if student_id in askers:
            text = f'For your problem "{askers[student_id][:80]}", {lecturer.display_name} published {kind}.'
        else:
            text = f"{lecturer.display_name} published {kind}: {material.title}"
        db.add(Notification(user_id=student_id, course_id=material.course_id, text=text, material_id=material.id))
    return len(students)


@router.post("/materials/{material_id}/publish", response_model=MaterialOut)
async def publish_material(material_id: int, user: CurrentUser, db: DB, resolve_cluster: bool = True):
    """Human in the loop: only now do students see the material."""
    material = await _material(db, user, material_id, staff=True)
    if material.status == MaterialStatus.published:
        return material
    material.status = MaterialStatus.published
    material.reviewed_by = user.id
    material.reviewed_at = datetime.now(UTC)
    if material.cluster_id and resolve_cluster:
        cluster = await db.get(Cluster, material.cluster_id)
        if cluster:
            cluster.status = "addressed"
        await db.execute(update(Question).where(Question.cluster_id == material.cluster_id).values(status="answered"))
    await _notify_students(db, material, user)
    await db.commit()
    await hub.broadcast(
        material.course_id, "material.published", {"id": material.id, "title": material.title, "kind": material.kind}
    )
    await hub.broadcast(material.course_id, "material.updated", {"id": material.id}, staff_only=True)
    return material


@router.post("/materials/{material_id}/reject", response_model=MaterialOut)
async def reject_material(material_id: int, user: CurrentUser, db: DB):
    material = await _material(db, user, material_id, staff=True)
    material.status = MaterialStatus.rejected
    material.reviewed_by = user.id
    material.reviewed_at = datetime.now(UTC)
    await db.commit()
    await hub.broadcast(material.course_id, "material.updated", {"id": material.id}, staff_only=True)
    return material


@router.post("/materials/{material_id}/unpublish", response_model=MaterialOut)
async def unpublish_material(material_id: int, user: CurrentUser, db: DB):
    material = await _material(db, user, material_id, staff=True)
    material.status = MaterialStatus.draft
    await db.commit()
    await hub.broadcast(material.course_id, "material.updated", {"id": material.id})
    return material


@router.get("/courses/{course_id}/notifications", response_model=list[NotificationOut])
async def my_notifications(course_id: int, user: CurrentUser, db: DB, unread_only: bool = False):
    await course_access(db, user, course_id)
    stmt = select(Notification).where(Notification.user_id == user.id, Notification.course_id == course_id)
    if unread_only:
        stmt = stmt.where(Notification.read.is_(False))
    return (await db.scalars(stmt.order_by(Notification.id.desc()).limit(50))).all()


@router.post("/courses/{course_id}/notifications/read", status_code=204)
async def mark_read(course_id: int, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    await db.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.course_id == course_id)
        .values(read=True)
    )
    await db.commit()
