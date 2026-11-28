"""Demo data so the app is usable right after `docker compose up`.

All demo users share the password `demo`.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models import Course, Enrollment, Role, User
from app.seed import content, generate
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
    "title": "Algorithmen und Datenstrukturen",
    "description": "Grundlegende Algorithmen, Laufzeitanalyse, Sortieren, Graphen und dynamische Programmierung.",
    "semester": "WiSe 2026/27",
    "join_code": "ADS2026",
}


async def seed_demo(db: AsyncSession) -> Course | None:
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
    return course


async def seed_documents(db: AsyncSession, course: Course, uploaded_by: int) -> None:
    files = [
        ("v03_sortieren.pdf", generate.slides_pdf(content.LECTURE_SORTING), content.LECTURE_SORTING, "slides"),
        ("v05_dynamische_programmierung.pdf", generate.slides_pdf(content.LECTURE_DP), content.LECTURE_DP, "slides"),
        ("v06_kuerzeste_wege.pptx", generate.slides_pptx(content.LECTURE_GRAPHS), content.LECTURE_GRAPHS, "slides"),
        ("altklausur_wise2526.pdf", generate.text_pdf(content.OLD_EXAM), content.OLD_EXAM, "exam"),
        ("uebungsblatt_06.pdf", generate.text_pdf(content.EXERCISE_SHEET), content.EXERCISE_SHEET, "exercise"),
    ]
    for filename, data, spec, kind in files:
        await store_and_ingest(
            db, course, filename=filename, data=data, title=spec["title"], kind=kind,
            lecture_number=spec.get("lecture"), is_homework=kind == "exercise", uploaded_by=uploaded_by,
        )
