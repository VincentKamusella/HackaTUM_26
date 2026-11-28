"""Live confusion signal during a lecture ("Ich bin raus")."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import hub
from app.models import Chunk, ConfusionSignal

COOLDOWN = timedelta(seconds=30)  # one signal per student per 30 s
WINDOW = timedelta(minutes=2)  # "current" confusion window


async def record_signal(
    db: AsyncSession, course_id: int, user_id: int, document_id: int | None, page: int | None
) -> bool:
    """Store a signal unless the student is in cooldown, then push the new live state to staff."""
    last = await db.scalar(
        select(func.max(ConfusionSignal.created_at)).where(
            ConfusionSignal.course_id == course_id, ConfusionSignal.user_id == user_id
        )
    )
    if last and datetime.now(UTC) - last < COOLDOWN:
        return False
    db.add(ConfusionSignal(course_id=course_id, user_id=user_id, document_id=document_id, page=page))
    await db.commit()
    await hub.broadcast(course_id, "confusion", await live_state(db, course_id, minutes=30), staff_only=True)
    return True


async def live_state(db: AsyncSession, course_id: int, minutes: int = 30) -> dict:
    now = datetime.now(UTC)
    since = now - timedelta(minutes=minutes)
    rows = (
        await db.execute(
            select(
                ConfusionSignal.created_at, ConfusionSignal.user_id, ConfusionSignal.document_id, ConfusionSignal.page
            )
            .where(ConfusionSignal.course_id == course_id, ConfusionSignal.created_at >= since)
            .order_by(ConfusionSignal.created_at)
        )
    ).all()
    per_minute = [0] * minutes
    for created_at, *_ in rows:
        idx = int((created_at - since).total_seconds() // 60)
        if 0 <= idx < minutes:
            per_minute[idx] += 1
    recent_users = {user_id for created_at, user_id, _, _ in rows if now - created_at <= WINDOW}
    online_students = max(1, hub.online(course_id) - 1)  # the lecturer's own connection
    slides: dict[tuple[int, int], int] = {}
    for created_at, _, doc_id, page in rows:
        if doc_id and page and now - created_at <= timedelta(minutes=10):
            slides[(doc_id, page)] = slides.get((doc_id, page), 0) + 1
    hot = sorted(slides.items(), key=lambda kv: -kv[1])[:5]
    headings = {}
    for (doc_id, page), _ in hot:
        headings[(doc_id, page)] = (
            await db.scalar(select(Chunk.heading).where(Chunk.document_id == doc_id, Chunk.page == page).limit(1)) or ""
        )
    return {
        "per_minute": per_minute,
        "confused_now": len(recent_users),
        "online": hub.online(course_id),
        "share": round(min(1.0, len(recent_users) / online_students), 2),
        "hot_slides": [{"document_id": d, "page": p, "count": n, "heading": headings[(d, p)]} for (d, p), n in hot],
    }
