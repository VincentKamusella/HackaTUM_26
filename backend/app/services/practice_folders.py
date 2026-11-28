"""Default exam practice folders, so existing courses do not start with an empty tree."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Course, Document, DocumentKind
from app.models.practice_folder import PracticeFolder, PracticeItem

DEFAULTS = ((DocumentKind.exam, "Old exams"), (DocumentKind.exercise, "Exercise sheets"))


async def ensure_default_folders(db: AsyncSession) -> None:
    """Runs once: while no folder exists at all, file each course's old exams and exercise sheets
    into shared course folders. After that the lecturer owns the structure."""
    if await db.scalar(select(PracticeFolder.id).limit(1)):
        return
    for course in (await db.scalars(select(Course))).all():
        for order, (kind, name) in enumerate(DEFAULTS):
            docs = (
                await db.scalars(
                    select(Document.id).where(Document.course_id == course.id, Document.kind == kind).order_by(Document.id)
                )
            ).all()
            if not docs:
                continue
            folder = PracticeFolder(course_id=course.id, name=name, visible=True, order=order)
            db.add(folder)
            await db.flush()
            db.add_all(PracticeItem(folder_id=folder.id, kind="document", ref_id=d) for d in docs)
    await db.commit()
