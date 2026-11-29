"""Pydantic request/response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class SlideStyleUpdate(BaseModel):
    """A lecturer's intentional visual source for generated slides."""

    source_document_id: int | None = None
    layout_index: int | None = Field(default=None, ge=0)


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
    in_knowledge_base: bool = True
    visible_to_students: bool = True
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
    in_knowledge_base: bool | None = None
    visible_to_students: bool | None = None


# --- tutor ------------------------------------------------------------------
class TutorAsk(BaseModel):
    question: str = Field(min_length=2, max_length=4000)
    session: str = Field(default="default", max_length=64)
    mode: str = Field(default="tutor", pattern="^(tutor|study_pal)$")  # the chatbot's mode for this turn
    style: str = Field(default="standard", pattern="^(standard|simple|example|deeper)$")
    persona: str = Field(default="tutor", pattern="^(tutor|friend|strict)$")


# Study Pal keeps its analysis, claim ledger and repair state in the message meta; only these keys leave the API.
STUDY_PAL_PUBLIC = ("state", "question_count", "source_hint", "engine", "summary", "question_id", "web", "voice_free")


def public_study_pal_meta(meta: dict) -> dict:
    meta = meta or {}
    out = {k: meta[k] for k in STUDY_PAL_PUBLIC if k in meta}
    if meta.get("map_note"):  # what the turn put on the knowledge map; never the proposed node's model answer
        out["map_note"] = {k: v for k, v in meta["map_note"].items() if k != "new_node"}
    setup = meta.get("setup") or {}
    if setup:
        out |= {"topic": setup.get("topic"), "depth": setup.get("depth"), "started": True}
    out["private_progress"] = {
        "covered_count": len(meta.get("ledger_correct", [])) or len(meta.get("covered", [])),
        "open_gap_count": len(meta.get("open_gaps", [])),
    }
    return out


class TutorMessageOut(ORM):
    id: int
    role: str
    mode: str = "tutor"
    content: str
    sources: list
    meta: dict
    created_at: datetime

    @model_validator(mode="after")
    def _hide_private_state(self):
        if self.mode == "study_pal":
            self.meta = public_study_pal_meta(self.meta)
        elif (self.meta or {}).get("gap_check"):  # Delia's check: never the model answer or the hypothesis
            check = self.meta["gap_check"]
            public = {k: check[k] for k in ("status", "question", "title", "verdict", "topic") if k in check}
            self.meta = {**self.meta, "gap_check": public}
        return self


class SearchHit(BaseModel):
    document_id: int
    document_title: str
    kind: str
    page: int
    label: str
    heading: str
    snippet: str
    score: float


# --- private questions to the teaching team ---------------------------------
class QuestionIn(BaseModel):
    text: str = Field(min_length=5, max_length=2000)
    context: str = Field(default="general", pattern="^(general|lecture|exercise|exam)$")
    document_id: int | None = None
    page: int | None = None
    urgency: str = Field(default="normal", pattern="^(low|normal|high)$")
    with_answer: bool = True


class QuestionOut(BaseModel):
    """Never contains the author: staff see questions anonymously, other students not at all."""

    id: int
    text: str
    context: str
    document_id: int | None
    page: int | None
    source_label: str | None = None
    urgency: str
    status: str
    cluster_id: int | None
    is_mine: bool
    tutor_answer: dict | None
    staff_reply: str | None
    replied_at: datetime | None
    created_at: datetime


class StaffReplyIn(BaseModel):
    text: str = Field(min_length=2, max_length=4000)


class RelatedProblem(BaseModel):
    """A problem cluster similar to what a student is typing: comment there instead of asking alone."""

    id: int
    title: str
    size: int
    comment_count: int
    score: float


# --- clusters, comments & dashboard -------------------------------------------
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
    comment_count: int = 0
    concept_id: int | None = None  # matching node on the knowledge map, if any
    sample_questions: list[str] = []
    updated_at: datetime


class CommentIn(BaseModel):
    text: str = Field(min_length=2, max_length=2000)


class CommentOut(BaseModel):
    """Anonymous: shows only "You", "Student" or "Teaching team"."""

    id: int
    text: str
    author_label: str
    is_mine: bool
    is_staff: bool
    created_at: datetime


class ClusterDetail(ClusterOut):
    questions: list[QuestionOut] = []  # staff only; private questions are never shown to students
    comments: list[CommentOut] = []
    materials: list[dict] = []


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
    question_id: int | None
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


class StudyPalStart(BaseModel):
    session: str = Field(max_length=64)
    topic: str = Field(default="", max_length=256)  # empty: free round, the topic follows the conversation
    depth: str = Field(default="solid", pattern="^(rough|solid|almost_exam_ready)$")
    language: str = Field(default="en", pattern="^[a-z]{2}$")
    document_id: int | None = None  # the slide the student has open, optional
    page: int | None = None


class StudyPalEnd(BaseModel):
    session: str = Field(max_length=64)


class DialogReply(BaseModel):
    text: str = Field(min_length=1, max_length=6000)
