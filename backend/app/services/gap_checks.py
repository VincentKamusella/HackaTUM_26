"""Delia's check questions: a suspected gap is tested before it is filed.

After a tutor answer the analysing agent looks for evidence in the student's own words (map_notes.detect):
stated confusion, a wrong claim, a contradiction, or the same point again after an explanation. A plain
question is curiosity and never triggers anything.

A suspicion
- is stored as a private *candidate* (StudentProblem status "candidate"): it counts nowhere, not in the
  student's focus, on the map or in the staff overview;
- gets one targeted check question in Delia's speech bubble (the map node's own check question, or one the
  analysis wrote for exactly this root cause). The student answers in the normal chat;
- is confirmed by a second signal: a wrong answer to the check, the same suspicion again within EXPIRY_DAYS,
  or a wrong exam answer on the topic (analyst.record turns the candidate into an open problem). Only then is
  the gap filed on the knowledge map and counted as an open problem;
- is dropped when the student answers the check correctly, and expires after EXPIRY_DAYS without a second signal.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import analyst
from app.models import ConceptNode, Course, StudentProblem, TutorMessage
from app.services import llm, map_notes
from app.services.exercise_service import lexical_grade

EXPIRY_DAYS = 14
MIN_TURNS_BETWEEN_CHECKS = 3  # Delia asks at most one check question per few answers in a chat
PUBLIC = ("status", "question", "title", "verdict", "topic")  # what the client may see of a check


class CheckGrade(BaseModel):
    is_answer: bool = Field(description="False if the message is a new question or another topic, not an answer")
    verdict: Literal["correct", "partly", "wrong"]
    feedback: str = Field(description="Delia's reply to the student, in the student's language")


GRADE_SYSTEM = (
    "You are Delia, the course chatbot. You asked the student one short check question about a point they seemed "
    "unsure about. Read their reply.\n"
    "- is_answer: false if the reply is not an attempt to answer (a new question, another topic, 'skip'). "
    "Then the rest does not matter.\n"
    "- Judge whether the reply shows that the SUSPECTED PROBLEM is resolved; the model answer is a guide, not "
    "the only acceptable wording. A reply that correctly corrects what the student said before is at least "
    "partly right, even if it does not follow the model answer.\n"
    "- verdict: correct if the reply gets the key idea of the model answer (equivalent wording and notation "
    "count, small slips do not matter); partly if what the student says is right but incomplete (e.g. says what "
    "happens but not why) or on the right track; wrong ONLY if the reply states something false, repeats the "
    "misconception, or shows no understanding of the point. When in doubt between partly and wrong, choose "
    "partly: a wrong verdict files a knowledge gap.\n"
    "- feedback is spoken by you, Delia, directly to the student (say 'you', never 'the student'), in the "
    "language of the reply, short and friendly, no generic praise: correct -> one sentence "
    "naming what they got right; partly -> one nudge towards the missing point, without giving it away; wrong -> "
    "explain the right idea in two or three sentences in the course's notation."
)


def public(check: dict | None) -> dict | None:
    return {k: check[k] for k in PUBLIC if k in check} if check else None


async def _candidate(
    db: AsyncSession, user_id: int, course_id: int, topic: str, title: str = ""
) -> StudentProblem | None:
    """A recent private suspicion on the same lecture topic or the same map skill (its description starts with
    the skill's title): the same root cause can come up under another slide."""
    since = datetime.now(UTC) - timedelta(days=EXPIRY_DAYS)
    same = StudentProblem.topic == topic
    if title:
        same = or_(same, StudentProblem.description.startswith(f"{title}:"))
    return await db.scalar(
        select(StudentProblem)
        .where(
            StudentProblem.user_id == user_id,
            StudentProblem.course_id == course_id,
            same,
            StudentProblem.status == "candidate",
            StudentProblem.last_seen >= since,
        )
        .order_by(StudentProblem.last_seen.desc())
        .limit(1)
    )


async def _recent_check(db: AsyncSession, message: TutorMessage) -> bool:
    """Was a check asked in this chat within the last few answers (or is one still open)?"""
    rows = (
        await db.scalars(
            select(TutorMessage)
            .where(
                TutorMessage.course_id == message.course_id,
                TutorMessage.user_id == message.user_id,
                TutorMessage.session == message.session,
                TutorMessage.role == "assistant",
                TutorMessage.id < message.id,
            )
            .order_by(TutorMessage.id.desc())
            .limit(MIN_TURNS_BETWEEN_CHECKS)
        )
    ).all()
    return any((m.meta or {}).get("gap_check") for m in rows)


def _refs(message: TutorMessage) -> list[dict]:
    return [{"document_id": s["document_id"], "page": s["page"]} for s in (message.sources or [])[:2] if "page" in s]


async def confirm(
    db: AsyncSession, course: Course, user_id: int, note: dict, *, topic: str, kind: str, evidence: str, refs: list
) -> dict:
    """The second signal arrived: file the gap on the map and count it as an open problem."""
    filed = await map_notes.file_gap(db, course, user_id, note)
    await analyst.record(
        db,
        user_id=user_id,
        course_id=course.id,
        topic=topic,
        kind=kind,
        description=f"{filed['title']}: {note.get('statement', '')}"[:300],
        source="tutor chat",
        evidence=evidence,
        refs=refs,
        status="open",
    )
    return filed


async def triage(
    db: AsyncSession, course: Course, user_id: int, message: TutorMessage, question: str, history: list
) -> dict:
    """After a tutor answer (background): suspicion -> candidate + check question, or confirmation."""
    meta = dict(message.meta or {})
    meta.pop("map_note_pending", None)
    placement = await map_notes.detect(db, course, question, message.content, history)
    note = await map_notes.place(db, course, user_id, message, placement, question) if placement else None
    meta.pop("map_note", None)  # place() attaches a pending note; here it is a hypothesis, not shown as such
    if note is None:
        message.meta = meta
        return {}
    topic = meta.get("topic") or note["title"]
    kind = placement.kind if placement.kind in ("gap", "misconception") else "gap"
    if await _candidate(db, user_id, course.id, topic, note["title"]):  # the same suspicion again: second signal
        meta["map_note"] = await confirm(
            db, course, user_id, note, topic=topic, kind=kind, evidence=question, refs=_refs(message)
        )
        message.meta = meta
        return {"note": meta["map_note"]}
    await analyst.record(
        db,
        user_id=user_id,
        course_id=course.id,
        topic=topic,
        kind=kind,
        description=f"{note['title']}: {note.get('statement', '')}"[:300],
        source="tutor chat",
        evidence=question,
        refs=_refs(message),
        status="candidate",
    )
    check = None
    if not await _recent_check(db, message):
        question_text, answer, accept = "", "", []
        node = await db.get(ConceptNode, note["node_id"]) if note.get("node_id") else None
        written = placement.check_question.strip() and placement.check_answer.strip()
        stored = node is not None and (node.check or {}).get("question")
        # A wrong claim is tested on exactly that belief (the analysis wrote a contrast question for it); for
        # confusion the map's own, staff-reviewed check question comes first.
        if written and (placement.signal in ("wrong_claim", "contradiction") or not stored):
            question_text, answer = placement.check_question.strip(), placement.check_answer.strip()
        elif stored:
            question_text, answer = node.check["question"], node.check.get("answer", "")
            accept = node.check.get("accept", [])
        if question_text:
            check = {
                "status": "asked",
                "question": question_text[:400],
                "answer": answer[:600],
                "accept": accept,
                "title": note["title"],
                "topic": topic,
                "kind": kind,
                "signal": placement.signal,
                "note": note,
                "evidence": question[:300],
                "asked_at": datetime.now(UTC).isoformat(),
            }
            meta["gap_check"] = check
    message.meta = meta
    return {"check": public(check)}


async def pending(db: AsyncSession, course_id: int, user_id: int, session: str) -> TutorMessage | None:
    """The chat's open check question: the latest answer of the chat carries it and it is not answered yet."""
    last = await db.scalar(
        select(TutorMessage)
        .where(
            TutorMessage.course_id == course_id,
            TutorMessage.user_id == user_id,
            TutorMessage.session == session,
            TutorMessage.role == "assistant",
        )
        .order_by(TutorMessage.id.desc())
        .limit(1)
    )
    check = (last.meta or {}).get("gap_check") if last else None
    return last if check and check.get("status") == "asked" else None


def _offline_grade(check: dict, text: str) -> CheckGrade:
    words = text.split()
    if text.rstrip().endswith("?") and len(words) > 6:  # a new question rather than an answer
        return CheckGrade(is_answer=False, verdict="wrong", feedback="")
    if any(re.search(p, text, re.I) for p in check.get("accept") or []):
        verdict = "correct"
    else:
        grade = lexical_grade(check.get("answer", ""), text)
        verdict = "correct" if grade["correct"] else "partly" if grade["score"] >= 0.3 else "wrong"
    feedback = {
        "correct": "That holds. ✓",
        "partly": "Partly. Look again at what the question asks for exactly.",
        "wrong": f"Not quite. {check.get('answer', '')}".strip(),
    }[verdict]
    return CheckGrade(is_answer=True, verdict=verdict, feedback=feedback)


async def grade_reply(check: dict, text: str) -> CheckGrade:
    """Grade a reply to a check question: by the model with the context of why Delia asked, else lexically."""
    result = None
    if llm.enabled():
        result = await llm.structured(
            GRADE_SYSTEM,
            f"WHAT THE STUDENT SAID BEFORE (why you asked): {check.get('evidence', '')}\n"
            f"SUSPECTED PROBLEM: {(check.get('note') or {}).get('statement', '') or check['title']}\n"
            f"CHECK QUESTION: {check['question']}\nMODEL ANSWER: {check.get('answer', '')}\nSTUDENT REPLY: {text}",
            CheckGrade,
            effort="low",
            max_tokens=1500,
        )
    return result or _offline_grade(check, text)


async def answer(
    db: AsyncSession, course: Course, user_id: int, session: str, asked: TutorMessage, text: str
) -> TutorMessage | None:
    """The student's next message while a check is open. Returns Delia's reply, or None if it was not an answer
    (then the check is dropped and the message goes to the tutor as usual)."""
    check = dict(asked.meta["gap_check"])
    grade = await grade_reply(check, text)
    if not grade.is_answer:
        asked.meta = {**asked.meta, "gap_check": {**check, "status": "skipped"}}
        return None
    status = {"correct": "passed", "partly": "partial", "wrong": "failed"}[grade.verdict]
    asked.meta = {**asked.meta, "gap_check": {**check, "status": status, "verdict": grade.verdict}}
    meta: dict = {
        "check_feedback": {"verdict": grade.verdict, "title": check["title"], "question": check["question"]},
        "engine": "llm" if llm.enabled() else "offline",
        "topic": check["topic"],
    }
    candidate = await _candidate(db, user_id, course.id, check["topic"], check["title"])
    if grade.verdict == "wrong":  # the second signal: file it
        meta["map_note"] = await confirm(
            db,
            course,
            user_id,
            check["note"],
            topic=check["topic"],
            kind=check.get("kind", "gap"),
            evidence=f"{check.get('evidence', '')} | check: {text}"[:300],
            refs=_refs(asked),
        )
    elif grade.verdict == "correct" and candidate is not None:
        candidate.status = "resolved"  # the suspicion did not hold
    elif candidate is not None:
        candidate.last_seen = datetime.now(UTC)  # still private, still open for a second signal
    reply = TutorMessage(
        course_id=course.id,
        user_id=user_id,
        session=session,
        mode="tutor",
        role="assistant",
        content=grade.feedback.strip() or "Thanks!",
        sources=[],
        meta=meta,
    )
    db.add(reply)
    await db.flush()
    return reply


async def skip(asked: TutorMessage) -> dict:
    check = (asked.meta or {}).get("gap_check")
    if not check:
        raise LookupError("this answer has no check question")
    if check.get("status") == "asked":
        asked.meta = {**asked.meta, "gap_check": {**check, "status": "skipped"}}
    return public(asked.meta["gap_check"])
