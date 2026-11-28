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
