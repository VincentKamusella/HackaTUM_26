"""Dialog modes: Feynman mode (student explains, AI plays a confused peer) and oral exam simulator.

State lives in tutor_messages (mode + session); the first assistant message carries the topic
setup in `meta`, so every turn can be recomputed from the database.
"""

import uuid

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Course, TutorMessage
from app.services import llm
from app.services.agent_service import build_context, split_task
from app.services.embedding_service import tokenize
from app.services.exercise_service import lexical_grade

MAX_ORAL_QUESTIONS = 4
GRADE_SCALE = ((0.85, "1.3"), (0.7, "2.0"), (0.55, "2.7"), (0.4, "3.7"), (0.0, "5.0"))  # rough German grade scale


def key_points(slide_text: str) -> list[str]:
    return [ln.strip(" -•") for ln in slide_text.splitlines()[1:] if len(ln.strip()) > 12][:6]


def point_covered(point: str, text_tokens: set[str], ignore: set[str] = frozenset()) -> bool:
    """A key point counts as explained if the explanation shares enough of its terms (topic words excluded)."""
    tokens = {t for t in tokenize(point) if len(t) >= 4} - ignore
    return bool(tokens) and len(tokens & text_tokens) / len(tokens) >= 0.4


class FeynmanTurn(BaseModel):
    reply: str = Field(description="In-character reply as a confused fellow student: one honest follow-up question")
    covered_points: list[int] = Field(description="Indices of key points the student has explained correctly so far")
    misconceptions: list[str] = Field(description="Wrong statements in the student's explanation, empty if none")


class OralGrade(BaseModel):
    score: float = Field(description="0.0 to 1.0 for the last answer")
    feedback: str = Field(description="Short examiner feedback on the last answer, English")
    next_question: str = Field(description="Next oral exam question in the examiner's style, empty if finished")


async def _setup(db: AsyncSession, course: Course, topic: str) -> dict:
    ctx = await build_context(db, course, None, topic)
    slide = ctx.slides[0] if ctx.slides else None
    points = key_points(slide.text) if slide else []
    questions = [f"Please explain: {topic}. What is it about at its core?"]
    questions += [f'Explain the following statement from the lecture: "{p}" – why does it hold?' for p in points[1:3]]
    if ctx.tasks:
        task_lines, _ = split_task(ctx.tasks[0])
        if task_lines:
            questions.append(f"How would you approach this exam task? {task_lines[-1]}")
    return {
        "topic": topic,
        "points": points,
        "questions": questions[:MAX_ORAL_QUESTIONS],
        "expected": [slide.text if slide else ""] + points[1:3] + ([ctx.tasks[0].text] if ctx.tasks else []),
        "sources": [h.source(f"S{i}") for i, h in enumerate(ctx.sources[:3], 1)],
        "slide_text": slide.text if slide else "",
    }


async def _history(db: AsyncSession, course_id: int, user_id: int, session: str) -> list[TutorMessage]:
    return list(
        (
            await db.scalars(
                select(TutorMessage)
                .where(
                    TutorMessage.course_id == course_id,
                    TutorMessage.user_id == user_id,
                    TutorMessage.session == session,
                )
                .order_by(TutorMessage.id)
            )
        ).all()
    )


def _add(db, course_id, user_id, session, mode, role, content, sources=None, meta=None) -> TutorMessage:
    msg = TutorMessage(
        course_id=course_id,
        user_id=user_id,
        session=session,
        mode=mode,
        role=role,
        content=content,
        sources=sources or [],
        meta=meta or {},
    )
    db.add(msg)
    return msg


async def start(db: AsyncSession, course: Course, user_id: int, mode: str, topic: str) -> tuple[str, TutorMessage]:
    session = f"{mode}-{uuid.uuid4().hex[:10]}"
    setup = await _setup(db, course, topic)
    if mode == "feynman":
        text = (
            f'Hey, I am sitting in front of "{topic}" and I don\'t get it at all 😅 '
            "Can you explain it to me as if I had missed the lecture?"
        )
    else:
        text = f'Good morning. We start with the topic "{topic}". {setup["questions"][0]}'
    msg = _add(db, course.id, user_id, session, mode, "assistant", text, setup["sources"], {"setup": setup, "turn": 0})
    await db.commit()
    return session, msg


async def reply(db: AsyncSession, course: Course, user_id: int, session: str, text: str) -> TutorMessage:
    history = await _history(db, course.id, user_id, session)
    if not history:
        raise LookupError("session not found")
    mode, setup = history[0].mode, history[0].meta["setup"]
    _add(db, course.id, user_id, session, mode, "user", text)
    if mode == "feynman":
        msg = await _feynman_turn(db, course, user_id, session, setup, history, text)
    else:
        msg = await _oral_turn(db, course, user_id, session, setup, history, text)
    await db.commit()
    return msg


