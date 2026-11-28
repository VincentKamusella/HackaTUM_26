from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.api.routes.documents import user_from_header_or_query
from app.core.events import hub
from app.models import Cluster, Course, Document, Material, MaterialStatus, User
from app.schemas import GenerateIn, MaterialOut, MaterialUpdate
from app.services.agent_service import generate_material
from app.services.export_service import material_to_pptx

router = APIRouter(tags=["materials"])


async def _material(db, user, material_id: int, *, staff: bool = False) -> Material:
    material = await db.get(Material, material_id)
    if not material:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Material nicht gefunden")
    await course_access(db, user, material.course_id, staff=staff)
    role = await get_course_role(db, user, material.course_id)
    if material.status != MaterialStatus.published and not is_staff_role(role):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Material nicht gefunden")  # drafts are invisible
    return material


@router.post("/clusters/{cluster_id}/materials", response_model=MaterialOut, status_code=201)
async def generate_for_cluster(cluster_id: int, body: GenerateIn, user: CurrentUser, db: DB):
    cluster = await db.get(Cluster, cluster_id)
    if not cluster:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Cluster nicht gefunden")
    course = await course_access(db, user, cluster.course_id, staff=True)
    material = await generate_material(db, course, body.kind, cluster=cluster, created_by=user.id)
    await hub.broadcast(course.id, "material.updated", {"id": material.id}, staff_only=True)
    return material


@router.get("/courses/{course_id}/materials", response_model=list[MaterialOut])
async def list_materials(
    course_id: int, user: CurrentUser, db: DB, cluster_id: int | None = None,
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
    template_id = (course.style_profile or {}).get("template_document_id")
    template = await db.get(Document, template_id) if template_id else None
    data = material_to_pptx(material, course, template)
    filename = f"lernloop_{material.kind}_{material.id}.pptx"
    return Response(
        data, media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
