"""Analysing agent: finds out what a student does not know yet and keeps track of it.

- `observe_question` runs after every tutor turn and records a gap or misconception on the topic.
- `focus` is the student's personal overview: open problems ranked by severity and exam relevance,
  each with concrete next steps.
- `overview` is the anonymous aggregate for the teaching staff (counts per topic, no identities).

- `grade_part` grades an answer to a real exam subtask against the official solution and turns a
  wrong answer into a tracked gap (a correct one resolves the gap).
- `readiness` tells a student which required topics of an exam task they have not mastered yet.
"""

import asyncio
import logging
import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import harness
from app.agents.harness import AgentSpec, Guardrail, GuardrailResult, RunContext
from app.agents.tools import GET_MY_PROBLEMS, GET_STUDENT_EVIDENCE, SEARCH_LECTURE
from app.models import Course, ExamAttempt, ExamTask, StudentProblem, TopicLevel, User
from app.services import llm
from app.services.exercise_service import lexical_grade

log = logging.getLogger(__name__)

MAX_EVIDENCE = 8
# Offline only an explicit statement of not understanding counts. A plain "why/how does X work?" is curiosity:
# asking is what the tutor is for, and treating it as a gap would flood the student's focus and the staff overview.
CONFUSION = re.compile(
    r"\b(confus\w*|don'?t (get|understand)|do not (get|understand)|not sure (how|why|what)|stuck|lost|"
    r"unclear|makes no sense|still (don'?t|wrong)|keep getting|verstehe .* nicht)\b",
    re.I,
)
MISCONCEPTION = re.compile(r"\b(i thought|isn'?t it|doesn'?t that mean)\b", re.I)
SIGNALS = ("none", "stated_confusion", "wrong_claim", "contradiction", "asked_again_after_explanation")


class Observation(BaseModel):
    signal: Literal["none", "stated_confusion", "wrong_claim", "contradiction", "asked_again_after_explanation"] = (
        Field(default="none", description="Which kind of evidence the student's own words give")
    )
    is_problem: bool = Field(description="True only if `signal` is not none and shows a real gap or misconception")
    kind: str = Field(description="gap (something is missing) or misconception (something is believed wrongly)")
    description: str = Field(
        description="One sentence on what exactly the student does not understand yet. No names, no greeting."
    )


SYSTEM = (
    "You are the analysing agent of a learning platform. You read a student's message to the course tutor (with "
    "the recent conversation) and decide whether it shows that the student does not understand something about "
    "the lecture topic. Be conservative: a false 'you don't understand this' costs more than a missed one.\n"
    "- Asking is not a gap. A question about how, why or when something works, or a request for an example or "
    "a simpler explanation, is curiosity or normal learning: signal none, is_problem false.\n"
    "- Harmless imprecise wording that does not change the meaning is not a gap.\n"
    "- Only these count as evidence (signal): stated_confusion (the student says they do not understand, are "
    "stuck or confused), wrong_claim (the student states something that is wrong for this course), "
    "contradiction (the student contradicts what they or the lecture said), asked_again_after_explanation (the "
    "same point comes up again after the tutor already explained it in this conversation).\n"
    "- If there is evidence, describe the gap specifically in terms of the lecture (e.g. 'does not see why "
    "Θ(n·W) is only pseudo-polynomial'). Never include names or personal data. Answer in English."
)


async def _no_personal_data(ctx: RunContext, obs: Observation) -> GuardrailResult:
    """The description may not identify anyone (it is shown to staff in anonymous aggregates)."""
    user = await ctx.db.get(User, ctx.user_id) if ctx.user_id else None
    names = [n for n in ((user.display_name, user.username) if user else ()) if n and len(n) >= 3]
    cleaned = obs.description
    for name in names:
        cleaned = re.sub(re.escape(name), "the student", cleaned, flags=re.I)
    if cleaned == obs.description:
        return GuardrailResult(True, "no personal data")
    return GuardrailResult(
        False, "removed a name from the description", obs.model_copy(update={"description": cleaned})
    )


async def _needs_evidence(_: RunContext, obs: Observation) -> GuardrailResult:
    """No gap without evidence in the student's own words: a plain question never becomes a stored problem."""
    if not obs.is_problem or obs.signal in SIGNALS[1:]:
        return GuardrailResult(True, f"signal {obs.signal}")
    return GuardrailResult(
        False,
        f"is_problem without evidence (signal {obs.signal!r}): not recorded",
        obs.model_copy(update={"is_problem": False}),
    )


