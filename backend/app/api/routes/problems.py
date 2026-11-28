"""Tracked student problems (analysing agent): the student's own list and the anonymous staff overview.

Agent internals (harness specs, run traces, research notes) are deliberately not exposed over HTTP.
"""

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.agents import analyst
from app.api.deps import DB, CurrentUser, course_access
from app.models import StudentProblem

router = APIRouter(tags=["problems"])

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
