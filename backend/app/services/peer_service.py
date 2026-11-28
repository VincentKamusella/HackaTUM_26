"""Photo error analysis and study-group matching."""

import base64

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Course, Exercise, StudyGroupOptIn, User
from app.services import llm
from app.services.learning_service import build_knowledge_map, mastery

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024


class PhotoAnalysis(BaseModel):
    transcription: str = Field(description="The student's handwritten steps, transcribed, numbered")
    all_correct: bool
    first_error_step: int = Field(description="1-based number of the first wrong step, 0 if all correct")
    error_description: str = Field(description="What is wrong in that step, without giving the correct result")
    hint: str = Field(description="A nudge to find the fix themselves; never the solution")


async def analyze_photo(exercise: Exercise, image: bytes, media_type: str) -> PhotoAnalysis | None:
    return await llm.structured(
        "Du bist Tutor:in. Analysiere die fotografierte handschriftliche Lösung. Finde den ERSTEN fehlerhaften "
        "Schritt und beschreibe den Fehler, ohne das richtige Ergebnis oder die Musterlösung zu verraten. "
        "Gib einen Hinweis, wie der Studierende den Fehler selbst findet. Antworte auf Deutsch.",
        f"AUFGABE:\n{exercise.statement}\n\nMUSTERLÖSUNG (nur für dich, nicht verraten):\n{exercise.solution}",
        PhotoAnalysis,
        effort="medium",
        images=[
            {
                "type": "image",
                "source": {"type": "base64", "media_type": media_type, "data": base64.b64encode(image).decode()},
            }
        ],
    )


async def study_matches(db: AsyncSession, course: Course, user: User, limit: int = 3) -> list[dict]:
    """Opted-in peers whose strengths complement the user's gaps (and vice versa)."""
    peers = (
        await db.execute(
            select(User, StudyGroupOptIn.note)
            .join(StudyGroupOptIn, StudyGroupOptIn.user_id == User.id)
            .where(StudyGroupOptIn.course_id == course.id, User.id != user.id)
        )
    ).all()
    if not peers:
        return []
    topics = await build_knowledge_map(db, course)
    mine = await mastery(db, course.id, user.id, topics)
    matches = []
    for peer, note in peers:
        theirs = await mastery(db, course.id, peer.id, topics)
        they_help = sorted(
            (t for t in topics if theirs[t.id] - mine[t.id] >= 0.15), key=lambda t: mine[t.id] - theirs[t.id]
        )
        i_help = sorted(
            (t for t in topics if mine[t.id] - theirs[t.id] >= 0.15), key=lambda t: theirs[t.id] - mine[t.id]
        )
        score = sum(theirs[t.id] - mine[t.id] for t in they_help) + sum(mine[t.id] - theirs[t.id] for t in i_help)
        matches.append(
            {
                "user_id": peer.id,
                "name": peer.display_name,
                "note": note,
                "score": round(score, 2),
                "they_can_help_with": [t.name for t in they_help[:3]],
                "you_can_help_with": [t.name for t in i_help[:3]],
            }
        )
    matches.sort(key=lambda m: -m["score"])
    return matches[:limit]