async def _valid_kind(_: RunContext, obs: Observation) -> GuardrailResult:
    if obs.kind in ("gap", "misconception"):
        return GuardrailResult(True, "kind is gap or misconception")
    return GuardrailResult(False, f"unknown kind {obs.kind!r}, stored as gap", obs.model_copy(update={"kind": "gap"}))


SPEC = AgentSpec(
    name="analyst",
    title="Analysing agent",
    purpose="Detects what each student does not know yet (gaps, misconceptions) and tracks it over time.",
    system=SYSTEM,
    tools=[GET_MY_PROBLEMS, GET_STUDENT_EVIDENCE, SEARCH_LECTURE],
    guardrails=[
        Guardrail(
            "needs_evidence", "A gap needs evidence in the student's words, not just a question.", _needs_evidence
        ),
        Guardrail("no_personal_data", "Problem descriptions never contain names.", _no_personal_data),
        Guardrail("valid_kind", "Problems are classified as gap or misconception.", _valid_kind),
    ],
    max_steps=2,
    effort="low",
)


def offline_observation(question: str, known: bool) -> Observation:
    """Heuristic: only an explicit statement of confusion or of a wrong belief counts (`known` alone does not)."""
    if MISCONCEPTION.search(question):
        return Observation(
            signal="wrong_claim",
            is_problem=True,
            kind="misconception",
            description=f'Asked: "{question.strip()[:160]}"',
        )
    if CONFUSION.search(question):
        return Observation(
            signal="stated_confusion", is_problem=True, kind="gap", description=f'Asked: "{question.strip()[:160]}"'
        )
    return Observation(signal="none", is_problem=False, kind="gap", description="")


async def record(
    db: AsyncSession,
    *,
    user_id: int,
    course_id: int,
    topic: str,
    kind: str,
    description: str,
    source: str,
    evidence: str,
    refs: list[dict],
    weight: float = 0.1,
    status: str = "open",
) -> StudentProblem:
    """Create or update the student's problem on a topic; more evidence raises the severity.

    status "candidate": a private, unconfirmed suspicion. It counts nowhere (every view reads "open" only) until
    a second signal confirms it; a candidate never downgrades a problem that is already open.
    """
    problem = await db.scalar(
        select(StudentProblem).where(
            StudentProblem.user_id == user_id,
            StudentProblem.course_id == course_id,
            StudentProblem.topic == topic,
            StudentProblem.kind == kind,
        )
    )
    now = datetime.now(UTC)
    item = {"source": source, "text": evidence[:240], "at": now.isoformat()}
    if problem is None:
        problem = StudentProblem(
            user_id=user_id,
            course_id=course_id,
            topic=topic,
            kind=kind,
            description=description,
            evidence=[item],
            severity=round(min(1.0, 0.4 + weight), 2),
            status=status,
            refs=refs[:2],
            first_seen=now,
            last_seen=now,
        )
        db.add(problem)
    else:
        problem.evidence = [*problem.evidence, item][-MAX_EVIDENCE:]
        problem.severity = round(min(1.0, problem.severity + weight), 2)
        if status == "open" or problem.status != "open":
            problem.status = status
        problem.last_seen = now
        if description and not description.startswith("Asked:"):
            problem.description = description  # a precise diagnosis replaces the raw question
        problem.refs = problem.refs or refs[:2]
    return problem


async def observe_question(
    db: AsyncSession,
    course: Course,
    user_id: int,
    question: str,
    topic: str,
    refs: list[dict],
    history: list[tuple[str, str]] | None = None,
) -> StudentProblem | None:
    """After a tutor turn: did the question reveal a gap? Record it on the student's topic."""
    known = bool(
        await db.scalar(
            select(func.count(StudentProblem.id)).where(
                StudentProblem.user_id == user_id,
                StudentProblem.course_id == course.id,
                StudentProblem.topic == topic,
                StudentProblem.status == "open",
            )
        )
    )
    ctx = RunContext(db=db, course=course, user_id=user_id)
    result = await harness.run(
        SPEC,
        ctx,
        task="observe_question",
        prompt=f"LECTURE TOPIC: {topic}\n"
        + (
            "RECENT CONVERSATION:\n" + "\n".join(f"{role}: {text[:500]}" for role, text in history[-4:]) + "\n"
            if history
            else ""
        )
        + f"STUDENT MESSAGE: {question}\n"
        f"The student {'already had' if known else 'has no'} open problem on this topic.",
        output=Observation,
        offline=lambda _: _offline_observation(question, known),
        summary=topic,
    )
    obs = result.output
    if not obs.is_problem:
        await db.commit()
        return None
    problem = await record(
        db,
        user_id=user_id,
        course_id=course.id,
        topic=topic,
        kind=obs.kind,
        description=obs.description,
        source="tutor chat",
        evidence=question,
        refs=refs,
    )
    await db.commit()
    return problem


