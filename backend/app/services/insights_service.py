"""Lecturer insights: aggregated misconceptions and the weekly digest."""

import html
import logging
import smtplib
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import Integer, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Cluster, Course, Exercise, ExerciseAttempt, Material, Question, TutorMessage

log = logging.getLogger(__name__)


async def misconceptions(db: AsyncSession, course_id: int, days: int = 14) -> list[dict]:
    """Typical errors, from three signals: cluster analysis, failed exercises, Feynman sessions."""
    since = datetime.now(UTC) - timedelta(days=days)
    items: list[dict] = []

    for cluster in (
        await db.scalars(
            select(Cluster)
            .where(Cluster.course_id == course_id, Cluster.misconception != "")
            .order_by(Cluster.priority.desc())
            .limit(8)
        )
    ).all():
        items.append(
            {
                "topic": cluster.title,
                "text": cluster.misconception,
                "evidence": f"{cluster.size} Fragen",
                "source": "cluster",
            }
        )

    rows = (
        await db.execute(
            select(
                Exercise.topic,
                func.count(ExerciseAttempt.id),
                func.sum(cast(ExerciseAttempt.correct.is_(False) | ExerciseAttempt.solution_revealed, Integer)),
                func.avg(ExerciseAttempt.hints_used),
            )
            .join(ExerciseAttempt, ExerciseAttempt.exercise_id == Exercise.id)
            .where(Exercise.course_id == course_id, ExerciseAttempt.created_at >= since)
            .group_by(Exercise.topic)
        )
    ).all()
    for topic, attempts, failed, avg_hints in rows:
        failed = failed or 0
        if attempts >= 2 and failed / attempts >= 0.5:
            items.append(
                {
                    "topic": topic,
                    "text": f"{failed} von {attempts} Übungsversuchen ohne eigene Lösung, Ø {avg_hints or 0:.1f} Tipps",
                    "evidence": "Übungsmodus",
                    "source": "exercises",
                }
            )

    feynman = (
        await db.scalars(
            select(TutorMessage.meta).where(
                TutorMessage.course_id == course_id,
                TutorMessage.mode == "feynman",
                TutorMessage.created_at >= since,
            )
        )
    ).all()
    counts: dict[str, int] = {}
    for meta in feynman:
        for m in meta.get("misconceptions", []):
            counts[m] = counts.get(m, 0) + 1
    items += [
        {"topic": "Feynman-Modus", "text": text, "evidence": f"{n}× erkannt", "source": "feynman"}
        for text, n in sorted(counts.items(), key=lambda kv: -kv[1])[:5]
    ]
    return items


async def digest(db: AsyncSession, course: Course, days: int = 7) -> dict:
    since = datetime.now(UTC) - timedelta(days=days)
    q = Question.course_id == course.id
    top = (
        await db.scalars(
            select(Cluster)
            .where(Cluster.course_id == course.id, Cluster.status == "open")
            .order_by(Cluster.priority.desc())
            .limit(5)
        )
    ).all()
    published = (
        await db.scalars(
            select(Material).where(
                Material.course_id == course.id, Material.status == "published", Material.reviewed_at >= since
            )
        )
    ).all()
    pending = (
        await db.scalars(select(Material).where(Material.course_id == course.id, Material.status == "draft"))
    ).all()
    return {
        "course": f"{course.code} {course.title}",
        "period_start": since.date().isoformat(),
        "period_end": datetime.now(UTC).date().isoformat(),
        "new_questions": await db.scalar(select(func.count(Question.id)).where(q, Question.created_at >= since)) or 0,
        "tutor_requests": await db.scalar(
            select(func.count(TutorMessage.id)).where(
                TutorMessage.course_id == course.id, TutorMessage.role == "user", TutorMessage.created_at >= since
            )
        )
        or 0,
        "top_problems": [{"title": c.title, "size": c.size, "exam_relevance": c.exam_relevance} for c in top],
        "misconceptions": (await misconceptions(db, course.id, days=days))[:5],
        "pending": [{"id": m.id, "title": m.title, "kind": m.kind} for m in pending],
        "published": [{"id": m.id, "title": m.title, "kind": m.kind} for m in published],
        "minutes_saved": sum(m.minutes_saved for m in published),
    }


def digest_html(d: dict) -> str:
    e = html.escape

    def items(rows: list[str]) -> str:
        return "<ul>" + "".join(f"<li>{r}</li>" for r in rows) + "</ul>" if rows else "<p>–</p>"

    return f"""<!doctype html><html lang="de"><head><meta charset="utf-8"><title>Wochen-Digest</title></head>
<body style="font-family:system-ui,sans-serif;max-width:640px;margin:auto;color:#1b1e2b">
<h1 style="color:#3b5bdb">LernLoop Wochen-Digest</h1>
<p><strong>{e(d["course"])}</strong> · {e(d["period_start"])} bis {e(d["period_end"])}</p>
<p>{d["new_questions"]} neue Fragen und Markierungen · {d["tutor_requests"]} Tutor-Anfragen ·
{d["minutes_saved"]} Minuten durch Agenten gespart</p>
<h2>Top-Probleme der Woche</h2>
{
        items(
            [
                f"{e(p['title'])} ({p['size']} {'Eintrag' if p['size'] == 1 else 'Einträge'}, "
                f"Klausurrelevanz {round(p['exam_relevance'] * 100)} %)"
                for p in d["top_problems"]
            ]
        )
    }
<h2>Typische Denkfehler</h2>
{
        items(
            [
                f"<strong>{e(m['topic'])}:</strong> {e(m['text'])} <em>({e(m['evidence'])})</em>"
                for m in d["misconceptions"]
            ]
        )
    }
<h2>Wartet auf Ihre Freigabe ({len(d["pending"])})</h2>
{items([e(m["title"]) for m in d["pending"]])}
<h2>Diese Woche freigegeben</h2>
{items([e(m["title"]) for m in d["published"]])}
</body></html>"""


def send_digest(to: str, d: dict) -> bool:
    """Send via SMTP if configured (SMTP_HOST etc.); returns False when mail is not set up."""
    s = get_settings()
    if not s.smtp_host:
        return False
    msg = EmailMessage()
    msg["Subject"] = f"LernLoop Wochen-Digest: {d['course']}"
    msg["From"] = s.smtp_from
    msg["To"] = to
    msg.set_content("Bitte HTML-Ansicht verwenden.")
    msg.add_alternative(digest_html(d), subtype="html")
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
        if s.smtp_user:
            smtp.starttls()
            smtp.login(s.smtp_user, s.smtp_password)
        smtp.send_message(msg)
    return True