async def _feynman_turn(db, course, user_id, session, setup, history, text) -> TutorMessage:
    explanation = " ".join([m.content for m in history if m.role == "user"] + [text])
    points = setup["points"]
    convo = "\n".join(f"{m.role}: {m.content}" for m in history[-8:]) + f"\nuser: {text}"
    result = await llm.structured(
        "In Feynman mode you play a confused but curious fellow student. The student explains a topic to you. "
        "Ask exactly one honest follow-up question about the most important point that is still missing, unclear "
        "or wrong. Do not explain anything yourself and do not reveal any solution. Casual, short, in English.",
        f"TOPIC: {setup['topic']}\nKEY POINTS (index: text):\n"
        + "\n".join(f"{i}: {p}" for i, p in enumerate(points))
        + f"\n\nSLIDE:\n{setup['slide_text']}\n\nCONVERSATION:\n{convo}",
        FeynmanTurn,
        effort="low",
    )
    if result is not None:
        covered = sorted({i for i in result.covered_points if 0 <= i < len(points)})
        reply_text, misconceptions = result.reply, result.misconceptions
    else:
        tokens = set(tokenize(explanation))
        topic_words = set(tokenize(setup["topic"]))
        covered = [i for i, p in enumerate(points) if point_covered(p, tokens, topic_words)]
        missing = [p for i, p in enumerate(points) if i not in covered]
        misconceptions = []
        if not missing:
            reply_text = "Ahh, now I get it! You explained all the important points. Thanks! 🙌"
        else:
            concept = missing[0].split(":")[0].split("–")[0].strip()
            reply_text = f'Okay, I half understood that. But what about "{concept}"? How does that fit in?'
    progress = round(len(covered) / len(points), 2) if points else 0.0
    return _add(
        db,
        course.id,
        user_id,
        session,
        "feynman",
        "assistant",
        reply_text,
        meta={"covered": covered, "progress": progress, "misconceptions": misconceptions},
    )


async def _oral_turn(db, course, user_id, session, setup, history, text) -> TutorMessage:
    answered = sum(1 for m in history if m.role == "user")  # answers before this one
    if answered >= len(setup["questions"]):
        return _add(
            db,
            course.id,
            user_id,
            session,
            "oral",
            "assistant",
            "The exam is already over.",
            meta={"finished": True},
        )
    question = setup["questions"][answered]
    expected = setup["expected"][answered] if answered < len(setup["expected"]) else setup["slide_text"]
    has_next = answered + 1 < len(setup["questions"])
    result = await llm.structured(
        "You are the examiner in an oral exam in the lecturer's style. Grade the last answer fairly based on the "
        "lecture content, give short feedback and then ask the next question (or none if the exam is over). "
        "In English, polite and formal.",
        f"TOPIC: {setup['topic']}\nQUESTION: {question}\nEXPECTED (lecture): {expected}\nANSWER: {text}\n"
        f"NEXT PLANNED QUESTION: {setup['questions'][answered + 1] if has_next else '(none – the exam ends)'}",
        OralGrade,
        effort="low",
    )
    if result is not None:
        score, feedback = result.score, result.feedback
        next_question = result.next_question if has_next else ""
    else:
        grade = lexical_grade(expected, text)
        score = grade["score"]
        feedback = "Good, that hits the core." if grade["correct"] else "I am still missing central points."
        next_question = setup["questions"][answered + 1] if has_next else ""
    content = f"{feedback} {next_question}".strip() if next_question else f"{feedback} That brings us to the end."
    return _add(
        db,
        course.id,
        user_id,
        session,
        "oral",
        "assistant",
        content,
        meta={"score": round(min(1.0, max(0.0, score)), 2), "question": answered + 1, "finished": not has_next},
    )


async def summary(db: AsyncSession, course: Course, user_id: int, session: str) -> dict:
    history = await _history(db, course.id, user_id, session)
    if not history:
        raise LookupError("session not found")
    mode, setup = history[0].mode, history[0].meta["setup"]
    assistant = [m for m in history[1:] if m.role == "assistant"]
    if mode == "feynman":
        covered = set(assistant[-1].meta.get("covered", [])) if assistant else set()
        gaps = [p for i, p in enumerate(setup["points"]) if i not in covered]
        misconceptions = [x for m in assistant for x in m.meta.get("misconceptions", [])]
        return {
            "mode": mode,
            "topic": setup["topic"],
            "progress": round(len(covered) / len(setup["points"]), 2) if setup["points"] else 0.0,
            "explained": [p for i, p in enumerate(setup["points"]) if i in covered],
            "gaps": gaps,
            "misconceptions": misconceptions,
            "sources": history[0].sources,
        }
    scores = [m.meta["score"] for m in assistant if "score" in m.meta]  # graded answers only
    avg = sum(scores) / len(scores) if scores else 0.0
    grade = next(g for limit, g in GRADE_SCALE if avg >= limit)
    return {
        "mode": mode,
        "topic": setup["topic"],
        "questions": len(scores),
        "scores": scores,
        "average": round(avg, 2),
        "grade_estimate": grade,
        "sources": history[0].sources,
    }
