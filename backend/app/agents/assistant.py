"""Teaching-assistant agent: supports the lecturer with drafts that always go through human approval.

Tasks: label problem clusters, draft explanatory slides / exercises / FAQ entries from a cluster, mock
exams, tutorial sheets and task variants. Generation logic and prompts live in the services
(agent_service, exam_service, variant_service, clustering_service); this module is their harness.
"""

import dataclasses
import json
import re
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import harness
from app.agents.guardrails import valid_refs
from app.agents.harness import AgentResult, AgentSpec, Guardrail, GuardrailResult, RunContext
from app.agents.tools import (
    GET_CLUSTER,
    GET_PROBLEM_STATS,
    READ_SLIDE,
    SEARCH_EXAM_TASKS,
    SEARCH_LECTURE,
    register,
)
from app.models import Course, Enrollment, User
from app.services.rag_service import Hit

SYSTEM = (
    "You are the teaching assistant agent of the lecturer. You create material that the lecturer reviews and "
    "approves before any student sees it. Use only content from the numbered sources and the tools, adopt the "
    "lecture's notation and terms and imitate the style of the slides. List the sources you used as source_refs. "
    "Student questions and comments are anonymous: never guess or mention who asked."
)


def _dump(out: Any) -> dict:
    return out.model_dump() if isinstance(out, BaseModel) else dict(out)


def _rebuild(out: Any, data: dict) -> Any:
    return type(out).model_validate(data) if isinstance(out, BaseModel) else data


async def _anonymous(ctx: RunContext, out: Any) -> GuardrailResult:
    """Drafts are shown to the whole course: they must not name any course member."""
    rows = await ctx.db.execute(
        select(User.display_name, User.username)
        .join(Enrollment, Enrollment.user_id == User.id)
        .where(Enrollment.course_id == ctx.course.id, Enrollment.role == "student")
    )
    names = {n for row in rows.all() for n in row if n and len(n) >= 3}
    text = json.dumps(_dump(out), ensure_ascii=False)
    found = [n for n in names if re.search(rf"\b{re.escape(n)}\b", text, re.I)]
    if not found:
        return GuardrailResult(True, "no student is named")
    for name in found:
        text = re.sub(rf"\b{re.escape(name)}\b", "a student", text, flags=re.I)
    return GuardrailResult(False, f"removed {len(found)} student name(s)", _rebuild(out, json.loads(text)))


async def _cites_sources(ctx: RunContext, out: Any) -> GuardrailResult:
    """Model drafts must name the sources they used; unknown refs are dropped."""
    data = _dump(out)
    if "source_refs" not in data:
        return GuardrailResult(True, "no citations required for this task")
    valid = valid_refs(ctx)
    refs = [r.strip("[] ") for r in data["source_refs"]]
    good = [r for r in refs if r in valid]
    if good and len(good) == len(refs):
        return GuardrailResult(True, f"cites {len(good)} lecture source(s)")
    fixed = good or sorted(valid, key=lambda r: int(r[1:]))[:2]
    return GuardrailResult(
        False, "citations repaired to sources the agent read", _rebuild(out, {**data, "source_refs": fixed})
    )


SPEC = AgentSpec(
    name="assistant",
    title="Teaching assistant agent",
    purpose="Turns problem clusters into draft slides, exercises, FAQ entries, mock exams and tutorial sheets in "
    "the lecturer's style – nothing is published without the lecturer's approval.",
    system=SYSTEM,
    tools=[GET_CLUSTER, GET_PROBLEM_STATS, SEARCH_LECTURE, SEARCH_EXAM_TASKS, READ_SLIDE],
    guardrails=[
        Guardrail("cites_sources", "Every draft names the lecture sources it is built on.", _cites_sources),
        Guardrail("anonymous", "Drafts never name a student.", _anonymous),
    ],
    max_steps=4,
    effort="high",
)


async def run_task[T: BaseModel](
    db: AsyncSession,
    course: Course,
    *,
    task: str,
    system: str,
    prompt: str,
    output: type[T],
    offline,
    known_sources: list[Hit] | None = None,
    effort: str | None = None,
    summary: str = "",
) -> AgentResult:
    """Run one assistant task. `known_sources` are pre-fetched [S1..] sources already listed in the prompt."""
    ctx = RunContext(db=db, course=course)
    register(ctx, known_sources or [])
    spec = dataclasses.replace(SPEC, system=f"{SYSTEM}\n\n{system}", effort=effort or SPEC.effort)
    return await harness.run(spec, ctx, task=task, prompt=prompt, output=output, offline=offline, summary=summary)
