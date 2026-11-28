"""Exercise mode: exam-relevant tasks, graduated hints, grading and adaptive difficulty."""

import re

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Course, Document, Exercise, ExerciseAttempt, TopicLevel
from app.services import llm
from app.services.agent_service import build_context, generate_exercise, offline_exercise
from app.services.embedding_service import tokenize
from app.services.rag_service import course_idf, course_terms, is_overview

DEFAULT_LEVEL = 2.0
EXAM_SIMILARITY_FULL = 0.45


async def course_topics(db: AsyncSession, course_id: int) -> list[dict]:
    """Content slides as practice topics, with exam relevance (best similarity to an old-exam chunk)."""
    rows = (
        await db.execute(
            select(Chunk, Document)
            .join(Document, Document.id == Chunk.document_id)
            .where(
                Chunk.course_id == course_id,
                Chunk.chunk_index == 0,
                Document.kind.in_(["slides", "script"]),
                Document.status == "ready",
                Document.in_knowledge_base.is_(True),
            )
            .order_by(Document.lecture_number.nulls_last(), Document.id, Chunk.page)
        )
    ).all()
    topics = []
    for chunk, doc in rows:
        if is_overview(doc.kind, chunk.page, chunk.heading) or not chunk.heading:
            continue
        distance = Chunk.embedding.cosine_distance(chunk.embedding)
        best = await db.scalar(
            select(1 - distance)
            .join(Document, Document.id == Chunk.document_id)
            .where(Chunk.course_id == course_id, Document.kind == "exam", Document.in_knowledge_base.is_(True))
            .order_by(distance)
            .limit(1)
        )
        relevance = max(0.0, min(1.0, float(best or 0) / EXAM_SIMILARITY_FULL))
        topics.append(
            {
                "name": chunk.heading,
                "document_id": doc.id,
                "page": chunk.page,
                "lecture_number": doc.lecture_number,
                "chapter": doc.title,
                "exam_relevance": round(relevance, 2),
            }
        )
    return topics


async def get_level(db: AsyncSession, user_id: int, course_id: int, topic: str) -> TopicLevel:
    level = await db.scalar(
        select(TopicLevel).where(
            TopicLevel.user_id == user_id, TopicLevel.course_id == course_id, TopicLevel.topic == topic
        )
    )
    if level is None:
        level = TopicLevel(user_id=user_id, course_id=course_id, topic=topic, level=DEFAULT_LEVEL)
        db.add(level)
        await db.flush()
    return level


# General words that make poor blanks even when they are rare in a course.
_GENERIC = re.compile(
    r"^(already|always|something|anything|nothing|everything|upwards?|downwards?|numeric|several|another|"
    r"itself|themselves|whether|because|actually|really|before|after|during|between|without|within|"
    r"possible|usually|typically|example|important|different|following|smallest|largest|detects?)$|ly$",
    re.I,
)


def make_cloze(line: str, idf: dict[str, float], terms: set[str] | frozenset = frozenset()) -> tuple[str, str] | None:
    """Blank out the most distinctive course term of a line: ("… ____ …", "word").

    Candidates are scored by course IDF, with a bonus for heading vocabulary (`terms`) and names.
    """
    best, best_score = None, 0.0
    rarest = max(idf.values(), default=0.0)

    def termhood(token: str) -> float:
        """Distinctive but recurring words are course terms; words used only once are often filler."""
        value = idf.get(token, 0.0)  # unknown words are no course terms
        return value * 0.5 if value >= rarest else value

    label_end = line.index(":") + 1 if ":" in line[:20] else 0  # skip "Given:"-style labels
    for match in re.finditer(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß-]{4,}", line):
        tokens = tokenize(match.group())
        word = match.group()
        if not tokens or match.start() < label_end or _GENERIC.search(word):
            continue
        # Technical terms and names (heading words, capitalised mid-sentence, hyphenated) make good blanks
        bonus = 1.5 if (word[0].isupper() and match.start() > 0) or "-" in word else 0.0
        bonus += 1.0 if any(t in terms for t in tokens) else 0.0
        if match.start() == 0 and not bonus:
            bonus = -1.0  # a sentence-initial verb ("Choose …") is rarely the concept
        score = max(termhood(t) for t in tokens) + bonus
        if score > best_score:
            best, best_score = match, score
    if best is None:
        return None
    return line[: best.start()] + "_____" + line[best.end() :], best.group()


def offline_concept_exercise(
    topic: str, slide_text: str, sources: list[dict], idf: dict[str, float], terms: set[str] | frozenset = frozenset()
) -> dict:
    """Easy level: cloze on the slide's key statements plus a short justification."""
    lines = [ln.strip(" -•") for ln in slide_text.splitlines()[1:] if len(ln.strip()) > 12]
    clozes = [c for c in (make_cloze(ln, idf, terms) for ln in lines) if c][:3]
    answers = [word for _, word in clozes]
    statement = f'Fill in the blanks on "{topic}" and justify each term in one sentence.\n' + (
        "\n".join(f"{i}. {text}" for i, (text, _) in enumerate(clozes, 1))
    )
    return {
        "title": f"Understanding: {topic}",
        "statement": statement,
        "hints": [
            f'Direction: all blanks are on the slide "{topic}" – what is its key statement?',
            "Method: the missing terms start with " + ", ".join(f'"{w[0]}…"' for w in answers) + ".",
            f'First step: the first blank is "{answers[0]}".' if answers else "First step: –",
        ],
        "solution": "\n".join(f"{i}. {w} – {line}" for i, (w, line) in enumerate(zip(answers, lines, strict=False), 1)),
        "difficulty": 1,
        "bloom_level": "remember",
        "sources": sources,
    }


