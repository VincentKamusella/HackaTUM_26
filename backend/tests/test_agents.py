import pytest
from sqlalchemy import select

from app.agents import analyst, harness, research
from app.agents.harness import AgentSpec, Guardrail, GuardrailResult, RunContext
from app.agents.research import Idea, ResearchDraft
from app.agents.tools import SEARCH_LECTURE, register
from app.database.connection import SessionLocal
from app.models import AgentRun, Course
from app.services.rag_service import retrieve


async def course(db):
    return await db.scalar(select(Course).limit(1))


async def test_harness_whitelists_tools_traces_and_repairs():
    from pydantic import BaseModel

    class Out(BaseModel):
        text: str

    async def shout(ctx, out):
        return GuardrailResult(False, "made it loud", out.model_copy(update={"text": out.text.upper()}))

    spec = AgentSpec("demo", "Demo", "test", "sys", [SEARCH_LECTURE], [Guardrail("loud", "", shout)], max_steps=1)

    async def policy(ctx):
        found = await ctx.call("search_lecture", query="Bellman-Ford", k=1)
        with pytest.raises(LookupError):
            await ctx.call("read_slide", document_id=1, page=1)  # not whitelisted for this agent
        return Out(text=found[:12])

    async with SessionLocal() as db:
        ctx = RunContext(db=db, course=await course(db))
        result = await harness.run(spec, ctx, task="t", prompt="p", output=Out, offline=policy, summary="s")
        assert result.engine == "offline" and result.status == "repaired"
        assert result.output.text == result.output.text.upper()
        run = await db.get(AgentRun, result.run_id)
        assert run.agent == "demo" and run.steps[0]["tool"] == "search_lecture"
        assert run.guardrails == [{"name": "loud", "passed": False, "detail": "made it loud"}]
        await db.rollback()


async def test_research_guardrails_drop_unfaithful_items():
    async with SessionLocal() as db:
        c = await course(db)
        ctx = RunContext(db=db, course=c, spec=research.SPEC)
        register(ctx, await retrieve(db, c.id, "knapsack running time", k=2, kinds=["slides"]))
        draft = ResearchDraft(
            summary="s",
            key_ideas=[
                Idea(title="ok", explanation="Running time Θ(n·W) is pseudo-polynomial", source_refs=["S1"]),
                Idea(title="uncited", explanation="Running time Θ(n·W) is pseudo-polynomial", source_refs=[]),
                Idea(title="invented", explanation="Use a transformer with attention heads", source_refs=["S1"]),
            ],
        )
        grounded = await research._lecture_grounded(ctx, draft)
        assert not grounded.passed and [i.title for i in grounded.output.key_ideas] == ["ok"]

        notation = await research._lecture_notation(
            ctx,
            ResearchDraft(
                summary="s",
                key_ideas=[
                    Idea(
                        title="lecture", explanation="The table has (n+1) × (W+1) entries, Θ(n·W)", source_refs=["S1"]
                    ),
                    Idea(title="foreign", explanation="Write it as KNAP(i, c) = best value", source_refs=["S1"]),
                ],
            ),
        )
        assert not notation.passed and [i.title for i in notation.output.key_ideas] == ["lecture"]


async def test_research_note_endpoint_and_lecture_faithfulness(client, student, prof, course_id):
    note = (
        await client.get(f"/api/courses/{course_id}/research", params={"topic": "Bellman-Ford"}, headers=student)
    ).json()
    assert note["content"]["key_ideas"] and note["sources"]
    assert {c["name"] for c in note["guardrails"]["checks"]} == {
        "lecture_grounded",
        "lecture_notation",
        "no_outside_methods",
    }
    assert all(s["kind"] in ("slides", "script", "recording", "exam") for s in note["sources"])
    assert (
        await client.post(f"/api/courses/{course_id}/research", headers=student, json={"topic": "Bellman-Ford"})
    ).status_code == 403
    topics = (await client.get(f"/api/courses/{course_id}/research/topics", headers=prof)).json()
    assert any(t["name"] == "Bellman-Ford" and t["has_note"] for t in topics)


