"""Tools available to harnessed agents.

All tools are read-only and scoped to `ctx.course` (and `ctx.user_id` where they concern a student).
Lecture sources found by any tool are registered in `ctx.data["sources"]` and numbered [S1], [S2], …
so every agent cites the same way and guardrails can check citations against what was actually read.
"""

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.agents.harness import RunContext, Tool
from app.models import (
    Chunk,
    ClusterComment,
    Document,
    ExamAttempt,
    ExamTask,
    Question,
    ResearchNote,
    StudentProblem,
    TopicLevel,
    TutorMessage,
)
from app.services.rag_service import Hit, retrieve

# --- source registry ----------------------------------------------------------------------


def sources(ctx: RunContext) -> list[Hit]:
    return ctx.data.setdefault("sources", [])


def register(ctx: RunContext, hits: list[Hit]) -> list[tuple[str, Hit]]:
    """Add hits to the run's numbered source list (deduplicated by chunk) and return their refs."""
    registry = sources(ctx)
    out = []
    for hit in hits:
        index = next((i for i, h in enumerate(registry) if h.chunk_id == hit.chunk_id), None)
        if index is None:
            registry.append(hit)
            index = len(registry) - 1
        out.append((f"S{index + 1}", hit))
    return out


def source_block(pairs: list[tuple[str, Hit]]) -> str:
    return "\n\n".join(f"[{ref}] ({h.label} – {h.heading})\n{h.text}" for ref, h in pairs) or "(no matching material)"


def cited_sources(ctx: RunContext, refs: set[str]) -> list[dict]:
    return [h.source(f"S{i}") for i, h in enumerate(sources(ctx), 1) if f"S{i}" in refs]


async def page_hit(ctx: RunContext, document_id: int, page: int) -> Hit | None:
    row = (
        await ctx.db.execute(
            select(Chunk, Document)
            .join(Document, Document.id == Chunk.document_id)
            .where(
                Chunk.document_id == document_id,
                Chunk.page == page,
                Chunk.course_id == ctx.course.id,
                Document.in_knowledge_base.is_(True),
            )
            .order_by(Chunk.chunk_index)
            .limit(1)
        )
    ).first()
    if not row:
        return None
    chunk, doc = row
    return Hit(
        chunk.id, doc.id, doc.title, doc.kind, doc.lecture_number, chunk.page, chunk.heading, chunk.text, 1.0, False
    )


# --- inputs ----------------------------------------------------------------------------------


class SearchIn(BaseModel):
    query: str = Field(description="What to look for, in the words of the lecture")
    k: int = Field(default=4, ge=1, le=8)


class PageIn(BaseModel):
    document_id: int
    page: int


class TopicIn(BaseModel):
    topic: str


class NoInput(BaseModel):
    pass


class ClusterIn(BaseModel):
    cluster_id: int


# --- implementations ----------------------------------------------------------------------------


async def _search_lecture(ctx: RunContext, args: SearchIn) -> str:
    hits = await retrieve(
        ctx.db, ctx.course.id, args.query, k=args.k, kinds=["slides", "script", "recording"], exclude_homework=True
    )
    return source_block(register(ctx, hits))


async def _search_exam_tasks(ctx: RunContext, args: SearchIn) -> str:
    hits = await retrieve(
        ctx.db, ctx.course.id, args.query, k=args.k, kinds=["exam", "exercise"], exclude_homework=True
    )
    return source_block(register(ctx, hits))


async def _search_recordings(ctx: RunContext, args: SearchIn) -> str:
    hits = await retrieve(ctx.db, ctx.course.id, args.query, k=args.k, kinds=["recording"])
    return source_block(register(ctx, hits))


async def _read_slide(ctx: RunContext, args: PageIn) -> str:
    hit = await page_hit(ctx, args.document_id, args.page)
    return source_block(register(ctx, [hit])) if hit else "(no such page)"


async def _get_research_note(ctx: RunContext, args: TopicIn) -> dict:
    note = await ctx.db.scalar(
        select(ResearchNote).where(
            ResearchNote.course_id == ctx.course.id, func.lower(ResearchNote.topic) == args.topic.lower()
        )
    )
    return {"topic": note.topic, **note.content} if note else {"topic": args.topic, "note": None}


async def _get_my_problems(ctx: RunContext, _: NoInput) -> list[dict]:
    if ctx.user_id is None:
        return []
    rows = await ctx.db.scalars(
        select(StudentProblem)
        .where(
            StudentProblem.user_id == ctx.user_id,
            StudentProblem.course_id == ctx.course.id,
            StudentProblem.status == "open",
        )
        .order_by(StudentProblem.severity.desc())
        .limit(8)
    )
    return [{"topic": p.topic, "kind": p.kind, "description": p.description} for p in rows.all()]


