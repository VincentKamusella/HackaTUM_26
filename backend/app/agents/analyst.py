"""Analysing agent: finds out what a student does not know yet and keeps track of it.

- `observe_question` runs after every tutor turn and records a gap or misconception on the topic.
- `focus` is the student's personal overview: open problems ranked by severity and exam relevance,
  each with concrete next steps.
- `overview` is the anonymous aggregate for the teaching staff (counts per topic, no identities).

Exam readiness and diagnosis of exam answers live in `app.agents.exam`.
"""

import asyncio
import logging
import re
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import harness
from app.agents.harness import AgentSpec, Guardrail, GuardrailResult, RunContext
from app.agents.tools import GET_MY_PROBLEMS, GET_STUDENT_EVIDENCE, SEARCH_LECTURE
from app.models import Course, StudentProblem, User
from app.services import llm

log = logging.getLogger(__name__)

MAX_EVIDENCE = 8
CONFUSION = re.compile(
    r"\b(why|how|difference|differ|vs\.?|versus|confus\w*|don'?t (get|understand)|do not (get|understand)|"
    r"not sure|stuck|lost|mean|wrong|unclear|when do i)\b",
    re.I,
)
MISCONCEPTION = re.compile(r"\b(i thought|isn'?t it|always|never|so .* is|therefore|doesn'?t that mean)\b", re.I)


class Observation(BaseModel):
    is_problem: bool = Field(description="True if the question reveals a knowledge gap or misconception")
    kind: str = Field(description="gap (something is missing) or misconception (something is believed wrongly)")
    description: str = Field(
        description="One sentence on what exactly the student does not understand yet. No names, no greeting."
    )


SYSTEM = (
    "You are the analysing agent of a learning platform. From a student's question to the course tutor you "
    "infer what the student does not understand yet about the lecture topic. Be specific and factual, describe "
    "the gap in terms of the lecture (e.g. 'does not see why Θ(n·W) is only pseudo-polynomial'). Mere curiosity "
    "without a gap is not a problem. Never include names or personal data. Answer in English."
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
        Guardrail("no_personal_data", "Problem descriptions never contain names.", _no_personal_data),
        Guardrail("valid_kind", "Problems are classified as gap or misconception.", _valid_kind),
    ],
    max_steps=2,
    effort="low",
)


def offline_observation(question: str, known: bool) -> Observation:
    """Heuristic: confusion words or asking again about the same topic indicate a real problem."""
    kind = "misconception" if MISCONCEPTION.search(question) else "gap"
    is_problem = bool(CONFUSION.search(question)) or known
    return Observation(is_problem=is_problem, kind=kind, description=f'Asked: "{question.strip()[:160]}"')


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
) -> StudentProblem:
    """Create or update the student's problem on a topic; more evidence raises the severity."""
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
            severity=min(1.0, 0.4 + weight),
            refs=refs[:2],
            first_seen=now,
            last_seen=now,
        )
        db.add(problem)
    else:
        problem.evidence = [*problem.evidence, item][-MAX_EVIDENCE:]
        problem.severity = round(min(1.0, problem.severity + weight), 2)
        problem.status = "open"
        problem.last_seen = now
        if description and not description.startswith("Asked:"):
            problem.description = description  # a precise diagnosis replaces the raw question
        problem.refs = problem.refs or refs[:2]
    return problem


async def observe_question(
    db: AsyncSession, course: Course, user_id: int, question: str, topic: str, refs: list[dict]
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
        prompt=f"LECTURE TOPIC: {topic}\nSTUDENT QUESTION: {question}\n"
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


def observe_in_background(course_id: int, user_id: int, question: str, topic: str, refs: list[dict]) -> None:
    """With Claude the observation costs a model call: run it after the answer was sent."""

    async def job() -> None:
        from app.database.connection import SessionLocal

        async with SessionLocal() as db:
            course = await db.get(Course, course_id)
            try:
                await observe_question(db, course, user_id, question, topic, refs)
            except Exception:  # never let analytics break anything
                log.exception("analyst observation failed")

    asyncio.get_running_loop().create_task(job())


async def observe(db: AsyncSession, course: Course, user_id: int, question: str, topic: str, refs: list[dict]) -> None:
    if llm.enabled():
        observe_in_background(course.id, user_id, question, topic, refs)
    else:
        await observe_question(db, course, user_id, question, topic, refs)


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
