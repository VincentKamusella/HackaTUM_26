"""Chat organisation for the AI tutor: per-chat settings (title, pin, archive, folder) and folders.

Messages stay in `tutor_messages` keyed by `session`; a `TutorChat` row only exists once a student
renamed, pinned, archived or filed a chat.
"""

from sqlalchemy import Boolean, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, TimestampMixin


class TutorFolder(TimestampMixin, Base):
    __tablename__ = "tutor_folders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    order: Mapped[int] = mapped_column(Integer, default=0)


class TutorChat(TimestampMixin, Base):
    __tablename__ = "tutor_chats"
    __table_args__ = (UniqueConstraint("user_id", "course_id", "session"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    session: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(120), default="")  # "" = the first question
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    folder_id: Mapped[int | None] = mapped_column(
        ForeignKey("tutor_folders.id", ondelete="SET NULL"), nullable=True, default=None
    )
