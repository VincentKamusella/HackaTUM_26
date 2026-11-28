"""Demo data so the app is usable right after `docker compose up`.

All demo users share the password `demo`.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models import Chunk, Course, Document, Enrollment, Question, Role, User, Vote
from app.seed import content, generate
from app.services import llm
from app.services.clustering_service import assign_question, question_embedding
from app.services.document_processor import store_and_ingest
from app.services.rag_service import answer_question

log = logging.getLogger(__name__)

DEMO_PASSWORD = "demo"
DEMO_USERS = [
    ("prof", "Prof. Dr. Weber", Role.lecturer),
    ("tutor", "Tom Tutor", Role.tutor),
    ("anna", "Anna", Role.student),
    ("ben", "Ben", Role.student),
    ("chris", "Chris", Role.student),
]
DEMO_COURSE = {
    "code": "IN0007",
    "title": "Algorithmen und Datenstrukturen",
    "description": "Grundlegende Algorithmen, Laufzeitanalyse, Sortieren, Graphen und dynamische Programmierung.",
    "semester": "WiSe 2026/27",
    "join_code": "ADS2026",
}


async def seed_demo(db: AsyncSession, *, with_questions: bool = True) -> Course | None:
    if await db.scalar(select(User.id).limit(1)):
        return None
    log.info("Seeding demo data")
    password_hash = hash_password(DEMO_PASSWORD)
    users = {
        username: User(username=username, display_name=name, password_hash=password_hash, role=role)
        for username, name, role in DEMO_USERS
    }
    db.add_all(users.values())
    await db.flush()

    course = Course(
        **DEMO_COURSE,
        owner_id=users["prof"].id,
        exam_date=datetime.now(UTC) + timedelta(days=45),
    )
    db.add(course)
    await db.flush()
    for user in users.values():
        db.add(Enrollment(user_id=user.id, course_id=course.id, role=user.role))
    await db.commit()
    await seed_documents(db, course, uploaded_by=users["prof"].id)
    if with_questions:
        await seed_questions(db, course, users)
    return course


async def seed_documents(db: AsyncSession, course: Course, uploaded_by: int) -> None:
    files = [
        ("v03_sortieren.pdf", generate.slides_pdf(content.LECTURE_SORTING), content.LECTURE_SORTING, "slides"),
        ("v05_dynamische_programmierung.pdf", generate.slides_pdf(content.LECTURE_DP), content.LECTURE_DP, "slides"),
        ("v06_kuerzeste_wege.pptx", generate.slides_pptx(content.LECTURE_GRAPHS), content.LECTURE_GRAPHS, "slides"),
        ("altklausur_wise2526.pdf", generate.text_pdf(content.OLD_EXAM), content.OLD_EXAM, "exam"),
        ("uebungsblatt_06.pdf", generate.text_pdf(content.EXERCISE_SHEET), content.EXERCISE_SHEET, "exercise"),
    ]
    files.append(
        ("v05_aufzeichnung.txt", content.RECORDING_DP["text"].encode(), content.RECORDING_DP, "recording"),
    )
    for filename, data, spec, kind in files:
        await store_and_ingest(
            db,
            course,
            filename=filename,
            data=data,
            title=spec["title"],
            kind=kind,
            lecture_number=spec.get("lecture"),
            is_homework=kind == "exercise",
            uploaded_by=uploaded_by,
        )


async def seed_questions(db: AsyncSession, course: Course, users: dict[str, User]) -> None:
    """Background questions/markers so the dashboard has history. Tutor answers only offline (no API cost)."""
    now = datetime.now(UTC)
    slides = {
        d.lecture_number: d
        for d in (
            await db.scalars(select(Document).where(Document.course_id == course.id, Document.kind == "slides"))
        ).all()
    }
    for author, text, days_ago, urgency, voters in content.DEMO_QUESTIONS:
        question = Question(
            course_id=course.id,
            author_id=users[author].id,
            text=text,
            urgency=urgency,
            embedding=await question_embedding(db, course.id, text),
            created_at=now - timedelta(days=days_ago),
        )
        if not llm.enabled():
            result = await answer_question(db, course, text)
            question.tutor_answer = {k: result[k] for k in ("answer", "sources", "covered", "homework_mode", "engine")}
        db.add(question)
        await db.flush()
        db.add_all(Vote(question_id=question.id, user_id=users[v].id) for v in voters)
        await db.commit()
        await assign_question(db, question)

    for author, lecture, page, days_ago in content.DEMO_MARKERS:
        doc = slides[lecture]
        heading = (
            await db.scalar(select(Chunk.heading).where(Chunk.document_id == doc.id, Chunk.page == page).limit(1)) or ""
        )
        question = Question(
            course_id=course.id,
            author_id=users[author].id,
            text=f"Hier verstehe ich nichts: {heading}",
            context="slide",
            document_id=doc.id,
            page=page,
            is_marker=True,
            embedding=await question_embedding(db, course.id, heading, document_id=doc.id, page=page),
            created_at=now - timedelta(days=days_ago),
        )
        db.add(question)
        await db.commit()
        await assign_question(db, question)