async def _offline_observation(question: str, known: bool) -> Observation:
    return offline_observation(question, known)


def observe_in_background(
    course_id: int, user_id: int, question: str, topic: str, refs: list[dict], history: list | None = None
) -> None:
    """With a model the observation costs a call: run it after the answer was sent."""

    async def job() -> None:
        from app.database.connection import SessionLocal

        async with SessionLocal() as db:
            course = await db.get(Course, course_id)
            try:
                await observe_question(db, course, user_id, question, topic, refs, history)
            except Exception:  # never let analytics break anything
                log.exception("analyst observation failed")

    asyncio.get_running_loop().create_task(job())


async def observe(
    db: AsyncSession,
    course: Course,
    user_id: int,
    question: str,
    topic: str,
    refs: list[dict],
    history: list[tuple[str, str]] | None = None,
) -> None:
    if llm.enabled():
        observe_in_background(course.id, user_id, question, topic, refs, history)
    else:
        await observe_question(db, course, user_id, question, topic, refs, history)


# --- personal focus and the anonymous staff overview ---------------------------------------------------------


async def open_problems(db: AsyncSession, course_id: int, user_id: int) -> list[StudentProblem]:
    return list(
        (
            await db.scalars(
                select(StudentProblem)
                .where(
                    StudentProblem.user_id == user_id,
                    StudentProblem.course_id == course_id,
                    StudentProblem.status == "open",
                )
                .order_by(StudentProblem.severity.desc(), StudentProblem.last_seen.desc())
            )
        ).all()
    )


def problem_out(p: StudentProblem) -> dict:
    return {
        "id": p.id,
        "topic": p.topic,
        "kind": p.kind,
        "description": p.description,
        "severity": p.severity,
        "status": p.status,
        "evidence": p.evidence[-3:],
        "evidence_count": len(p.evidence),
        "refs": p.refs,
        "first_seen": p.first_seen,
        "last_seen": p.last_seen,
    }


async def overview(db: AsyncSession, course_id: int) -> list[dict]:
    """Per topic: how many students have an open problem, of which kind, and anonymised descriptions."""
    rows = (
        await db.scalars(
            select(StudentProblem).where(StudentProblem.course_id == course_id, StudentProblem.status == "open")
        )
    ).all()
    topics: dict[str, dict] = {}
    for p in rows:
        t = topics.setdefault(
            p.topic,
            {"topic": p.topic, "students": set(), "kinds": {}, "examples": [], "refs": p.refs, "last_seen": None},
        )
        t["students"].add(p.user_id)
        t["kinds"][p.kind] = t["kinds"].get(p.kind, 0) + 1
        if not p.description.startswith("Asked:") and p.description not in t["examples"]:
            t["examples"].append(p.description)
        t["last_seen"] = max(filter(None, [t["last_seen"], p.last_seen]))
    out = [
        {**t, "students": len(t["students"]), "examples": t["examples"][:4]}
        for t in sorted(topics.values(), key=lambda t: -len(t["students"]))
    ]
    return out


# --- exam answers ------------------------------------------------------------------------------------------


class PartFeedback(BaseModel):
    score: float = Field(description="0.0 to 1.0: share of the official solution's points earned")
    verdict: str = Field(description="correct, partial or wrong")
    feedback: str = Field(
        description="Feedback for the student: what is right, which step is missing or wrong – without revealing "
        "the official solution or its results"
    )
    gap: str = Field(description="What the student apparently does not know yet, in lecture terms; empty if correct")


GRADER_SYSTEM = (
    "You are the analysing agent grading a student's answer to a real old-exam subtask against the official "
    "solution, like a fair exam corrector. Award partial credit for correct steps and accept equivalent approaches. "
    "In the feedback name what is right and which step is missing or wrong, but never reveal the official solution, "
    "its numbers or its final result. Describe the underlying knowledge gap in lecture terms. Answer in English."
)


def verdict_for(score: float) -> str:
    return "correct" if score >= 0.75 else "partial" if score >= 0.4 else "wrong"


