from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy import Date, cast, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CurrentUser, course_access
from app.api.routes.documents import user_from_header_or_query
from app.api.routes.questions import serialize
from app.core.events import hub
from app.models import (
    Chunk,
    Cluster,
    ConfusionSignal,
    Document,
    Material,
    Question,
    TutorMessage,
    User,
)
from app.schemas import ClusterDetail, ClusterOut, ClusterUpdate
from app.services.clustering_service import cluster_reference, recluster
from app.services.insights_service import digest, digest_html, misconceptions, send_digest

router = APIRouter(tags=["dashboard"])


async def cluster_out(db: AsyncSession, cluster: Cluster, samples: int = 3) -> ClusterOut:
    doc = await db.get(Document, cluster.document_id) if cluster.document_id else None
    out = ClusterOut.model_validate(cluster)
    out.reference = cluster_reference(cluster, doc)
    texts = await db.scalars(
        select(Question.text)
        .where(Question.cluster_id == cluster.id, Question.is_marker.is_(False))
        .order_by(Question.id.desc())
        .limit(samples)
    )
    out.sample_questions = list(texts.all())
    return out


async def _cluster(db, user, cluster_id: int) -> Cluster:
    cluster = await db.get(Cluster, cluster_id)
    if not cluster:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Cluster nicht gefunden")
    await course_access(db, user, cluster.course_id, staff=True)
    return cluster


@router.get("/courses/{course_id}/clusters", response_model=list[ClusterOut])
async def list_clusters(course_id: int, user: CurrentUser, db: DB, include_addressed: bool = False):
    await course_access(db, user, course_id, staff=True)
    stmt = select(Cluster).where(Cluster.course_id == course_id)
    if not include_addressed:
        stmt = stmt.where(Cluster.status == "open")
    clusters = (await db.scalars(stmt.order_by(Cluster.priority.desc()))).all()
    return [await cluster_out(db, c) for c in clusters]


@router.get("/clusters/{cluster_id}", response_model=ClusterDetail)
async def get_cluster(cluster_id: int, user: CurrentUser, db: DB):
    cluster = await _cluster(db, user, cluster_id)
    detail = ClusterDetail(**(await cluster_out(db, cluster)).model_dump())
    questions = (
        await db.scalars(select(Question).where(Question.cluster_id == cluster_id).order_by(Question.id.desc()))
    ).all()
    detail.questions = await serialize(db, user, list(questions))
    return detail