async def create_exercise(
    db: AsyncSession, course: Course, user_id: int, topic: str, document_id: int | None = None, page: int | None = None
) -> Exercise:
    level = await get_level(db, user_id, course.id, topic)
    difficulty = max(1, min(5, round(level.level)))
    ctx = await build_context(db, course, None, topic)
    if document_id and page:
        # Make the selected topic slide the primary source.
        ctx.slides.sort(key=lambda h: 0 if (h.document_id, h.page) == (document_id, page) else 1)

    if llm.enabled():
        content, sources, _ = await generate_exercise(ctx, difficulty)
    elif difficulty <= 2 and ctx.slides:
        idf, terms = await course_idf(db, course.id), await course_terms(db, course.id)
        content = offline_concept_exercise(topic, ctx.slides[0].text, [ctx.slides[0].source("S1")], idf, terms)
        sources = content.pop("sources")
    else:
        content, sources = offline_exercise(ctx, difficulty)

    exercise = Exercise(
        course_id=course.id,
        topic=topic,
        difficulty=content.get("difficulty", difficulty),
        statement=content["statement"],
        hints=content["hints"][:3],
        solution=content["solution"],
        sources=sources,
        bloom_level=content.get("bloom_level", "apply"),
        created_for=user_id,
    )
    db.add(exercise)
    await db.commit()
    return exercise


async def get_attempt(db: AsyncSession, exercise: Exercise, user_id: int) -> ExerciseAttempt:
    attempt = await db.scalar(
        select(ExerciseAttempt)
        .where(ExerciseAttempt.exercise_id == exercise.id, ExerciseAttempt.user_id == user_id)
        .order_by(ExerciseAttempt.id.desc())
        .limit(1)
    )
    if attempt is None:
        attempt = ExerciseAttempt(exercise_id=exercise.id, user_id=user_id)
        db.add(attempt)
        await db.flush()
    return attempt


class Grade(BaseModel):
    correct: bool
    score: float = Field(description="0.0 to 1.0")
    feedback: str = Field(description="Encouraging feedback in English; points at gaps without revealing the solution")


async def grade_answer(exercise: Exercise, answer: str) -> dict:
    result = await llm.structured(
        "You grade a student's answer against the model solution. Be fair and accept equivalent approaches. "
        "In the feedback, name which part is missing or wrong, but do not reveal the solution.",
        f"TASK:\n{exercise.statement}\n\nMODEL SOLUTION:\n{exercise.solution}\n\nANSWER:\n{answer}",
        Grade,
        effort="low",
    )
    if result is not None:
        return {**result.model_dump(), "method": "llm"}
    return lexical_grade(exercise.solution, answer)


_CLOZE_KEY = re.compile(r"^\d+\. (.+?) – ", re.M)


def lexical_grade(solution: str, answer: str) -> dict:
    """Offline grading: share of the solution's key terms (and numbers) present in the answer.

    Cloze solutions ("1. term – sentence") are graded on the missing terms only.
    """
    cloze = _CLOZE_KEY.findall(solution)
    key = {t for w in cloze for t in tokenize(w)} or {t for t in tokenize(solution) if len(t) >= 4 or t.isdigit()}
    given = set(tokenize(answer))
    numbers = set(re.findall(r"\d+", solution))
    if not key:
        return {
            "correct": False,
            "score": 0.0,
            "feedback": "No automatic grading possible.",
            "method": "lexical",
        }
    score = len(key & given) / len(key)
    if numbers and numbers & set(re.findall(r"\d+", answer)):
        score = min(1.0, score + 0.15)
    correct = score >= 0.5
    feedback = (
        "Very good, the key points are there."
        if correct
        else f"Something is still missing: {len(key & given)} of {len(key)} key terms are there. "
        "Take the next hint or look at the source."
    )
    return {"correct": correct, "score": round(score, 2), "feedback": feedback, "method": "lexical"}


def level_delta(correct: bool, hints_used: int, solution_revealed: bool) -> float:
    """Adaptive difficulty: solved alone -> harder; needed everything -> easier."""
    if solution_revealed and not correct:
        return -0.5
    if not correct:
        return -0.25
    return {0: 0.75, 1: 0.5, 2: 0.25}.get(hints_used, 0.0)


async def apply_level_change(db: AsyncSession, user_id: int, course_id: int, topic: str, delta: float) -> float:
    level = await get_level(db, user_id, course_id, topic)
    level.level = max(1.0, min(5.0, level.level + delta))
    return level.level
