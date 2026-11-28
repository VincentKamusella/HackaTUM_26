"""Exam practice folders: course folders the lecturer fills and shares, private folders of each student.

A folder with `owner_id = None` belongs to the course: staff create and fill it, students see it once it
and all its parents are `visible`. A folder with an owner is private to that student; staff never see it.
Items point at a course document, a material or a private student file.
"""

from sqlalchemy import Boolean, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, TimestampMixin


class PracticeFolder(TimestampMixin, Base):
    __tablename__ = "practice_folders"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("practice_folders.id", ondelete="CASCADE"), nullable=True, index=True
    )
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    visible: Mapped[bool] = mapped_column(Boolean, default=False)
    order: Mapped[int] = mapped_column(Integer, default=0)


class PracticeItem(TimestampMixin, Base):
    __tablename__ = "practice_items"
    __table_args__ = (UniqueConstraint("folder_id", "kind", "ref_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    folder_id: Mapped[int] = mapped_column(ForeignKey("practice_folders.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # document | material | file
    ref_id: Mapped[int] = mapped_column(Integer)


class StudentFile(TimestampMixin, Base):
    """A file a student keeps in a private folder. Not part of the course knowledge base."""

    __tablename__ = "student_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(256))
    filename: Mapped[str] = mapped_column(String(256))
    path: Mapped[str] = mapped_column(String(512))
    mime: Mapped[str] = mapped_column(String(128), default="")
