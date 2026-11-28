"""GDPR: data export (Art. 15/20) and account deletion (Art. 17)."""

from fastapi import APIRouter
from sqlalchemy import delete, select, update

from app.api.deps import DB, CurrentUser
from app.models import (
    ClusterComment,
    ConfusionSignal,
    Enrollment,
    ExamAttempt,
    Exercise,
    ExerciseAttempt,
    FlashcardReview,
    Notification,
    Question,
    StudentProblem,
    StudyGroupOptIn,
    TopicLevel,
    TutorMessage,
    User,
)

router = APIRouter(prefix="/auth/me", tags=["privacy"])


def _rows(objs, *fields) -> list[dict]:
    return [{f: (v.isoformat() if hasattr(v := getattr(o, f), "isoformat") else v) for f in fields} for o in objs]


@router.get("/export")
async def export_my_data(user: CurrentUser, db: DB):
    """Everything stored about the current user, as JSON."""

    async def all_of(model, *where):
        return (await db.scalars(select(model).where(*where))).all()

    return {
        "user": {"username": user.username, "display_name": user.display_name, "role": user.role},
        "enrollments": _rows(await all_of(Enrollment, Enrollment.user_id == user.id), "course_id", "role"),
        "questions": _rows(
            await all_of(Question, Question.author_id == user.id),
            "course_id",
            "text",
            "context",
            "document_id",
            "page",
            "urgency",
            "staff_reply",
            "created_at",
        ),
        "problem_board_comments": _rows(
            await all_of(ClusterComment, ClusterComment.author_id == user.id), "cluster_id", "text", "created_at"
        ),
        "tracked_problems": _rows(
            await all_of(StudentProblem, StudentProblem.user_id == user.id),
            "course_id",
            "topic",
            "kind",
            "description",
            "status",
            "last_seen",
        ),
        "exam_attempts": _rows(
            await all_of(ExamAttempt, ExamAttempt.user_id == user.id), "task_id", "answers", "score", "created_at"
        ),
        "tutor_messages": _rows(
            await all_of(TutorMessage, TutorMessage.user_id == user.id),
            "course_id",
            "mode",
            "role",
            "content",
            "created_at",
        ),
        "exercise_attempts": _rows(
            await all_of(ExerciseAttempt, ExerciseAttempt.user_id == user.id),
            "exercise_id",
            "hints_used",
            "answer",
            "correct",
            "created_at",
        ),
        "topic_levels": _rows(await all_of(TopicLevel, TopicLevel.user_id == user.id), "course_id", "topic", "level"),
        "flashcard_reviews": _rows(
            await all_of(FlashcardReview, FlashcardReview.user_id == user.id), "card_id", "repetitions", "due_at"
        ),
        "confusion_signals": _rows(
            await all_of(ConfusionSignal, ConfusionSignal.user_id == user.id),
            "course_id",
            "document_id",
            "page",
            "created_at",
        ),
        "notifications": _rows(await all_of(Notification, Notification.user_id == user.id), "text", "created_at"),
        "study_group_optins": _rows(
            await all_of(StudyGroupOptIn, StudyGroupOptIn.user_id == user.id), "course_id", "note"
        ),
    }


@router.delete("", status_code=204)
async def delete_my_account(user: CurrentUser, db: DB):
    """Delete the account. Questions and comments stay as anonymous course statistics without any link."""
    await db.execute(update(Question).where(Question.author_id == user.id).values(author_id=None))
    await db.execute(update(ClusterComment).where(ClusterComment.author_id == user.id).values(author_id=None))
    await db.execute(update(ConfusionSignal).where(ConfusionSignal.user_id == user.id).values(user_id=None))
    await db.execute(delete(Exercise).where(Exercise.created_for == user.id))
    await db.execute(delete(User).where(User.id == user.id))  # cascades: chats, attempts, problems, levels, ...
    await db.commit()
