"""Delia's check questions: a suspected gap is tested before it is filed.

After a tutor answer the analysing agent looks for evidence in the student's own words (map_notes.detect):
stated confusion, a wrong claim, a contradiction, or the same point again after an explanation. A plain
question is curiosity and never triggers anything.

A suspicion
- is stored as a private *candidate* (StudentProblem status "candidate"): it counts nowhere, not in the
  student's focus, on the map or in the staff overview;
- gets one targeted check question (the map node's own check question, or one the analysis wrote for exactly
  this root cause), but only when the analysis is sure enough (CHECK_MIN_CONFIDENCE). Delia first *offers* it in
  her speech bubble (status "offered": "want to test this quickly?"). Yes turns it into "asked" and the student
  answers in the normal chat; No skips it and the chat goes on;
- is filed at once, without a test, when the student says outright that they cannot do it ("I can't multiply
  fractions": placement.inability, STATED_MIN_CONFIDENCE) or is completely lost ("I don't understand this step"
  still gets a check first), or makes the same mistake in several of their own calculations (signal wrong_work,
  placement.repeated; the analysis sees attached photos and PDFs too): Delia says what she updated on the
  knowledge map, and the student can still change it there. A skill the map does not have becomes a new
  proposed node, hidden from the other students until they run into it too (concept_growth);
- is filed at once on a second hint in the same chat (`_chat_hints`): every hint from SUSPICION_MIN on is
  remembered on the answer, and a student who stays stuck over several turns ("where was my mistake?", "so T
  and T_mix are the same?") has shown the gap twice, even when each turn alone is weak or names another node;
- is confirmed by a second signal: a wrong answer to the check, the same suspicion again within EXPIRY_DAYS
  (the same root cause, also when the analysis names it a little differently: `similar_candidate`),
  or a wrong exam answer on the topic (analyst.record turns the candidate into an open problem). Only then is
  the gap filed on the knowledge map and counted as an open problem;
- is dropped when the student answers the check correctly, and expires after EXPIRY_DAYS without a second signal.
"""

import asyncio
import logging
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
MIN_TURNS_BETWEEN_CHECKS = 4  # Delia offers at most one check question per few answers in a chat
CHECK_MIN_CONFIDENCE = 0.7  # below this the suspicion stays a silent candidate: no check is offered
LOST_MIN_CONFIDENCE = 0.5  # "I understand nothing" (placement.lost, a strict flag already) files the gap at once
SUSPICION_MIN = 0.4  # a hint this sure is remembered on the answer (meta.suspicion), even when it files nothing
CHAT_WINDOW = 6  # a second hint within this many answers of the same chat files the gap
STATED_MIN_CONFIDENCE = 0.7  # "I can't do X" in the student's own words is filed at once from this confidence
SAME_ROOT = 0.75  # word overlap of two suspicion titles (word forms count) that means the same root cause
SAME_ROOT_COSINE = 0.8
PUBLIC = ("status", "question", "title", "verdict", "topic")  # what the client may see of a check
PAL_SOURCE = "study pal"  # evidence a Study Pal turn put on the map (the tutor chat's is "tutor chat")

log = logging.getLogger(__name__)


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


def same_root(a: str, b: str) -> bool:
    """Two names for a root cause mean the same skill ("Multiplying fractions" / "Fraction multiplication")."""
    from app.services.concept_growth import _title_sim
    from app.services.embedding_service import cosine, embed

    if not a.strip() or not b.strip():
        return False
    return _title_sim(a, b) >= SAME_ROOT or cosine(embed(a), embed(b)) >= SAME_ROOT_COSINE


async def similar_candidate(db: AsyncSession, user_id: int, course_id: int, title: str) -> StudentProblem | None:
    """A recent private suspicion whose skill (topic, or the title before ':' in its description) is the same
    root cause as `title`, however the analysis phrased it this time."""
    since = datetime.now(UTC) - timedelta(days=EXPIRY_DAYS)
    rows = (
        await db.scalars(
            select(StudentProblem)
            .where(
                StudentProblem.user_id == user_id,
                StudentProblem.course_id == course_id,
                StudentProblem.status == "candidate",
                StudentProblem.last_seen >= since,
            )
            .order_by(StudentProblem.last_seen.desc())
            .limit(20)
        )
    ).all()
    for row in rows:
        names = {row.topic, (row.description or "").split(":", 1)[0]}
        if any(same_root(title, n) for n in names):
            return row
    return None