@router.patch("/clusters/{cluster_id}", response_model=ClusterOut)
async def update_cluster(cluster_id: int, body: ClusterUpdate, user: CurrentUser, db: DB):
    cluster = await _cluster(db, user, cluster_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(cluster, key, value)
    await db.commit()
    await hub.broadcast(cluster.course_id, "cluster.updated", {"id": cluster.id}, staff_only=True)
    return await cluster_out(db, cluster)


@router.post("/courses/{course_id}/clusters/recluster")
async def recluster_course(course_id: int, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id, staff=True)
    count = await recluster(db, course)
    await hub.broadcast(course_id, "cluster.updated", {}, staff_only=True)
    return {"clusters": count}


@router.get("/courses/{course_id}/dashboard")
async def dashboard(course_id: int, user: CurrentUser, db: DB):
    await course_access(db, user, course_id, staff=True)
    now = datetime.now(UTC)
    week_ago = now - timedelta(days=7)

    async def count(stmt) -> int:
        return await db.scalar(stmt) or 0

    q = Question.course_id == course_id
    stats = {
        "questions_total": await count(select(func.count(Question.id)).where(q, Question.is_marker.is_(False))),
        "questions_week": await count(select(func.count(Question.id)).where(q, Question.created_at >= week_ago)),
        "markers_total": await count(select(func.count(Question.id)).where(q, Question.is_marker.is_(True))),
        "active_students_week": await count(
            select(func.count(distinct(TutorMessage.user_id))).where(
                TutorMessage.course_id == course_id, TutorMessage.created_at >= week_ago
            )
        ),
        "tutor_answers": await count(
            select(func.count(TutorMessage.id)).where(
                TutorMessage.course_id == course_id, TutorMessage.role == "assistant"
            )
        )
        + await count(select(func.count(Question.id)).where(q, Question.tutor_answer.is_not(None))),
        "open_clusters": await count(
            select(func.count(Cluster.id)).where(Cluster.course_id == course_id, Cluster.status == "open")
        ),
        "materials_pending": await count(
            select(func.count(Material.id)).where(Material.course_id == course_id, Material.status == "draft")
        ),
        "materials_published": await count(
            select(func.count(Material.id)).where(Material.course_id == course_id, Material.status == "published")
        ),
        "minutes_saved": await count(
            select(func.coalesce(func.sum(Material.minutes_saved), 0)).where(
                Material.course_id == course_id, Material.status == "published"
            )
        ),
        "online": hub.online(course_id),
    }

    clusters = (
        await db.scalars(
            select(Cluster)
            .where(Cluster.course_id == course_id, Cluster.status == "open")
            .order_by(Cluster.priority.desc())
            .limit(6)
        )
    ).all()

    # Verständnis-Heatmap: confusion per slide (markers count fully, questions and live signals too).
    slides = (
        await db.scalars(
            select(Document)
            .where(Document.course_id == course_id, Document.kind == "slides", Document.status == "ready")
            .order_by(Document.lecture_number.nulls_last(), Document.id)
        )
    ).all()
    per_page: dict[tuple[int, int], dict] = {}
    for doc_id, page, is_marker, n in (
        await db.execute(
            select(Question.document_id, Question.page, Question.is_marker, func.count(Question.id))
            .where(q, Question.document_id.is_not(None))
            .group_by(Question.document_id, Question.page, Question.is_marker)
        )
    ).all():
        cell = per_page.setdefault((doc_id, page), {"markers": 0, "questions": 0, "live": 0})
        cell["markers" if is_marker else "questions"] += n
    for doc_id, page, n in (
        await db.execute(
            select(ConfusionSignal.document_id, ConfusionSignal.page, func.count(ConfusionSignal.id))
            .where(ConfusionSignal.course_id == course_id, ConfusionSignal.document_id.is_not(None))
            .group_by(ConfusionSignal.document_id, ConfusionSignal.page)
        )
    ).all():
        per_page.setdefault((doc_id, page), {"markers": 0, "questions": 0, "live": 0})["live"] += n
    # Questions without a slide count towards the slide their cluster maps to.
    for doc_id, page, n in (
        await db.execute(
            select(Cluster.document_id, Cluster.page, func.count(Question.id))
            .join(Question, Question.cluster_id == Cluster.id)
            .where(q, Question.document_id.is_(None), Cluster.document_id.is_not(None))
            .group_by(Cluster.document_id, Cluster.page)
        )
    ).all():
        per_page.setdefault((doc_id, page), {"markers": 0, "questions": 0, "live": 0})["questions"] += n

    headings = dict(
        ((d, p), h)
        for d, p, h in (
            await db.execute(
                select(Chunk.document_id, Chunk.page, Chunk.heading).where(
                    Chunk.course_id == course_id, Chunk.chunk_index == 0
                )
            )
        ).all()
    )
    heatmap = [
        {
            "document_id": doc.id,
            "title": doc.title,
            "lecture_number": doc.lecture_number,
            "pages": [
                {
                    "page": p,
                    "heading": headings.get((doc.id, p), ""),
                    **per_page.get((doc.id, p), {"markers": 0, "questions": 0, "live": 0}),
                }
                for p in range(1, doc.page_count + 1)
            ],
        }
        for doc in slides
    ]

    since = (now - timedelta(days=13)).date()
    day = cast(Question.created_at, Date)
    q_by_day = dict(
        (
            await db.execute(select(day, func.count(Question.id)).where(q, Question.created_at >= since).group_by(day))
        ).all()
    )
    t_day = cast(TutorMessage.created_at, Date)
    t_by_day = dict(
        (
            await db.execute(
                select(t_day, func.count(TutorMessage.id))
                .where(
                    TutorMessage.course_id == course_id, TutorMessage.role == "user", TutorMessage.created_at >= since
                )
                .group_by(t_day)
            )
        ).all()
    )
    timeline = [
        {
            "date": (since + timedelta(days=i)).isoformat(),
            "questions": q_by_day.get(since + timedelta(days=i), 0),
            "tutor": t_by_day.get(since + timedelta(days=i), 0),
        }
        for i in range(14)
    ]

    return {
        "stats": stats,
        "top_clusters": [await cluster_out(db, c) for c in clusters],
        "heatmap": heatmap,
        "timeline": timeline,
    }


@router.get("/courses/{course_id}/misconceptions")
async def course_misconceptions(course_id: int, user: CurrentUser, db: DB, days: int = 14):
    await course_access(db, user, course_id, staff=True)
    return await misconceptions(db, course_id, days=max(1, min(days, 120)))


@router.get("/courses/{course_id}/digest")
async def weekly_digest(course_id: int, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id, staff=True)
    return await digest(db, course)


@router.get("/courses/{course_id}/digest.html", response_class=HTMLResponse)
async def weekly_digest_html(course_id: int, db: DB, user: Annotated[User, Depends(user_from_header_or_query)]):
    course = await course_access(db, user, course_id, staff=True)
    return HTMLResponse(digest_html(await digest(db, course)))


class DigestSend(BaseModel):
    to: EmailStr


@router.post("/courses/{course_id}/digest/send")
async def weekly_digest_send(course_id: int, body: DigestSend, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id, staff=True)
    if not send_digest(body.to, await digest(db, course)):
        raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "Kein Mailserver konfiguriert (SMTP_HOST)")
    return {"sent": True}