def test_offline_observation_heuristics():
    assert analyst.offline_observation("Why is Dijkstra wrong with negative edges?", False).is_problem
    assert analyst.offline_observation("I thought Quicksort is always n log n", False).kind == "misconception"
    assert not analyst.offline_observation("Bellman-Ford", False).is_problem
    assert analyst.offline_observation("Bellman-Ford", True).is_problem  # asked again about an open topic


async def test_problems_are_private_and_overview_is_anonymous(client, student, student2, prof, course_id):
    await client.post(
        f"/api/courses/{course_id}/tutor/ask",
        headers=student2,
        json={"question": "Why does Quicksort need a good pivot?", "session": "agents"},
    )
    mine = (await client.get(f"/api/courses/{course_id}/me/problems", headers=student2)).json()
    problem = next(p for p in mine if p["topic"] == "Quicksort")
    assert problem["evidence"][0]["source"] == "tutor chat"
    others = (await client.get(f"/api/courses/{course_id}/me/problems", headers=student)).json()
    assert all(p["id"] != problem["id"] for p in others)
    assert (await client.post(f"/api/problems/{problem['id']}/resolve", headers=student)).status_code == 404

    assert (await client.get(f"/api/courses/{course_id}/problems/overview", headers=student)).status_code == 403
    overview = (await client.get(f"/api/courses/{course_id}/problems/overview", headers=prof)).json()
    entry = next(t for t in overview if t["topic"] == "Quicksort")
    assert entry["students"] >= 1 and "user_id" not in str(entry)

    resolved = (await client.post(f"/api/problems/{problem['id']}/resolve", headers=student2)).json()
    assert resolved["status"] == "resolved"


async def test_agent_specs_and_runs(client, student, prof, course_id):
    data = (await client.get("/api/agents", headers=student)).json()
    names = {a["name"]: a for a in data["agents"]}
    assert set(names) == {"tutor", "research", "analyst", "assistant"}
    assert {t["name"] for t in names["research"]["tools"]} >= {"search_lecture", "search_recordings"}
    assert all(a["guardrails"] for a in data["agents"])

    assert (await client.get(f"/api/courses/{course_id}/agents/runs", headers=student)).status_code == 403
    runs = (await client.get(f"/api/courses/{course_id}/agents/runs", headers=prof)).json()
    assert runs and {"tutor", "analyst"} <= {r["agent"] for r in runs}
    assert all(r["summary"] == "" for r in runs if r["agent"] == "tutor")  # student questions stay private


async def test_claude_tool_loop_executes_tools_and_returns_parsed_output(monkeypatch):
    """The harness loop against a scripted fake client: one tool call, then the structured answer."""
    from types import SimpleNamespace

    from pydantic import BaseModel

    from app.services import llm

    class Out(BaseModel):
        text: str

    requests = []

    class FakeMessages:
        async def parse(self, **kwargs):
            requests.append(kwargs)
            if len(requests) == 1:
                call = SimpleNamespace(type="tool_use", id="tu_1", name="search_lecture", input={"query": "pivot"})
                return SimpleNamespace(stop_reason="tool_use", content=[call], parsed_output=None)
            return SimpleNamespace(stop_reason="end_turn", content=[], parsed_output=Out(text="done"))

    fake = SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages()))
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "client", lambda: fake)
    spec = AgentSpec("demo", "Demo", "test", "sys", [SEARCH_LECTURE], [], max_steps=2)

    async def never(_):
        raise AssertionError("offline policy must not run")

    async with SessionLocal() as db:
        ctx = RunContext(db=db, course=await course(db))
        result = await harness.run(spec, ctx, task="t", prompt="p", output=Out, offline=never)
        assert result.engine == "claude" and result.output.text == "done"
        tool_result = requests[1]["messages"][-1]["content"][0]
        assert tool_result["tool_use_id"] == "tu_1" and "[S1]" in tool_result["content"]
        assert requests[0]["tools"][0]["name"] == "search_lecture" and requests[0]["output_format"] is Out
        assert ctx.steps[0]["tool"] == "search_lecture"
        await db.rollback()
