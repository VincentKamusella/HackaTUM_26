"""Real exam practice: tasks from old exams with per-subtask feedback, hints, readiness and personal focus."""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import analyst
from app.agents.harness import RunContext
from app.agents.tools import page_hit
from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.core.ratelimit import rate_limit
from app.models import Course, Document, ExamAttempt, ExamTask, User
from app.services.exam_practice import hints_for, part_by_label

router = APIRouter(tags=["exam practice"])

MAX_HINTS = 3


class CheckIn(BaseModel):
    answers: dict[str, str] = Field(description="Subtask label -> answer")


class PartIn(BaseModel):
    label: str = Field(min_length=1, max_length=2)


async def _task(db: AsyncSession, user: User, task_id: int) -> tuple[ExamTask, Course]:
    task = await db.get(ExamTask, task_id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exam task not found")
    course = await course_access(db, user, task.course_id)
    if not is_staff_role(await get_course_role(db, user, task.course_id) or ""):
        document = await db.get(Document, task.document_id)
        if document and not document.visible_to_students:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Exam task not found")  # the lecturer hid the exam
    return task, course


async def _attempt(db: AsyncSession, task: ExamTask, user_id: int) -> ExamAttempt:
    attempt = await db.scalar(select(ExamAttempt).where(ExamAttempt.task_id == task.id, ExamAttempt.user_id == user_id))
    if attempt is None:
        attempt = ExamAttempt(task_id=task.id, user_id=user_id, max_points=task.points)
        db.add(attempt)
        await db.flush()
    return attempt


def _state(task: ExamTask, attempt: ExamAttempt | None, readiness: dict | None = None) -> dict:
    """Solutions and hints only once unlocked: no peeking through the API."""
    feedback = {f["label"]: f for f in (attempt.feedback if attempt else [])}
    revealed = set(attempt.revealed) if attempt else set()
    hints = attempt.hints if attempt else {}
    return {
        "id": task.id,
        "number": task.number,
        "title": task.title,
        "points": task.points,
        "preamble": task.preamble,
        "topics": task.topics,
        "source": {"document_id": task.document_id, "page": task.page},
        "parts": [
            {
                "label": p["label"],
                "text": p["text"],
                "points": p["points"],
                "topic": p.get("topic", ""),
                "answer": (attempt.answers if attempt else {}).get(p["label"], ""),
                "feedback": feedback.get(p["label"]),
                "hints": hints.get(p["label"], []),
                "hints_left": MAX_HINTS - len(hints.get(p["label"], [])),
                "solution": p["solution"] if p["label"] in revealed else None,
            }
            for p in task.parts
        ],
        "score": attempt.score if attempt else None,
        "readiness": readiness,
    }


@router.get("/courses/{course_id}/exam-practice")
async def list_tasks(course_id: int, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    stmt = select(ExamTask).where(ExamTask.course_id == course_id)
    if not is_staff_role(await get_course_role(db, user, course_id) or ""):
        stmt = stmt.join(Document, Document.id == ExamTask.document_id).where(Document.visible_to_students.is_(True))
    tasks = (await db.scalars(stmt.order_by(ExamTask.number))).all()
    attempts = {
        a.task_id: a
        for a in (
            await db.scalars(
                select(ExamAttempt).where(
                    ExamAttempt.user_id == user.id, ExamAttempt.task_id.in_([t.id for t in tasks])
                )
            )
        ).all()
    }
    out = []
    for task in tasks:
        attempt = attempts.get(task.id)
        out.append(
            {
                "id": task.id,
                "document_id": task.document_id,
                "number": task.number,
                "title": task.title,
                "points": task.points,
                "parts": len(task.parts),
                "topics": [t["name"] for t in task.topics],
                "score": attempt.score if attempt and attempt.feedback else None,
                "readiness": await analyst.readiness(db, course_id, user.id, task),
            }
        )
    return out


@router.get("/exam-tasks/{task_id}")
async def get_task(task_id: int, user: CurrentUser, db: DB):
    task, course = await _task(db, user, task_id)
    attempt = await db.scalar(select(ExamAttempt).where(ExamAttempt.task_id == task.id, ExamAttempt.user_id == user.id))
    return _state(task, attempt, await analyst.readiness(db, course.id, user.id, task))


@router.post("/exam-tasks/{task_id}/check", dependencies=[rate_limit("exam-check", 20)])
async def check(task_id: int, body: CheckIn, user: CurrentUser, db: DB):
    """Grade the submitted subtasks against the official solution; the analysing agent tracks the gaps."""
    task, course = await _task(db, user, task_id)
    attempt = await _attempt(db, task, user.id)
    feedback = {f["label"]: f for f in attempt.feedback}
    answers = dict(attempt.answers)
    for label, answer in body.answers.items():
        part = part_by_label(task, label)
        if part is None or not answer.strip():
            continue
        answers[label] = answer.strip()[:6000]
        feedback[label] = await analyst.grade_part(db, course, user.id, task, part, answer)
    attempt.answers = answers
    attempt.feedback = [feedback[p["label"]] for p in task.parts if p["label"] in feedback]
    attempt.score = sum(f["achieved"] for f in attempt.feedback)
    attempt.max_points = task.points
    await db.commit()
    return _state(task, attempt, await analyst.readiness(db, course.id, user.id, task))


@router.post("/exam-tasks/{task_id}/hint")
async def hint(task_id: int, body: PartIn, user: CurrentUser, db: DB):
    """Graduated hints per subtask: direction, method, first step – one at a time."""
    task, course = await _task(db, user, task_id)
    part = part_by_label(task, body.label)
    if part is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Subtask not found")
    attempt = await _attempt(db, task, user.id)
    given = list(attempt.hints.get(part["label"], []))
    if len(given) < MAX_HINTS:
        topic = next((t for t in task.topics if t["name"] == part.get("topic")), None)
        slide = await page_hit(RunContext(db=db, course=course), topic["document_id"], topic["page"]) if topic else None
        given.append(hints_for(task, part, slide.text if slide else "")[len(given)])
    attempt.hints = {**attempt.hints, part["label"]: given}
    await db.commit()
    return _state(task, attempt)


@router.post("/exam-tasks/{task_id}/solution")
async def solution(task_id: int, body: PartIn, user: CurrentUser, db: DB):
    """The official solution of a subtask, only after an answer was checked or all hints were used."""
    task, _ = await _task(db, user, task_id)
    part = part_by_label(task, body.label)
    if part is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Subtask not found")
    attempt = await _attempt(db, task, user.id)
    answered = any(f["label"] == part["label"] for f in attempt.feedback)
    if not answered and len(attempt.hints.get(part["label"], [])) < MAX_HINTS:
        raise HTTPException(status.HTTP_409_CONFLICT, "Check an answer or use all hints first")
    attempt.revealed = sorted(set(attempt.revealed) | {part["label"]})
    await db.commit()
    return _state(task, attempt)


@router.get("/courses/{course_id}/me/focus")
async def my_focus(course_id: int, user: CurrentUser, db: DB):
    """The student's individual start page: tracked problems, exam readiness and next steps."""
    course = await course_access(db, user, course_id)
    return await analyst.focus(db, course, user.id)
