"""Demo data so the app is usable right after `docker compose up`.

All demo users share the password `demo`.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import analyst, tutor
from app.core.security import hash_password
from app.models import (
    Chunk,
    Cluster,
    ClusterComment,
    Course,
    Document,
    Enrollment,
    Question,
    Role,
    User,
)
from app.seed import ads_map, content, generate
from app.services import concept_map, llm
from app.services.clustering_service import assign_question, question_embedding, refresh_cluster
from app.services.document_processor import store_and_ingest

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
    "title": "Algorithms and Data Structures",
    "description": "Fundamental algorithms, running time analysis, sorting, graphs and dynamic programming.",
    "semester": "Winter 2026/27",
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
    await concept_map.load_spec(db, course, concept_map.MapSpec.model_validate(ads_map.CONCEPT_MAP))
    if with_questions:
        await seed_questions(db, course, users)
    await seed_thermo(db, users)
    return course


async def seed_thermo(db: AsyncSession, users: dict[str, User]) -> Course:
    """Second demo course: Thermodynamics I with balance equations and a concept map down to integrals."""
    from app.seed import thermo

    course = Course(**thermo.COURSE, owner_id=users["prof"].id, exam_date=datetime.now(UTC) + timedelta(days=52))
    db.add(course)
    await db.flush()
    for user in users.values():
        db.add(Enrollment(user_id=user.id, course_id=course.id, role=user.role))
    await db.commit()
    files = [
        (f"l{lec['lecture']:02d}_thermo.pdf", generate.slides_pdf(lec, course_code="THERMO"), lec, "slides")
        for lec in thermo.LECTURES
    ]
    files.append(("old_exam_thermo.pdf", generate.text_pdf(thermo.OLD_EXAM), thermo.OLD_EXAM, "exam"))
    for filename, data, spec, kind in files:
        await store_and_ingest(
            db,
            course,
            filename=filename,
            data=data,
            title=spec["title"],
            kind=kind,
            lecture_number=spec.get("lecture"),
            is_homework=False,
            uploaded_by=users["prof"].id,
        )
    await concept_map.load_spec(db, course, concept_map.MapSpec.model_validate(thermo.CONCEPT_MAP))
    return course


def samples_for(course_code: str) -> dict:
    """Sample uploads per task for the demo (typed steps of three learner paths)."""
    if course_code == DEMO_COURSE["code"]:
        return ads_map.SAMPLES
    from app.seed import thermo

    return thermo.SAMPLES if course_code == thermo.COURSE["code"] else {}


async def seed_documents(db: AsyncSession, course: Course, uploaded_by: int) -> None:
    files = [
        ("l03_sorting.pdf", generate.slides_pdf(content.LECTURE_SORTING), content.LECTURE_SORTING, "slides"),
        ("l05_dynamic_programming.pdf", generate.slides_pdf(content.LECTURE_DP), content.LECTURE_DP, "slides"),
        ("l06_shortest_paths.pptx", generate.slides_pptx(content.LECTURE_GRAPHS), content.LECTURE_GRAPHS, "slides"),
        ("old_exam_winter2526.pdf", generate.text_pdf(content.OLD_EXAM), content.OLD_EXAM, "exam"),
        ("exercise_sheet_06.pdf", generate.text_pdf(content.EXERCISE_SHEET), content.EXERCISE_SHEET, "exercise"),
        ("l05_recording.txt", content.RECORDING_DP["text"].encode(), content.RECORDING_DP, "recording"),
    ]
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
    """Background questions, board comments and tracked problems so dashboards have history.

    Tutor answers are only generated offline (no API cost during seeding).
    """
    now = datetime.now(UTC)
    for author, text, days_ago, urgency in content.DEMO_QUESTIONS:
        question = Question(
            course_id=course.id,
            author_id=users[author].id,
            text=text,
            urgency=urgency,
            embedding=await question_embedding(db, course.id, text),
            created_at=now - timedelta(days=days_ago),
        )
        if not llm.enabled():  # offline answers cost nothing; the analysing agent observes them as well
            result = await tutor.answer(db, course, text, user_id=users[author].id)
            question.tutor_answer = {k: result[k] for k in ("answer", "sources", "covered", "homework_mode", "engine")}
        db.add(question)
        await db.commit()
        await assign_question(db, question)

    clusters = (await db.scalars(select(Cluster).where(Cluster.course_id == course.id))).all()
    for author, about, text, days_ago in content.DEMO_COMMENTS:
        cluster = next((c for c in clusters if about in c.title.lower() or about in c.summary.lower()), None)
        if cluster:
            db.add(
                ClusterComment(
                    cluster_id=cluster.id,
                    course_id=course.id,
                    author_id=users[author].id,
                    text=text,
                    created_at=now - timedelta(days=days_ago),
                )
            )
    await db.commit()
    for cluster in clusters:
        await refresh_cluster(db, course, cluster)
    await db.commit()

    for author, topic, kind, description, days_ago in content.DEMO_PROBLEMS:
        ref = (
            await db.execute(
                select(Chunk.document_id, Chunk.page)
                .join(Document, Document.id == Chunk.document_id)
                .where(
                    Chunk.course_id == course.id, Document.kind == "slides", func.lower(Chunk.heading) == topic.lower()
                )
                .limit(1)
            )
        ).first()
        problem = await analyst.record(
            db,
            user_id=users[author].id,
            course_id=course.id,
            topic=topic,
            kind=kind,
            description=description,
            source="tutor chat",
            evidence=description,
            refs=[{"document_id": ref.document_id, "page": ref.page}] if ref else [],
            weight=0.2 if kind == "misconception" else 0.1,
        )
        problem.last_seen = now - timedelta(days=days_ago)
    await db.commit()
