"""SQLAlchemy ORM models. One module keeps the schema easy to scan during the hackathon."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import ClassVar

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core.config import get_settings

EMBED_DIM = get_settings().embedding_dim


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {dict: JSON, list: JSON}


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Role(StrEnum):
    student = "student"
    tutor = "tutor"
    lecturer = "lecturer"


class DocumentKind(StrEnum):
    slides = "slides"
    script = "script"
    exercise = "exercise"
    exam = "exam"
    recording = "recording"
    other = "other"


class MaterialKind(StrEnum):
    slide = "slide"
    exercise = "exercise"
    exam = "exam"
    faq = "faq"
    tutorial = "tutorial"


class MaterialStatus(StrEnum):
    draft = "draft"
    published = "published"
    rejected = "rejected"


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(128))
    password_hash: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16), default=Role.student)


class Course(TimestampMixin, Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(Text, default="")
    semester: Mapped[str] = mapped_column(String(32), default="")
    exam_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    join_code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    # Learned from the knowledge base: language, notation, tone, layout hints.
    style_profile: Mapped[dict] = mapped_column(default=dict)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))


class Enrollment(Base):
    __tablename__ = "enrollments"
    __table_args__ = (UniqueConstraint("user_id", "course_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16), default=Role.student)


class Document(TimestampMixin, Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(256))
    kind: Mapped[str] = mapped_column(String(16), default=DocumentKind.slides)
    filename: Mapped[str] = mapped_column(String(256))
    path: Mapped[str] = mapped_column(String(512))
    mime: Mapped[str] = mapped_column(String(128), default="")
    lecture_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="processing")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Homework mode: tutor only gives hints for currently graded assignments.
    is_homework: Mapped[bool] = mapped_column(Boolean, default=False)
    # Knowledge base: the agents (tutor, research, analysing, teaching assistant) read and cite it.
    in_knowledge_base: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # Students may open it (and find it in shared exam practice folders).
    visible_to_students: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    chunks: Mapped[list["Chunk"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    page: Mapped[int] = mapped_column(Integer)  # 1-based page / slide number
    chunk_index: Mapped[int] = mapped_column(Integer, default=0)
    heading: Mapped[str] = mapped_column(String(512), default="")
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBED_DIM))

    document: Mapped[Document] = relationship(back_populates="chunks")


class Cluster(TimestampMixin, Base):
    __tablename__ = "clusters"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(256))
    summary: Mapped[str] = mapped_column(Text, default="")
    learning_objective: Mapped[str] = mapped_column(Text, default="")
    misconception: Mapped[str] = mapped_column(Text, default="")
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chapter: Mapped[str] = mapped_column(String(256), default="")
    exam_relevance: Mapped[float] = mapped_column(Float, default=0.0)
    priority: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | addressed
    size: Mapped[int] = mapped_column(Integer, default=0)  # private questions in the cluster
    labeled_size: Mapped[int] = mapped_column(Integer, default=0)  # size when the AI label was written
    centroid: Mapped[list[float]] = mapped_column(Vector(EMBED_DIM))
    # Python-side timestamps: server-side onupdate would expire the attribute (lazy load fails in async).
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class Question(TimestampMixin, Base):
    """A private question to the teaching team. Only the author and staff see it; staff never see the author."""

    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    # Stored so the author can see their own questions and replies; never exposed to staff (anonymity).
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    context: Mapped[str] = mapped_column(String(16), default="general")  # general|lecture|exercise|exam
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    urgency: Mapped[str] = mapped_column(String(8), default="normal")  # low|normal|high
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBED_DIM))
    cluster_id: Mapped[int | None] = mapped_column(ForeignKey("clusters.id", ondelete="SET NULL"), nullable=True)
    tutor_answer: Mapped[dict | None] = mapped_column(nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | answered
    staff_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    replied_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ClusterComment(TimestampMixin, Base):
    """Students (anonymously) and staff discuss a problem cluster on the problem board."""

    __tablename__ = "cluster_comments"

    id: Mapped[int] = mapped_column(primary_key=True)
    cluster_id: Mapped[int] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_staff: Mapped[bool] = mapped_column(Boolean, default=False)
    text: Mapped[str] = mapped_column(Text)


class Material(TimestampMixin, Base):
    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    cluster_id: Mapped[int | None] = mapped_column(ForeignKey("clusters.id", ondelete="SET NULL"), nullable=True)
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(256))
    content: Mapped[dict] = mapped_column(default=dict)
    sources: Mapped[list] = mapped_column(default=list)
    status: Mapped[str] = mapped_column(String(16), default=MaterialStatus.draft)
    minutes_saved: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Notification(TimestampMixin, Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text)
    material_id: Mapped[int | None] = mapped_column(ForeignKey("materials.id", ondelete="CASCADE"), nullable=True)
    question_id: Mapped[int | None] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), nullable=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)


class TutorMessage(TimestampMixin, Base):
    __tablename__ = "tutor_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    session: Mapped[str] = mapped_column(String(64), default="default")
    mode: Mapped[str] = mapped_column(String(16), default="tutor")  # tutor | feynman | oral
    role: Mapped[str] = mapped_column(String(16))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    sources: Mapped[list] = mapped_column(default=list)
    meta: Mapped[dict] = mapped_column(default=dict)


class Exercise(TimestampMixin, Base):
    __tablename__ = "exercises"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    topic: Mapped[str] = mapped_column(String(256))
    difficulty: Mapped[int] = mapped_column(Integer, default=2)  # 1..5
    statement: Mapped[str] = mapped_column(Text)
    hints: Mapped[list] = mapped_column(default=list)  # [direction, method, first step]
    solution: Mapped[str] = mapped_column(Text)
    sources: Mapped[list] = mapped_column(default=list)
    bloom_level: Mapped[str] = mapped_column(String(32), default="apply")
    created_for: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class ExerciseAttempt(TimestampMixin, Base):
    __tablename__ = "exercise_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    exercise_id: Mapped[int] = mapped_column(ForeignKey("exercises.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    hints_used: Mapped[int] = mapped_column(Integer, default=0)
    solution_revealed: Mapped[bool] = mapped_column(Boolean, default=False)
    answer: Mapped[str] = mapped_column(Text, default="")
    correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    feedback: Mapped[str] = mapped_column(Text, default="")


class TopicLevel(Base):
    """Adaptive difficulty: per-student skill estimate per topic (1.0 .. 5.0)."""

    __tablename__ = "topic_levels"
    __table_args__ = (UniqueConstraint("user_id", "course_id", "topic"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    topic: Mapped[str] = mapped_column(String(256))
    level: Mapped[float] = mapped_column(Float, default=2.0)


class Topic(Base):
    """Course topic for the knowledge map (derived from the knowledge base)."""

    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(Text, default="")
    order: Mapped[int] = mapped_column(Integer, default=0)
    exam_relevance: Mapped[float] = mapped_column(Float, default=0.0)
    prerequisites: Mapped[list] = mapped_column(default=list)  # topic ids
    refs: Mapped[list] = mapped_column(default=list)  # [{document_id, page}]


class ConfusionSignal(TimestampMixin, Base):
    """Live "I'm lost" button during a lecture."""

    __tablename__ = "confusion_signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Flashcard(TimestampMixin, Base):
    __tablename__ = "flashcards"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    front: Mapped[str] = mapped_column(Text)
    back: Mapped[str] = mapped_column(Text)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)


class FlashcardReview(Base):
    """SM-2 spaced repetition state per student and card."""

    __tablename__ = "flashcard_reviews"
    __table_args__ = (UniqueConstraint("user_id", "card_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    card_id: Mapped[int] = mapped_column(ForeignKey("flashcards.id", ondelete="CASCADE"))
    ease: Mapped[float] = mapped_column(Float, default=2.5)
    interval_days: Mapped[float] = mapped_column(Float, default=0.0)
    repetitions: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class StudyGroupOptIn(TimestampMixin, Base):
    """Explicit consent to be matched (and shown by name) to other opted-in students."""

    __tablename__ = "study_group_optins"
    __table_args__ = (UniqueConstraint("user_id", "course_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    note: Mapped[str] = mapped_column(String(200), default="")  # e.g. "Mon/Wed evenings, library"


class StudentProblem(Base):
    """A knowledge gap or misconception of one student, tracked by the analysing agent.

    Students see their own problems; staff only ever see anonymous aggregates per topic.
    """

    __tablename__ = "student_problems"
    __table_args__ = (UniqueConstraint("user_id", "course_id", "topic", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    topic: Mapped[str] = mapped_column(String(256))
    kind: Mapped[str] = mapped_column(String(16), default="gap")  # gap | misconception | struggle
    description: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[list] = mapped_column(default=list)  # [{source, text, at}] newest last, capped
    severity: Mapped[float] = mapped_column(Float, default=0.5)  # 0..1
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | resolved
    refs: Mapped[list] = mapped_column(default=list)  # slide references to review
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class ResearchNote(TimestampMixin, Base):
    """Lecture-faithful deep explanation of a topic, written by the research agent for the tutor."""

    __tablename__ = "research_notes"
    __table_args__ = (UniqueConstraint("course_id", "topic"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    topic: Mapped[str] = mapped_column(String(256))
    content: Mapped[dict] = mapped_column(default=dict)
    sources: Mapped[list] = mapped_column(default=list)
    engine: Mapped[str] = mapped_column(String(16), default="offline")
    guardrails: Mapped[dict] = mapped_column(default=dict)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBED_DIM))


class AgentRun(TimestampMixin, Base):
    """Trace of one harnessed agent run: tool calls, guardrail results, engine, duration."""

    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    agent: Mapped[str] = mapped_column(String(32), index=True)
    task: Mapped[str] = mapped_column(String(64))
    engine: Mapped[str] = mapped_column(String(16))  # claude | offline
    status: Mapped[str] = mapped_column(String(16))  # ok | guardrail | error
    steps: Mapped[list] = mapped_column(default=list)  # [{tool, input, output_preview}]
    guardrails: Mapped[list] = mapped_column(default=list)  # [{name, passed, detail}]
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str] = mapped_column(Text, default="")


class ExamTask(Base):
    """A real task from an uploaded old exam, split into subtasks with the official solution."""

    __tablename__ = "exam_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    page: Mapped[int] = mapped_column(Integer)
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(256))
    points: Mapped[int] = mapped_column(Integer, default=0)
    preamble: Mapped[str] = mapped_column(Text, default="")  # given data shared by all subtasks
    parts: Mapped[list] = mapped_column(default=list)  # [{label, text, points, solution}]
    topics: Mapped[list] = mapped_column(default=list)  # [{name, document_id, page, label}]


class ExamAttempt(TimestampMixin, Base):
    __tablename__ = "exam_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("exam_tasks.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    answers: Mapped[dict] = mapped_column(default=dict)  # label -> answer
    feedback: Mapped[list] = mapped_column(default=list)  # [{label, score, points, verdict, feedback, gap}]
    score: Mapped[float] = mapped_column(Float, default=0.0)  # achieved points
    max_points: Mapped[int] = mapped_column(Integer, default=0)
    hints: Mapped[dict] = mapped_column(default=dict)  # label -> hints revealed so far
    revealed: Mapped[list] = mapped_column(default=list)  # labels whose official solution was revealed


# --- concept map: hierarchical knowledge map down to atomic skills ---------------------------


class ConceptNode(Base):
    """One node of the course's concept map: a topic, a concept or an atomic skill.

    Nodes form a DAG through ConceptEdge (parent requires child); a basic skill such as
    "closed integral" can be needed by several topics. Atoms carry a check question and
    known misconceptions, which the offline diagnosis matches against a student's steps.
    """

    __tablename__ = "concept_nodes"
    __table_args__ = (UniqueConstraint("course_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(16), default="concept")  # topic | concept | atom
    order: Mapped[int] = mapped_column(Integer, default=0)
    refs: Mapped[list] = mapped_column(default=list)  # ["Lecture 2, slide 4", ...] or [{document_id, page}]
    misconceptions: Mapped[list] = mapped_column(default=list)  # [{id, label, signals: [regex]}]
    check: Mapped[dict] = mapped_column(default=dict)  # {question, answer, accept: [str]}
    source: Mapped[str] = mapped_column(String(16), default="seed")  # seed | research | lecturer | analysis
    approved: Mapped[bool] = mapped_column(Boolean, default=True)
    explanation: Mapped[dict] = mapped_column(default=dict)  # cache: {text, sources, engine, at}
    # map growth (services/concept_growth.py): nodes proposed by the error-analysis agent wait for staff.
    # approved == (status == "confirmed") for these; "merged" nodes point to the node that replaced them.
    status: Mapped[str] = mapped_column(String(12), default="confirmed")  # confirmed | proposed | rejected | merged
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    merged_into_id: Mapped[int | None] = mapped_column(
        ForeignKey("concept_nodes.id", ondelete="SET NULL"), nullable=True, default=None
    )


class ConceptEdge(Base):
    __tablename__ = "concept_edges"
    __table_args__ = (UniqueConstraint("parent_id", "child_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[int] = mapped_column(ForeignKey("concept_nodes.id", ondelete="CASCADE"), index=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("concept_nodes.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(Text, default="")  # why the parent needs the child (proposed edges)


class ConceptLink(Base):
    """Which concept nodes an old-exam subtask needs (by task number, so it survives re-parsing)."""

    __tablename__ = "concept_links"
    __table_args__ = (UniqueConstraint("course_id", "task_number", "part_label", "node_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    task_number: Mapped[int] = mapped_column(Integer)
    part_label: Mapped[str] = mapped_column(String(4))
    node_id: Mapped[int] = mapped_column(ForeignKey("concept_nodes.id", ondelete="CASCADE"))
    slips: Mapped[list] = mapped_column(default=list)  # regexes of known calculation slips for this subtask


class ConceptState(Base):
    """A student's state on one node: unknown | suspected | gap | mastered, with evidence."""

    __tablename__ = "concept_states"
    __table_args__ = (UniqueConstraint("user_id", "node_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    node_id: Mapped[int] = mapped_column(ForeignKey("concept_nodes.id", ondelete="CASCADE"), index=True)
    state: Mapped[str] = mapped_column(String(16), default="unknown")
    evidence: Mapped[list] = mapped_column(default=list)  # [{source, text, at}] newest last
    reflection: Mapped[str] = mapped_column(Text, default="")
    self_rating: Mapped[str | None] = mapped_column(String(16), nullable=True)  # not_yet | partly | got_it
    self_rated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class Diagnosis(TimestampMixin, Base):
    """Error analysis of one uploaded solution to an old-exam task."""

    __tablename__ = "diagnoses"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("exam_tasks.id", ondelete="CASCADE"), index=True)
    engine: Mapped[str] = mapped_column(String(16), default="offline")
    steps: Mapped[list] = mapped_column(default=list)  # transcribed steps
    findings: Mapped[list] = mapped_column(default=list)  # validated findings
    summary: Mapped[str] = mapped_column(Text, default="")


from app.models.analysis import ErrorAnalysis  # noqa: E402, F401  (error-analysis agent)
from app.models.tutor_chat import TutorChat, TutorFolder  # noqa: E402, F401  (AI tutor chat list)
from app.models.practice_folder import PracticeFolder, PracticeItem, StudentFile  # noqa: E402, F401  (exam practice folders)
