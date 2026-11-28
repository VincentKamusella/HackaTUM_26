from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import DB, CurrentUser, course_access
from app.models import Flashcard
from app.services.learning_service import (
    due_cards,
    flashcard_stats,
    knowledge_map,
    review_card,
    study_plan,
)

router = APIRouter(tags=["learning"])


class ReviewIn(BaseModel):
    grade: int = Field(ge=0, le=5, description="0-2 forgotten, 3 hard, 4 good, 5 easy")


@router.get("/courses/{course_id}/flashcards/due")
async def flashcards_due(course_id: int, user: CurrentUser, db: DB, limit: int = 20):
    await course_access(db, user, course_id)
    return {
        "cards": await due_cards(db, course_id, user.id, min(limit, 100)),
        "stats": await flashcard_stats(db, course_id, user.id),
    }


@router.post("/flashcards/{card_id}/review")
async def review(card_id: int, body: ReviewIn, user: CurrentUser, db: DB):
    card = await db.get(Flashcard, card_id)
    if not card:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Karte nicht gefunden")
    await course_access(db, user, card.course_id)
    r = await review_card(db, card, user.id, body.grade)
    return {
        "due_at": r.due_at,
        "interval_days": r.interval_days,
        "ease": round(r.ease, 2),
        "repetitions": r.repetitions,
    }


@router.get("/courses/{course_id}/knowledge-map")
async def get_knowledge_map(course_id: int, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    return await knowledge_map(db, course, user.id)


@router.get("/courses/{course_id}/study-plan")
async def get_study_plan(course_id: int, user: CurrentUser, db: DB):
    course = await course_access(db, user, course_id)
    return await study_plan(db, course, user.id)
