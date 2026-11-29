from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy import Date, cast, distinct, func, select

from app.api.deps import DB, CurrentUser, course_access
from app.api.routes.clusters import cluster_out
from app.api.routes.documents import user_from_header_or_query
from app.core.events import hub
from app.models import (
    Chunk,
    Cluster,
    ConceptState,
    ConfusionSignal,
    Document,
    Material,
    Question,
    StudentProblem,
    TutorMessage,
    User,
)
from app.services.insights_service import digest, digest_html, misconceptions, send_digest

router = APIRouter(tags=["dashboard"])


@router.get("/courses/{course_id}/dashboard")
async def dashboard(course_id: int, user: CurrentUser, db: DB):
    await course_access(db, user, course_id, staff=True)
    now = datetime.now(UTC)
    week_ago = now - timedelta(days=7)

    async def count(stmt) -> int:
        return await db.scalar(stmt) or 0

    q = Question.course_id == course_id
    stats = {
        "questions_total": await count(select(func.count(Question.id)).where(q)),
        "questions_week": await count(select(func.count(Question.id)).where(q, Question.created_at >= week_ago)),
        "questions_unanswered": await count(
            select(func.count(Question.id)).where(q, Question.status == "open", Question.staff_reply.is_(None))
        ),
        "students_with_problems": await count(
            select(func.count(distinct(StudentProblem.user_id))).where(
                StudentProblem.course_id == course_id, StudentProblem.status == "open"
            )
        ),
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

    # Comprehension heatmap: per slide, private questions, tracked student problems and live signals.
    slides = (
        await db.scalars(
            select(Document)
            .where(Document.course_id == course_id, Document.kind == "slides", Document.status == "ready")
            .order_by(Document.lecture_number.nulls_last(), Document.id)
        )
    ).all()
    empty = {"problems": 0, "questions": 0, "live": 0}
    per_page: dict[tuple[int, int], dict] = {}
    for doc_id, page, n in (
        await db.execute(
            select(Question.document_id, Question.page, func.count(Question.id))
            .where(q, Question.document_id.is_not(None))
            .group_by(Question.document_id, Question.page)
        )
    ).all():
        per_page.setdefault((doc_id, page), dict(empty))["questions"] += n
    for refs in (
        await db.scalars(
            select(StudentProblem.refs).where(StudentProblem.course_id == course_id, StudentProblem.status == "open")
        )
    ).all():
        for ref in refs[:1]:  # the primary slide of the problem
            per_page.setdefault((ref.get("document_id"), ref.get("page")), dict(empty))["problems"] += 1
    for doc_id, page, n in (
        await db.execute(
            select(ConfusionSignal.document_id, ConfusionSignal.page, func.count(ConfusionSignal.id))
            .where(ConfusionSignal.course_id == course_id, ConfusionSignal.document_id.is_not(None))
            .group_by(ConfusionSignal.document_id, ConfusionSignal.page)
        )
    ).all():
        per_page.setdefault((doc_id, page), dict(empty))["live"] += n
    # Questions without a slide count towards the slide their cluster maps to.
    for doc_id, page, n in (
        await db.execute(
            select(Cluster.document_id, Cluster.page, func.count(Question.id))
            .join(Question, Question.cluster_id == Cluster.id)
            .where(q, Question.document_id.is_(None), Cluster.document_id.is_not(None))
            .group_by(Cluster.document_id, Cluster.page)
        )
    ).all():
        per_page.setdefault((doc_id, page), dict(empty))["questions"] += n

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
                    **per_page.get((doc.id, p), empty),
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
        "top_clusters": [await cluster_out(db, c, staff=True) for c in clusters],
        "heatmap": heatmap,
        "timeline": timeline,
    }


@router.get("/courses/{course_id}/attention")
async def attention_queue(course_id: int, user: CurrentUser, db: DB):
    """Staff: the few map nodes where an intervention could help most.

    This is deliberately map-first rather than a second cluster dashboard: it counts
    affected students, keeps the causal skill visible, and joins any checked course
    coverage to the next action.  A "recent" count is evidence updated in the last
    seven days, not a claim that a student newly developed a gap.
    """
    course = await course_access(db, user, course_id, staff=True)
    from app.services import node_coverage
    from app.services.concept_map import cohort, cohort_node, graph, ref_sources

    course_graph = await graph(db, course.id)
    class_state = await cohort(db, course.id)
    recent_since = datetime.now(UTC) - timedelta(days=7)
    recent = dict(
        (
            await db.execute(
                select(ConceptState.node_id, func.count(func.distinct(ConceptState.user_id)))
                .where(
                    ConceptState.course_id == course.id,
                    ConceptState.state == "gap",
                    ConceptState.updated_at >= recent_since,
                )
                .group_by(ConceptState.node_id)
            )
        ).all()
    )
    candidates = []
    for node in course_graph.nodes.values():
        if node.status == "proposed" or not node.approved:
            continue
        counts = cohort_node(course_graph, class_state, node.id)
        if not counts["students_with_gap"]:
            continue
        candidates.append((counts["students_with_gap"], recent.get(node.id, 0), node, counts))
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)

    out = []
    for affected, recent_count, node, counts in candidates[:6]:
        coverage = await node_coverage.cached(db, course, node)
        passages = (coverage or {}).get("passages") or []
        source = passages[0] if passages else None
        if source is None:
            refs = await ref_sources(db, course.id, node.refs or [])
            if refs:
                source = {**refs[0], "heading": "", "excerpt": "", "why": "Linked from this map node."}
        misconception = next((m.get("label", "") for m in node.misconceptions or [] if m.get("label")), "")
        out.append(
            {
                "node_id": node.id,
                "title": node.title,
                "students": affected,
                "total_students": len(class_state["students"]),
                "recent": recent_count,
                "issue": misconception or node.description or "Students need another look at this concept.",
                "coverage": (
                    {
                        "overall": coverage.get("overall"),
                        "summary": coverage.get("summary", ""),
                        "stale": coverage.get("stale", False),
                    }
                    if coverage
                    else None
                ),
                "source": source,
                "below": counts["students_below"],
            }
        )
    return out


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
        raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "No mail server configured (SMTP_HOST)")
    return {"sent": True}
