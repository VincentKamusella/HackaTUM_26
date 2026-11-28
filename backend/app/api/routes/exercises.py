from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, CurrentUser, course_access, get_course_role, is_staff_role
from app.core.ratelimit import rate_limit
from app.models import Exercise, ExerciseAttempt, TopicLevel, User
from app.schemas import AnswerIn, ExerciseIn, ExerciseState
from app.services.exercise_service import (
    apply_level_change,
    course_topics,
    create_exercise,
    get_attempt,
    get_level,
    grade_answer,
    level_delta,
)

router = APIRouter(tags=["exercises"])


async def _exercise(db: AsyncSession, user: User, exercise_id: int) -> Exercise:
    exercise = await db.get(Exercise, exercise_id)
    if not exercise:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aufgabe nicht gefunden")
    await course_access(db, user, exercise.course_id)
    role = await get_course_role(db, user, exercise.course_id)
    if exercise.created_for not in (None, user.id) and not is_staff_role(role):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aufgabe nicht gefunden")
    return exercise


async def _state(db: AsyncSession, exercise: Exercise, attempt: ExerciseAttempt, user: User) -> ExerciseState:
    level = await get_level(db, user.id, exercise.course_id, exercise.topic)
    done = attempt.solution_revealed or attempt.correct is True
    return ExerciseState(
        id=exercise.id,
        topic=exercise.topic,
        difficulty=exercise.difficulty,
        bloom_level=exercise.bloom_level,
        statement=exercise.statement,
        sources=exercise.sources,
        hints_total=len(exercise.hints),
        hints=exercise.hints[: attempt.hints_used] if not done else exercise.hints,
        solution=exercise.solution if done else None,
        answer=attempt.answer,
        correct=attempt.correct,
        feedback=attempt.feedback,
        level=round(level.level, 2),
        created_at=exercise.created_at,
    )


@router.get("/courses/{course_id}/exercises/topics")
async def topics(course_id: int, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    levels = dict(
        (
            await db.execute(
                select(TopicLevel.topic, TopicLevel.level).where(
                    TopicLevel.user_id == user.id, TopicLevel.course_id == course_id
                )
            )
        ).all()
    )
    return [{**t, "level": round(levels.get(t["name"], 2.0), 2)} for t in await course_topics(db, course_id)]


@router.post(
    "/courses/{course_id}/exercises",
    response_model=ExerciseState,
    status_code=201,
    dependencies=[rate_limit("exercise", 15)],
)
async def new_exercise(course_id: int, body: ExerciseIn, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    exercise = await create_exercise(db, course, user.id, body.topic, body.document_id, body.page)
    attempt = await get_attempt(db, exercise, user.id)
    await db.commit()
    return await _state(db, exercise, attempt, user)


@router.get("/courses/{course_id}/exercises", response_model=list[ExerciseState])
async def my_exercises(course_id: int, user: CurrentUser, db: DB, limit: int = 10):
    await course_access(db, user, course_id)
    exercises = (
        await db.scalars(
            select(Exercise)
            .where(Exercise.course_id == course_id, Exercise.created_for == user.id)
            .order_by(Exercise.id.desc())
            .limit(min(limit, 50))
        )
    ).all()
    return [await _state(db, e, await get_attempt(db, e, user.id), user) for e in exercises]


@router.get("/exercises/{exercise_id}", response_model=ExerciseState)
async def get_exercise(exercise_id: int, user: CurrentUser, db: DB):
    exercise = await _exercise(db, user, exercise_id)
    return await _state(db, exercise, await get_attempt(db, exercise, user.id), user)


@router.post("/exercises/{exercise_id}/hint", response_model=ExerciseState)
async def next_hint(exercise_id: int, user: CurrentUser, db: DB):
    """Graduated hints: 1 direction, 2 method, 3 first step – one at a time."""
    exercise = await _exercise(db, user, exercise_id)
    attempt = await get_attempt(db, exercise, user.id)
    if attempt.hints_used < len(exercise.hints):
        attempt.hints_used += 1
    await db.commit()
    return await _state(db, exercise, attempt, user)


@router.post("/exercises/{exercise_id}/check", response_model=ExerciseState, dependencies=[rate_limit("check", 20)])
async def check_answer(exercise_id: int, body: AnswerIn, user: CurrentUser, db: DB):
    exercise = await _exercise(db, user, exercise_id)
    attempt = await get_attempt(db, exercise, user.id)
    was_done = attempt.correct is True or attempt.solution_revealed
    grade = await grade_answer(exercise, body.answer)
    attempt.answer = body.answer
    attempt.feedback = grade["feedback"]
    if not was_done:
        attempt.correct = grade["correct"]
        if grade["correct"]:
            await apply_level_change(
                db, user.id, exercise.course_id, exercise.topic, level_delta(True, attempt.hints_used, False)
            )
    await db.commit()
    return await _state(db, exercise, attempt, user)


@router.post("/exercises/{exercise_id}/solution", response_model=ExerciseState)
async def reveal_solution(exercise_id: int, user: CurrentUser, db: DB):
    """Only after all hints were used or an answer was checked."""
    exercise = await _exercise(db, user, exercise_id)
    attempt = await get_attempt(db, exercise, user.id)
    if attempt.hints_used < len(exercise.hints) and attempt.correct is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Erst die Tipps nutzen oder eine Antwort prüfen lassen")
    if not attempt.solution_revealed and attempt.correct is not True:
        attempt.solution_revealed = True
        await apply_level_change(
            db, user.id, exercise.course_id, exercise.topic, level_delta(False, attempt.hints_used, True)
        )
    attempt.solution_revealed = True
    await db.commit()
    return await _state(db, exercise, attempt, user)
