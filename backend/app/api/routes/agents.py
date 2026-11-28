"""The agent layer: harness descriptions, run traces, research notes and tracked student problems."""

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents import analyst, research
from app.agents import assistant as assistant_agent
from app.agents import tutor as tutor_agent
from app.api.deps import DB, CurrentUser, course_access
from app.core.ratelimit import rate_limit
from app.models import AgentRun, ResearchNote, StudentProblem
from app.services import llm
from app.services.exercise_service import course_topics

router = APIRouter(tags=["agents"])

AGENTS = [tutor_agent.SPEC, research.SPEC, analyst.SPEC, assistant_agent.SPEC]


@router.get("/agents")
async def list_agents(user: CurrentUser):
    """The four harnessed agents: role, tools, guardrails and step budget."""
    return {"engine": "claude" if llm.enabled() else "offline", "agents": [a.describe() for a in AGENTS]}


@router.get("/courses/{course_id}/agents/runs")
async def agent_runs(course_id: int, user: CurrentUser, db: DB, agent: str | None = None, limit: int = 30):
    """Recent traces (staff only). Traces contain tool calls and guardrail results, never student identities."""
    await course_access(db, user, course_id, staff=True)
    stmt = select(AgentRun).where(AgentRun.course_id == course_id)
    if agent:
        stmt = stmt.where(AgentRun.agent == agent)
    runs = (await db.scalars(stmt.order_by(AgentRun.id.desc()).limit(min(limit, 200)))).all()
    return [
        {
            "id": r.id,
            "agent": r.agent,
            "task": r.task,
            "engine": r.engine,
            "status": r.status,
            "steps": r.steps,
            "guardrails": r.guardrails,
            "duration_ms": r.duration_ms,
            "summary": r.summary if r.agent != "tutor" else "",  # student questions stay private
            "created_at": r.created_at,
        }
        for r in runs
    ]


# --- research notes ----------------------------------------------------------------------------------


def note_out(note: ResearchNote) -> dict:
    return {
        "topic": note.topic,
        "content": note.content,
        "sources": note.sources,
        "engine": note.engine,
        "guardrails": note.guardrails,
        "created_at": note.created_at,
    }


@router.get("/courses/{course_id}/research/topics")
async def research_topics(course_id: int, user: CurrentUser, db: DB):
    await course_access(db, user, course_id)
    notes = set((await db.scalars(select(ResearchNote.topic).where(ResearchNote.course_id == course_id))).all())
    return [{**t, "has_note": t["name"] in notes} for t in await course_topics(db, course_id)]


@router.get("/courses/{course_id}/research", dependencies=[rate_limit("research", 20)])
async def get_research_note(course_id: int, user: CurrentUser, db: DB, topic: str = Query(min_length=2)):
    """The research agent's note on a topic; written on first request."""
    course = await course_access(db, user, course_id)
    return note_out(await research.ensure_note(db, course, topic))


class ResearchIn(BaseModel):
    topic: str = Field(min_length=2, max_length=256)


@router.post("/courses/{course_id}/research", dependencies=[rate_limit("research", 20)])
async def refresh_research_note(course_id: int, body: ResearchIn, user: CurrentUser, db: DB):
    """Staff: (re)run the research agent on a topic, e.g. after new slides were uploaded."""
    course = await course_access(db, user, course_id, staff=True)
    return note_out(await research.research(db, course, body.topic))


# --- tracked problems -----------------------------------------------------------------------------------


@router.get("/courses/{course_id}/me/problems")
async def my_problems(course_id: int, user: CurrentUser, db: DB, include_resolved: bool = False):
    """The student's own gaps and misconceptions, as found by the analysing agent."""
    await course_access(db, user, course_id)
    stmt = select(StudentProblem).where(StudentProblem.user_id == user.id, StudentProblem.course_id == course_id)
    if not include_resolved:
        stmt = stmt.where(StudentProblem.status == "open")
    rows = (await db.scalars(stmt.order_by(StudentProblem.severity.desc(), StudentProblem.id))).all()
    return [analyst.problem_out(p) for p in rows]


@router.post("/problems/{problem_id}/resolve")
async def resolve_problem(problem_id: int, user: CurrentUser, db: DB, reopen: bool = False):
    problem = await db.get(StudentProblem, problem_id)
    if not problem or problem.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Problem not found")
    problem.status = "open" if reopen else "resolved"
    await db.commit()
    return analyst.problem_out(problem)


@router.get("/courses/{course_id}/problems/overview")
async def problems_overview(course_id: int, user: CurrentUser, db: DB):
    """Staff: occurring student problems per topic, anonymous (counts and descriptions only)."""
    await course_access(db, user, course_id, staff=True)
    return await analyst.overview(db, course_id)
