"""Problem board: anonymous problem clusters with comments.

Students see open clusters (title, summary, slide, size), the anonymous comment thread and the
approved material for it. Only staff see the private questions inside a cluster.
"""

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.api.routes.questions import serialize
from app.core.events import hub
from app.core.ratelimit import rate_limit
from app.models import Cluster, ClusterComment, Course, Document, Material, Question, User
from app.schemas import ClusterDetail, ClusterOut, ClusterUpdate, CommentIn, CommentOut
from app.services.clustering_service import cluster_reference, recluster, refresh_cluster
from app.services.concept_map import map_nodes, match_concept

router = APIRouter(tags=["clusters"])


async def cluster_out(
    db: AsyncSession, cluster: Cluster, *, staff: bool, samples: int = 3, nodes: list | None = None
) -> ClusterOut:
    doc = await db.get(Document, cluster.document_id) if cluster.document_id else None
    out = ClusterOut.model_validate(cluster)
    out.reference = cluster_reference(cluster, doc)
    if nodes is None:
        nodes = await map_nodes(db, cluster.course_id)
    out.concept_id = match_concept(nodes, cluster, doc)
    out.comment_count = (
        await db.scalar(select(func.count(ClusterComment.id)).where(ClusterComment.cluster_id == cluster.id)) or 0
    )
    if staff:
        texts = await db.scalars(
            select(Question.text).where(Question.cluster_id == cluster.id).order_by(Question.id.desc()).limit(samples)
        )
        out.sample_questions = list(texts.all())
    return out


def comment_out(comment: ClusterComment, user: User) -> CommentOut:
    mine = comment.author_id == user.id
    label = "You" if mine else "Teaching team" if comment.is_staff else "Student"
    return CommentOut(
        id=comment.id,
        text=comment.text,
        author_label=label,
        is_mine=mine,
        is_staff=comment.is_staff,
        created_at=comment.created_at,
    )


async def _cluster(db: AsyncSession, user: User, cluster_id: int, *, staff_only: bool = False) -> tuple[Cluster, bool]:
    cluster = await db.get(Cluster, cluster_id)
    if not cluster:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Problem not found")
    await course_access(db, user, cluster.course_id, staff=staff_only)
    return cluster, is_staff_role(await get_course_role(db, user, cluster.course_id))


@router.get("/courses/{course_id}/clusters", response_model=list[ClusterOut])
async def list_clusters(course_id: int, user: CurrentUser, db: DB, include_addressed: bool = False):
    await course_access(db, user, course_id)
    staff = is_staff_role(await get_course_role(db, user, course_id))
    stmt = select(Cluster).where(Cluster.course_id == course_id)
    if not include_addressed:
        stmt = stmt.where(Cluster.status == "open")
    clusters = (await db.scalars(stmt.order_by(Cluster.priority.desc()))).all()
    nodes = await map_nodes(db, course_id)
    return [await cluster_out(db, c, staff=staff, nodes=nodes) for c in clusters]


@router.get("/clusters/{cluster_id}", response_model=ClusterDetail)
async def get_cluster(cluster_id: int, user: CurrentUser, db: DB):
    cluster, staff = await _cluster(db, user, cluster_id)
    detail = ClusterDetail(**(await cluster_out(db, cluster, staff=staff)).model_dump())
    comments = (
        await db.scalars(
            select(ClusterComment).where(ClusterComment.cluster_id == cluster_id).order_by(ClusterComment.id)
        )
    ).all()
    detail.comments = [comment_out(c, user) for c in comments]
    material_stmt = select(Material).where(Material.cluster_id == cluster_id)
    if not staff:
        material_stmt = material_stmt.where(Material.status == "published")
    detail.materials = [
        {"id": m.id, "kind": m.kind, "title": m.title, "status": m.status}
        for m in (await db.scalars(material_stmt.order_by(Material.id.desc()))).all()
    ]
    if staff:
        questions = (
            await db.scalars(select(Question).where(Question.cluster_id == cluster_id).order_by(Question.id.desc()))
        ).all()
        detail.questions = await serialize(db, user, list(questions))
    return detail


@router.post(
    "/clusters/{cluster_id}/comments",
    response_model=CommentOut,
    status_code=201,
    dependencies=[rate_limit("comment", 20)],
)
async def add_comment(cluster_id: int, body: CommentIn, user: CurrentUser, db: DB):
    cluster, staff = await _cluster(db, user, cluster_id)
    comment = ClusterComment(
        cluster_id=cluster.id, course_id=cluster.course_id, author_id=user.id, is_staff=staff, text=body.text.strip()
    )
    db.add(comment)
    await db.flush()
    await refresh_cluster(db, await db.get(Course, cluster.course_id), cluster)  # comments raise the priority
    await db.commit()
    await hub.broadcast(cluster.course_id, "cluster.comment", {"id": cluster.id, "comment_id": comment.id})
    return comment_out(comment, user)


@router.delete("/comments/{comment_id}", status_code=204)
async def delete_comment(comment_id: int, user: CurrentUser, db: DB):
    comment = await db.get(ClusterComment, comment_id)
    if not comment:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Comment not found")
    await course_access(db, user, comment.course_id)
    staff = is_staff_role(await get_course_role(db, user, comment.course_id))
    if comment.author_id != user.id and not staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only delete your own comments")
    cluster_id, course_id = comment.cluster_id, comment.course_id
    await db.delete(comment)
    await db.commit()
    await hub.broadcast(course_id, "cluster.comment", {"id": cluster_id})


@router.patch("/clusters/{cluster_id}", response_model=ClusterOut)
async def update_cluster(cluster_id: int, body: ClusterUpdate, user: CurrentUser, db: DB):
    cluster, _ = await _cluster(db, user, cluster_id, staff_only=True)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(cluster, key, value)
    await db.commit()
    await hub.broadcast(cluster.course_id, "cluster.updated", {"id": cluster.id})
    return await cluster_out(db, cluster, staff=True)


@router.post("/courses/{course_id}/clusters/recluster")
async def recluster_course(course_id: int, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id, staff=True)
    count = await recluster(db, course)
    await hub.broadcast(course_id, "cluster.updated", {})
    return {"clusters": count}
