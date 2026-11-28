"""Pydantic request/response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth -------------------------------------------------------------------
class LoginIn(BaseModel):
    username: str
    password: str


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    display_name: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=4, max_length=128)
    role: str = Field(default="student", pattern="^(student|tutor|lecturer)$")


class UserOut(ORM):
    id: int
    username: str
    display_name: str
    role: str


class TokenOut(BaseModel):
    token: str
    user: UserOut


# --- courses ----------------------------------------------------------------
class CourseIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=256)
    description: str = ""
    semester: str = ""
    exam_date: datetime | None = None


class CourseUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    semester: str | None = None
    exam_date: datetime | None = None


class CourseOut(ORM):
    id: int
    code: str
    title: str
    description: str
    semester: str
    exam_date: datetime | None
    join_code: str
    style_profile: dict
    my_role: str | None = None


class JoinIn(BaseModel):
    join_code: str


# --- documents --------------------------------------------------------------
class DocumentOut(ORM):
    id: int
    course_id: int
    title: str
    kind: str
    filename: str
    lecture_number: int | None
    page_count: int
    status: str
    error: str | None
    is_homework: bool
    created_at: datetime


class DocumentPage(BaseModel):
    page: int
    heading: str
    text: str


class DocumentDetail(DocumentOut):
    pages: list[DocumentPage] = []
    renderable: bool = False


class DocumentUpdate(BaseModel):
    title: str | None = None
    kind: str | None = Field(default=None, pattern="^(slides|script|exercise|exam|recording|other)$")
    lecture_number: int | None = None
    is_homework: bool | None = None


# --- tutor ------------------------------------------------------------------
class TutorAsk(BaseModel):
    question: str = Field(min_length=2, max_length=4000)
    session: str = Field(default="default", max_length=64)
    style: str = Field(default="standard", pattern="^(standard|simple|analogy|stepwise|translate)$")
    language: str | None = Field(default=None, max_length=40)


class TutorMessageOut(ORM):
    id: int
    role: str
    content: str
    sources: list
    meta: dict
    created_at: datetime


class SearchHit(BaseModel):
    document_id: int
    document_title: str
    kind: str
    page: int
    label: str
    heading: str
    snippet: str
    score: float


# --- questions --------------------------------------------------------------
class QuestionIn(BaseModel):
    text: str = Field(default="", max_length=2000)
    context: str = Field(default="general", pattern="^(lecture|slide|exercise|general)$")
    document_id: int | None = None
    page: int | None = None
    urgency: str = Field(default="normal", pattern="^(low|normal|high)$")
    is_marker: bool = False
    with_answer: bool = True


class QuestionOut(BaseModel):
    """Never contains the author: questions are anonymous."""

    id: int
    text: str
    context: str
    document_id: int | None
    page: int | None
    source_label: str | None = None
    urgency: str
    is_marker: bool
    status: str
    cluster_id: int | None
    votes: int
    has_voted: bool
    is_mine: bool
    tutor_answer: dict | None
    created_at: datetime


class SimilarQuestion(BaseModel):
    id: int
    text: str
    votes: int
    score: float
    has_voted: bool


# --- clusters & dashboard ---------------------------------------------------
class ClusterOut(ORM):
    id: int
    title: str
    summary: str
    learning_objective: str
    misconception: str
    document_id: int | None
    page: int | None
    chapter: str
    reference: str | None = None
    exam_relevance: float
    priority: float
    status: str
    size: int
    sample_questions: list[str] = []
    updated_at: datetime


class ClusterDetail(ClusterOut):
    questions: list[QuestionOut] = []


class ClusterUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=256)
    status: str | None = Field(default=None, pattern="^(open|addressed)$")


# --- materials ----------------------------------------------------------------
class GenerateIn(BaseModel):
    kind: str = Field(pattern="^(slide|exercise|faq)$")


class MaterialOut(ORM):
    id: int
    course_id: int
    cluster_id: int | None
    kind: str
    title: str
    content: dict
    sources: list
    status: str
    minutes_saved: int
    created_at: datetime
    reviewed_at: datetime | None


class MaterialUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=256)
    content: dict | None = None


class NotificationOut(ORM):
    id: int
    course_id: int
    text: str
    material_id: int | None
    read: bool
    created_at: datetime


# --- exercises ----------------------------------------------------------------
class ExerciseIn(BaseModel):
    topic: str = Field(min_length=2, max_length=256)
    document_id: int | None = None
    page: int | None = None


class AnswerIn(BaseModel):
    answer: str = Field(min_length=1, max_length=8000)


class ExerciseState(BaseModel):
    """Hints and solution are only included once revealed (no peeking via the API)."""

    id: int
    topic: str
    difficulty: int
    bloom_level: str
    statement: str
    sources: list
    hints_total: int
    hints: list[str]
    solution: str | None
    answer: str
    correct: bool | None
    feedback: str
    level: float
    created_at: datetime


# --- dialog modes -------------------------------------------------------------
class DialogStart(BaseModel):
    mode: str = Field(pattern="^(feynman|oral)$")
    topic: str = Field(min_length=2, max_length=256)


class DialogReply(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