async def _get_student_evidence(ctx: RunContext, args: TopicIn) -> dict:
    """Everything the student did on one topic: problems, practice level, exam answers, tutor questions."""
    uid, cid, topic = ctx.user_id, ctx.course.id, args.topic
    problems = (
        await ctx.db.scalars(
            select(StudentProblem).where(
                StudentProblem.user_id == uid, StudentProblem.course_id == cid, StudentProblem.topic == topic
            )
        )
    ).all()
    level = await ctx.db.scalar(
        select(TopicLevel.level).where(
            TopicLevel.user_id == uid, TopicLevel.course_id == cid, TopicLevel.topic == topic
        )
    )
    exam_parts = []
    for attempt, task in (
        await ctx.db.execute(
            select(ExamAttempt, ExamTask)
            .join(ExamTask, ExamTask.id == ExamAttempt.task_id)
            .where(ExamAttempt.user_id == uid, ExamTask.course_id == cid)
        )
    ).all():
        if any(t["name"] == topic for t in task.topics):
            exam_parts += [
                {"task": task.title, "part": f["label"], "score": f["score"], "max": f["points"]}
                for f in attempt.feedback
            ]
    questions = await ctx.db.scalar(
        select(func.count(TutorMessage.id)).where(
            TutorMessage.user_id == uid,
            TutorMessage.course_id == cid,
            TutorMessage.role == "assistant",
            TutorMessage.meta["topic"].as_string() == topic,
        )
    )
    return {
        "topic": topic,
        "problems": [{"kind": p.kind, "description": p.description, "status": p.status} for p in problems],
        "practice_level": round(level, 2) if level is not None else None,
        "exam_answers": exam_parts,
        "tutor_questions": questions or 0,
    }


async def _get_cluster(ctx: RunContext, args: ClusterIn) -> dict:
    """Anonymous: question and comment texts only, never authors."""
    questions = (
        await ctx.db.scalars(select(Question.text).where(Question.cluster_id == args.cluster_id).limit(20))
    ).all()
    comments = (
        await ctx.db.scalars(
            select(ClusterComment.text).where(
                ClusterComment.cluster_id == args.cluster_id, ClusterComment.is_staff.is_(False)
            )
        )
    ).all()
    return {"questions": list(questions), "comments": list(comments)}


async def _get_problem_stats(ctx: RunContext, args: TopicIn) -> dict:
    """Anonymous aggregate of tracked student problems on a topic."""
    rows = (
        await ctx.db.execute(
            select(StudentProblem.kind, StudentProblem.description).where(
                StudentProblem.course_id == ctx.course.id,
                StudentProblem.status == "open",
                func.lower(StudentProblem.topic) == args.topic.lower(),
            )
        )
    ).all()
    kinds: dict[str, int] = {}
    for kind, _ in rows:
        kinds[kind] = kinds.get(kind, 0) + 1
    return {"topic": args.topic, "students": len(rows), "kinds": kinds, "examples": [d for _, d in rows][:5]}


# --- the tool catalogue ---------------------------------------------------------------------------

SEARCH_LECTURE = Tool(
    "search_lecture",
    "Search the lecture slides, scripts and recording transcripts. Returns numbered sources [S#] to cite.",
    SearchIn,
    _search_lecture,
)
SEARCH_EXAM_TASKS = Tool(
    "search_exam_tasks",
    "Search old exam tasks and non-graded exercises (with official solutions). Returns numbered sources.",
    SearchIn,
    _search_exam_tasks,
)
SEARCH_RECORDINGS = Tool(
    "search_recordings",
    "Search what the lecturer said in the lecture recordings (timestamped). Returns numbered sources.",
    SearchIn,
    _search_recordings,
)
READ_SLIDE = Tool("read_slide", "Read one slide/page of a course document.", PageIn, _read_slide)
GET_RESEARCH_NOTE = Tool(
    "get_research_note",
    "Get the research agent's lecture-faithful deep explanation of a topic, if one exists.",
    TopicIn,
    _get_research_note,
)
GET_MY_PROBLEMS = Tool(
    "get_my_problems",
    "The current student's open knowledge gaps and misconceptions, as tracked by the analysing agent.",
    NoInput,
    _get_my_problems,
)
GET_STUDENT_EVIDENCE = Tool(
    "get_student_evidence",
    "Everything the current student did on one topic: tracked problems, practice level, exam answers.",
    TopicIn,
    _get_student_evidence,
)
GET_CLUSTER = Tool(
    "get_cluster",
    "Anonymous texts of the questions and student comments in a problem cluster.",
    ClusterIn,
    _get_cluster,
)
GET_PROBLEM_STATS = Tool(
    "get_problem_stats",
    "Anonymous count of students with an open problem on a topic, by kind, with example descriptions.",
    TopicIn,
    _get_problem_stats,
)
