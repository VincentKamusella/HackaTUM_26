"""Demo data so the app is usable right after `docker compose up`.

All demo users share the password `demo`.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models import Course, Enrollment, Role, User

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
    return course