async def _candidate(
    db: AsyncSession, user_id: int, course_id: int, topic: str, title: str = ""
) -> StudentProblem | None:
    """A recent private suspicion on the same lecture topic or the same map skill (its description starts with
    the skill's title): the same root cause can come up under another slide or under another name."""
    since = datetime.now(UTC) - timedelta(days=EXPIRY_DAYS)
    same = StudentProblem.topic == topic
    if title:
        same = or_(same, StudentProblem.description.startswith(f"{title}:"))
    exact = await db.scalar(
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
    return exact or (await similar_candidate(db, user_id, course_id, title) if title else None)


async def _chat_hints(db: AsyncSession, message: TutorMessage) -> list[dict]:
    """Earlier answers of this chat (last CHAT_WINDOW) with a remembered hint or a filed note."""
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
            .limit(CHAT_WINDOW)
        )
    ).all()
    out = []
    for m in rows:
        meta = m.meta or {}
        note = meta.get("map_note") or {}
        if meta.get("suspicion") or note.get("status") == "confirmed":
            filed = note if note.get("status") == "confirmed" else None
            out.append({"suspicion": meta.get("suspicion"), "filed": filed})
    return out


async def _question_files(db: AsyncSession, message: TutorMessage) -> list[dict]:
    """The files attached to the question this tutor answer replies to."""
    from app.api.routes.tutor import load_attachments

    qid = (message.meta or {}).get("question_id")
    question = await db.get(TutorMessage, qid) if qid else None
    stored = (question.meta or {}).get("attachments") if question else None
    return load_attachments(message.user_id, stored) if stored else []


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
    db: AsyncSession,
    course: Course,
    user_id: int,
    note: dict,
    *,
    topic: str,
    kind: str,
    evidence: str,
    refs: list,
    source: str = "tutor chat",
) -> dict:
    """The second signal arrived: file the gap on the map and count it as an open problem."""
    filed = await map_notes.file_gap(db, course, user_id, note, source=source)
    await analyst.record(
        db,
        user_id=user_id,
        course_id=course.id,
        topic=topic,
        kind=kind,
        description=f"{filed['title']}: {note.get('statement', '')}"[:300],
        source=source.replace(" ", "_") if source == PAL_SOURCE else source,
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
    files = await _question_files(db, message)  # the student's attached work (photos, PDFs) is evidence too
    extra = {"files": files} if files else {}
    placement = await map_notes.detect(db, course, question, message.content, history, **extra)
    hinted = bool(placement and placement.is_gap and placement.signal != "none")
    chat_repeat, hints = False, []
    if hinted and placement.confidence >= SUSPICION_MIN:
        title = placement.new_node.title if placement.new_node else placement.node_key
        meta["suspicion"] = {"title": title, "signal": placement.signal, "confidence": placement.confidence}
        hints = await _chat_hints(db, message)
        if hints:  # stuck again in the same chat: the second hint, however weak each one is alone
            chat_repeat = True
            placement = placement.model_copy(update={"confidence": max(placement.confidence, CHECK_MIN_CONFIDENCE)})
    note = await map_notes.place(db, course, user_id, message, placement, question) if placement else None
    meta.pop("map_note", None)  # place() attaches a pending note; here it is a hypothesis, not shown as such
    if note is None:
        message.meta = meta
        return {}
    topic = meta.get("topic") or note["title"]
    kind = placement.kind if placement.kind in ("gap", "misconception") else "gap"
    lost = placement.lost and placement.confidence >= LOST_MIN_CONFIDENCE
    # "I can't do X" in the student's own words is evidence enough: no test needed before it is on the map
    sure = placement.confidence >= STATED_MIN_CONFIDENCE
    # the same holds for "I don't get X" about one specific thing (placement.explicit): the student said it
    stated = (placement.inability or placement.explicit) and placement.signal == "stated_confusion" and sure
    # A mistake in the student's own work is evidence, not a suspicion: a wrong rule is filed at once and Delia
    # shows the line. A one-off slip (wrong digit, right method) is only filed when it shows several times.
    # an attached file is the student's own work: a wrong statement in it counts like a wrong calculation
    in_work = placement.signal == "wrong_work" or (bool(files) and placement.signal == "wrong_claim")
    worked = in_work and sure and (placement.repeated or not placement.slip)
    slip = placement.signal == "wrong_work" and placement.slip and not placement.repeated
    direct = lost or stated or worked or chat_repeat
    # filed earlier in this chat already: it stays on the map, and Delia does not announce it again every turn
    def same_note(filed: dict) -> bool:
        return filed.get("node_id") == note.get("node_id") or same_root(filed["title"], note["title"])

    if direct and any(h["filed"] and same_note(h["filed"]) for h in hints):
        message.meta = meta
        return {}
    # the same suspicion again is the second signal; a student who says it outright needs no test either
    if direct or await _candidate(db, user_id, course.id, topic, note["title"]):
        meta["map_note"] = await confirm(
            db, course, user_id, note, topic=topic, kind=kind, evidence=question, refs=_refs(message)
        )
        if direct:
            meta["map_note"] = {**meta["map_note"], "direct": True}  # Delia tells the student what she updated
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
    # a slip stays a silent candidate (the same slip again files it): a test on a typo would only annoy
    if not slip and placement.confidence >= CHECK_MIN_CONFIDENCE and not await _recent_check(db, message):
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
                "status": "offered",  # Delia asks first whether the student wants the test (accept())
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


async def pal_triage(
    db: AsyncSession,
    course: Course,
    user_id: int,
    message: TutorMessage,
    student_text: str,
    started,
    *,
    asked: str,
    stuck: bool,
) -> dict | None:
    """A Study Pal turn (typed or spoken) feeds the knowledge map. `started` comes from map_notes.detect_pal_start.

    - The student says outright that they do not know or cannot explain the point ("I have no idea how this
      works"): the gap is filed at once, like "I can't do X" in the tutor chat. The reply carries the note
      (`direct`), the chat shows it and the voice says it.
    - Only a suspicion (a wrong claim, a shaky answer): nothing is filed. The reply carries a pending note ("you
      may not be so sure about … yet") and the student decides with Yes / No (map_notes.decide). It is remembered
      as a candidate: the same hint again in this chat, or within EXPIRY_DAYS, files it.
    Returns the note stored in the reply's meta, or None. Never raises: this must not break the round.
    """
    try:
        placement = await started if asyncio.isfuture(started) else started
        if placement is None or not placement.is_gap or placement.signal == "none":
            return None
        # "I don't get X" about one specific thing (explicit) is the student's own statement too
        said = stuck or placement.lost or placement.inability or placement.explicit
        if said:  # their own words: no test needed
            placement = placement.model_copy(update={"confidence": max(placement.confidence, STATED_MIN_CONFIDENCE)})
        if placement.confidence < SUSPICION_MIN:
            return None
        meta = dict(message.meta or {})
        title = placement.new_node.title if placement.new_node else placement.node_key
        meta["suspicion"] = {"title": title, "signal": placement.signal, "confidence": placement.confidence}
        hints = await _chat_hints(db, message)
        message.meta = meta
        evidence = " ".join(student_text.split())
        if asked.strip():
            evidence = f"{evidence} (Study Pal asked: {' '.join(asked.split())})"
        # A pending note files nothing, so a weaker hint may be shown as well: the student decides.
        shown = placement.model_copy(update={"confidence": max(placement.confidence, map_notes.cm.MIN_CONFIDENCE)})
        note = await map_notes.place(db, course, user_id, message, shown, evidence)
        meta = dict(message.meta or {})
        meta.pop("map_note", None)
        meta.pop("map_note_pending", None)
        message.meta = meta
        if note is None:
            return None

        def same_note(filed: dict) -> bool:
            return filed.get("node_id") == note.get("node_id") or same_root(filed["title"], note["title"])

        if any(h["filed"] and same_note(h["filed"]) for h in hints):
            return None  # on the map from this chat already: Study Pal does not announce it again every turn
        note = {**note, "source": PAL_SOURCE}
        kind = placement.kind if placement.kind in ("gap", "misconception") else "gap"
        repeat = bool(hints)  # the second hint in this round
        if said or repeat or await _candidate(db, user_id, course.id, note["title"], note["title"]):
            filed = await confirm(
                db, course, user_id, note, topic=note["title"], kind=kind, evidence=evidence, refs=[], source=PAL_SOURCE
            )
            result = {**filed, "direct": True}
        else:
            await analyst.record(
                db,
                user_id=user_id,
                course_id=course.id,
                topic=note["title"],
                kind=kind,
                description=f"{note['title']}: {note.get('statement', '')}"[:300],
                source=PAL_SOURCE.replace(" ", "_"),
                evidence=evidence,
                refs=[],
                status="candidate",
            )
            result = note
        message.meta = {**meta, "map_note": result}
        return result
    except Exception:
        log.exception("Study Pal map triage failed")
        return None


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


async def accept(offered: TutorMessage) -> dict:
    """The student said yes to Delia's offer: now the check question is open and the next message answers it."""
    check = (offered.meta or {}).get("gap_check")
    if not check:
        raise LookupError("this answer has no check question")
    if check.get("status") == "offered":
        check = {**check, "status": "asked", "asked_at": datetime.now(UTC).isoformat()}
        offered.meta = {**offered.meta, "gap_check": check}
    return public(check)


async def skip(asked: TutorMessage) -> dict:
    check = (asked.meta or {}).get("gap_check")
    if not check:
        raise LookupError("this answer has no check question")
    if check.get("status") in ("offered", "asked"):
        asked.meta = {**asked.meta, "gap_check": {**check, "status": "skipped"}}
    return public(asked.meta["gap_check"])