def offline_part_feedback(part: dict, answer: str) -> PartFeedback:
    """Key terms and numbers of the official solution present in the answer."""
    if not answer.strip():
        return PartFeedback(score=0.0, verdict="wrong", feedback="No answer yet.", gap="")
    graded = lexical_grade(part.get("solution", ""), answer)
    score = round(min(1.0, graded["score"] / 0.75), 2)  # 75 % of the key points count as full marks
    verdict = verdict_for(score)
    if verdict == "correct":
        text, gap = "Correct – the key steps of the official solution are there.", ""
    else:
        share = "Some key steps are there" if verdict == "partial" else "Most key steps are still missing"
        text = f"{share}. Compare your reasoning with the lecture slide on {part.get('topic') or 'this topic'}."
        gap = f"Cannot yet solve a subtask on {part.get('topic') or 'this topic'} completely."
    return PartFeedback(score=score, verdict=verdict, feedback=text, gap=gap)


async def _no_solution_leak(ctx: RunContext, fb: PartFeedback) -> GuardrailResult:
    """Feedback must not hand out results: numbers and formulas of the official solution the student did not write."""
    part, answer = ctx.data["part"], ctx.data["answer"]
    secret = set(re.findall(r"\d+|Θ\([^)]*\)", part.get("solution", ""))) - set(re.findall(r"\d+|Θ\([^)]*\)", answer))

    def pattern(item: str) -> str:
        return rf"(?<![\w.]){re.escape(item)}(?![\w])"

    leaked = [item for item in secret if re.search(pattern(item), fb.feedback)]
    if not leaked:
        return GuardrailResult(True, "feedback reveals no result of the official solution")
    text = fb.feedback
    for item in leaked:
        text = re.sub(pattern(item), "…", text)
    return GuardrailResult(
        False, f"masked {len(leaked)} result(s) from the official solution", fb.model_copy(update={"feedback": text})
    )


async def _consistent_verdict(_: RunContext, fb: PartFeedback) -> GuardrailResult:
    score = max(0.0, min(1.0, fb.score))
    verdict = verdict_for(score)
    if verdict == fb.verdict and score == fb.score:
        return GuardrailResult(True, "verdict matches the score")
    return GuardrailResult(
        False, "verdict aligned with the score", fb.model_copy(update={"score": score, "verdict": verdict})
    )


GRADER = AgentSpec(
    name="analyst",
    title=SPEC.title,
    purpose=SPEC.purpose,
    system=GRADER_SYSTEM,
    tools=[GET_STUDENT_EVIDENCE, SEARCH_LECTURE],
    guardrails=[
        Guardrail("no_solution_leak", "Feedback never reveals results of the official solution.", _no_solution_leak),
        Guardrail("consistent_verdict", "Verdict and score agree.", _consistent_verdict),
    ],
    max_steps=1,
    effort="low",
)


async def grade_part(db: AsyncSession, course: Course, user_id: int, task: ExamTask, part: dict, answer: str) -> dict:
    """Grade one subtask, record or resolve the related gap, return feedback with points."""
    ctx = RunContext(db=db, course=course, user_id=user_id)
    ctx.data.update(part=part, answer=answer)
    result = await harness.run(
        GRADER,
        ctx,
        task="grade_exam_part",
        prompt=f"EXAM TASK {task.number}: {task.title}\n{task.preamble}\nSUBTASK {part['label']}) "
        f"({part['points']} points): {part['text']}\nREQUIRED LECTURE TOPIC: {part.get('topic')}\n"
        f"OFFICIAL SOLUTION (never reveal): {part.get('solution')}\n\nSTUDENT ANSWER:\n{answer}",
        output=PartFeedback,
        offline=lambda _: _offline_feedback(part, answer),
        use_model=bool(answer.strip()),
        summary=f"Task {task.number}{part['label']}",
    )
    fb = result.output
    topic = part.get("topic") or ""
    ref = next(({"document_id": t["document_id"], "page": t["page"]} for t in task.topics if t["name"] == topic), None)
    if topic and fb.verdict != "correct" and answer.strip():
        await record(
            db,
            user_id=user_id,
            course_id=course.id,
            topic=topic,
            kind="gap",
            description=fb.gap or f"Cannot yet solve a subtask on {topic} completely.",
            source="exam practice",
            evidence=f"Task {task.number} {part['label']}): {fb.verdict}",
            refs=[ref] if ref else [],
            weight=0.2 if fb.verdict == "wrong" else 0.1,
        )
    elif topic and fb.verdict == "correct":
        for problem in await open_problems(db, course.id, user_id):
            if problem.topic == topic:
                problem.status = "resolved"
                problem.evidence = [
                    *problem.evidence,
                    {
                        "source": "exam practice",
                        "text": f"Solved task {task.number} {part['label']})",
                        "at": datetime.now(UTC).isoformat(),
                    },
                ][-MAX_EVIDENCE:]
    return {
        "label": part["label"],
        "score": fb.score,
        "points": part["points"],
        "achieved": round(part["points"] * fb.score * 2) / 2,  # half points like a real correction
        "verdict": fb.verdict,
        "feedback": fb.feedback,
        "gap": fb.gap,
        "topic": topic,
        "engine": result.engine,
    }


