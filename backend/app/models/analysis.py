"""Results of the error-analysis agent (agents/error_analysis.py)."""

from sqlalchemy import Boolean, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, TimestampMixin


class ErrorAnalysis(TimestampMixin, Base):
    """One uploaded solution, analysed step by step, verified, placed on the map and animated."""

    __tablename__ = "error_analyses"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("exam_tasks.id", ondelete="SET NULL"), nullable=True)
    engine: Mapped[str] = mapped_column(String(16), default="offline")  # claude | offline (demo fixture)
    status: Mapped[str] = mapped_column(String(16), default="error")  # error | correct | unclear
    subject: Mapped[str] = mapped_column(String(32), default="")
    task_text: Mapped[str] = mapped_column(Text, default="")
    steps: Mapped[list] = mapped_column(default=list)  # [{n, text, verdict}]
    reading: Mapped[list] = mapped_column(default=list)  # transcription disagreements to confirm
    analysis: Mapped[dict] = mapped_column(default=dict)  # student_did, hidden_assumption, why_wrong, ...
    sheet: Mapped[list] = mapped_column(default=list)  # calculation sheet (every shown number)
    checks: Mapped[dict] = mapped_column(default=dict)  # verify.verify() result
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    scene: Mapped[dict] = mapped_column(default=dict)  # compiled scene, {} if none passed the checks
    scene_problems: Mapped[list] = mapped_column(default=list)
    node_id: Mapped[int | None] = mapped_column(ForeignKey("concept_nodes.id", ondelete="SET NULL"), nullable=True)
    path: Mapped[list] = mapped_column(default=list)  # [{id, title, kind, status}]
    node_proposed: Mapped[bool] = mapped_column(Boolean, default=False)