async def _offline_feedback(part: dict, answer: str) -> PartFeedback:
    return offline_part_feedback(part, answer)


# --- readiness and personal focus ----------------------------------------------------------------------------


async def topic_status(db: AsyncSession, course_id: int, user_id: int) -> dict[str, dict]:
    """Per topic what the student has shown so far: open problems, practice level, exam subtask results."""
    status: dict[str, dict] = {}
    for p in await open_problems(db, course_id, user_id):
        entry = status.setdefault(p.topic, {"problems": [], "level": None, "exam": []})
        entry["problems"].append(p.description)
    for topic, level in (
        await db.execute(
            select(TopicLevel.topic, TopicLevel.level).where(
                TopicLevel.user_id == user_id, TopicLevel.course_id == course_id
            )
        )
    ).all():
        status.setdefault(topic, {"problems": [], "level": None, "exam": []})["level"] = level
    attempts = await db.scalars(
        select(ExamAttempt)
        .join(ExamTask, ExamTask.id == ExamAttempt.task_id)
        .where(ExamAttempt.user_id == user_id, ExamTask.course_id == course_id)
    )
    for attempt in attempts.all():
        for fb in attempt.feedback:
            if fb.get("topic"):
                status.setdefault(fb["topic"], {"problems": [], "level": None, "exam": []})["exam"].append(fb["score"])
    return status


def classify_topic(entry: dict | None) -> str:
    """missing (open problem or failed exam subtask) | shaky | ready | unknown."""
    if not entry:
        return "unknown"
    best_exam = max(entry["exam"], default=None)
    if entry["problems"] or (best_exam is not None and best_exam < 0.4):
        return "missing"
    if (best_exam is not None and best_exam >= 0.75) or (entry["level"] or 0) >= 3.5:
        return "ready"
    if best_exam is not None or entry["level"] is not None:
        return "shaky"
    return "unknown"


async def readiness(db: AsyncSession, course_id: int, user_id: int, task: ExamTask) -> dict:
    status = await topic_status(db, course_id, user_id)
    topics = []
    for t in task.topics:
        entry = status.get(t["name"])
        topics.append({**t, "status": classify_topic(entry), "problems": (entry or {}).get("problems", [])[:2]})
    known = [t for t in topics if t["status"] != "unknown"]
    score = sum(1.0 if t["status"] == "ready" else 0.5 if t["status"] == "shaky" else 0.0 for t in known)
    return {
        "topics": topics,
        "missing": [t["name"] for t in topics if t["status"] == "missing"],
        "score": round(score / len(known), 2) if known else None,
    }


async def focus(db: AsyncSession, course: Course, user_id: int) -> dict:
    """The individual start page: what to work on next, derived from the tracked problems and exam practice."""
    from app.services.learning_service import flashcard_stats

    problems = await open_problems(db, course.id, user_id)
    tasks = (await db.scalars(select(ExamTask).where(ExamTask.course_id == course.id).order_by(ExamTask.number))).all()
    task_readiness = []
    for task in tasks:
        r = await readiness(db, course.id, user_id, task)
        task_readiness.append(
            {"task_id": task.id, "number": task.number, "title": task.title, "points": task.points, **r}
        )
    steps = []
    for p in problems[:3]:
        if p.refs:
            steps.append({"kind": "review", "topic": p.topic, **p.refs[0]})
        steps.append({"kind": "ask", "topic": p.topic})
        task = next((t for t in task_readiness if p.topic in [x["name"] for x in t["topics"]]), None)
        if task:
            steps.append({"kind": "exam", "topic": p.topic, "task_id": task["task_id"], "title": task["title"]})
    cards = await flashcard_stats(db, course.id, user_id)
    if cards["due"]:
        steps.append({"kind": "flashcards", "due": cards["due"]})
    resolved = await db.scalar(
        select(func.count(StudentProblem.id)).where(
            StudentProblem.user_id == user_id,
            StudentProblem.course_id == course.id,
            StudentProblem.status == "resolved",
        )
    )
    exam_date = course.exam_date
    return {
        "exam_date": exam_date,
        "days_left": max(0, (exam_date - datetime.now(UTC)).days) if exam_date else None,
        "problems": [problem_out(p) for p in problems[:8]],
        "resolved": resolved or 0,
        "readiness": task_readiness,
        "next_steps": steps[:8],
        "flashcards": cards,
    }
