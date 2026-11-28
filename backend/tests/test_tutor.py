import pytest

from app.agents.tutor import TutorAnswer, Verification
from app.services import llm
from app.services.rag_service import Hit, lexical_verification


async def ask(client, headers, course_id, question, **extra):
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask", headers=headers, json={"question": question, "session": "test", **extra}
    )
    assert res.status_code == 200, res.text
    return res.json()


async def test_answer_cites_slide(client, student, course_id):
    msg = await ask(client, student, course_id, "Why does Dijkstra not work with negative edges?")
    assert msg["meta"]["covered"] is True
    assert msg["sources"][0]["label"] == "Slide 4, Lecture 6"
    assert "[S1]" in msg["content"]
    assert msg["meta"]["verification"]["supported"] is True
    assert msg["meta"]["topic"] == "Why no negative edges with Dijkstra?" and msg["meta"]["run_id"]


@pytest.mark.parametrize("question", ["How does a transformer with attention work?", "How do I bake a cake?"])
async def test_out_of_scope_is_honest(client, student, course_id, question):
    msg = await ask(client, student, course_id, question)
    assert msg["meta"]["covered"] is False
    assert msg["sources"] == []
    assert "cannot find anything about this in the course material" in msg["content"]


async def test_homework_mode_gives_no_solution(client, student, course_id):
    msg = await ask(client, student, course_id, "How do I solve exercise 6.2 coin change?")
    assert msg["meta"]["homework_mode"] is True
    assert "Homework mode" in msg["content"]
    assert all(s["kind"] != "exercise" for s in msg["sources"])


async def test_general_question_is_not_homework(client, student, course_id):
    msg = await ask(client, student, course_id, "What is the difference between memoization and bottom-up?")
    assert msg["meta"]["homework_mode"] is False
    assert any(s["label"] == "Slide 6, Lecture 5" for s in msg["sources"])


async def test_personas_change_the_framing(client, student2, course_id):
    q = "What is the master theorem?"
    tutor = await ask(client, student2, course_id, q, persona="tutor")
    friend = await ask(client, student2, course_id, q, persona="friend")
    strict = await ask(client, student2, course_id, q, persona="strict")
    assert "Check yourself" in tutor["content"]
    assert "together" in friend["content"]
    assert "Exact notation" in strict["content"] and "T(n)" in strict["content"]
    assert {m["meta"]["persona"] for m in (tutor, friend, strict)} == {"tutor", "friend", "strict"}
    assert all(m["meta"]["verification"]["supported"] for m in (tutor, friend, strict))


async def test_go_deeper_uses_research_note(client, student2, course_id):
    msg = await ask(client, student2, course_id, "When do I use memoization and when bottom-up?", style="deeper")
    assert msg["meta"]["research_used"] is True
    assert "Deeper explanation" in msg["content"] and "In the lecture" in msg["content"]
    assert any(s["kind"] == "recording" for s in msg["sources"])  # the lecturer's own words
    assert msg["meta"]["verification"]["supported"] is True


async def test_example_style_uses_exam_task(client, student2, course_id):
    msg = await ask(client, student2, course_id, "How does the knapsack recurrence work?", style="example")
    assert "Example from the course" in msg["content"]
    assert any(s["kind"] == "exam" for s in msg["sources"])


async def test_tracked_problem_personalises_answer(client, student, course_id):
    first = await ask(client, student, course_id, "Why is the knapsack running time pseudo-polynomial?")
    assert first["meta"]["focus"] is None
    problems = (await client.get(f"/api/courses/{course_id}/me/problems", headers=student)).json()
    assert any(p["topic"] == "Knapsack: running time" for p in problems)  # the analysing agent noticed

    again = await ask(client, student, course_id, "I still don't get what pseudo-polynomial means for knapsack")
    assert again["meta"]["focus"] and "Your focus" in again["content"]


async def test_history_roundtrip(client, student2, course_id):
    await ask(client, student2, course_id, "What is the master theorem?")
    await client.delete(f"/api/courses/{course_id}/tutor/history", params={"session": "test"}, headers=student2)
    await ask(client, student2, course_id, "What is the master theorem?")
    history = (
        await client.get(f"/api/courses/{course_id}/tutor/history", params={"session": "test"}, headers=student2)
    ).json()
    assert [m["role"] for m in history] == ["user", "assistant"]
    await client.delete(f"/api/courses/{course_id}/tutor/history", params={"session": "test"}, headers=student2)
    history = (
        await client.get(f"/api/courses/{course_id}/tutor/history", params={"session": "test"}, headers=student2)
    ).json()
    assert history == []


async def test_search_jumps_to_slide(client, student, course_id):
    hits = (
        await client.get(
            f"/api/courses/{course_id}/search", params={"q": "Bellman-Ford negative cycles"}, headers=student
        )
    ).json()
    assert hits[0]["label"] == "Slide 5, Lecture 6"


def _hit(text: str) -> Hit:
    return Hit(1, 1, "L", "slides", 5, 3, "Heading", text, 0.5, False)


def test_lexical_verifier_flags_unsupported_claim():
    hits = [_hit("Dijkstra requires nonnegative edge weights and a priority queue")]
    ok = lexical_verification(hits, "- Dijkstra requires nonnegative edge weights [S1]")
    assert ok["supported"] is True
    bad = lexical_verification(hits, "- Transformers use attention across all tokens in parallel [S1]")
    assert bad["supported"] is False and bad["unsupported_claims"]


async def test_claude_path_uses_verifier_correction(client, student, course_id, monkeypatch, fake_claude):
    """With an API key, the verifier's corrected answer replaces an unsupported one."""
    answer = TutorAnswer(covered=True, answer="Dijkstra is always optimal [S1] [S9]", used_sources=["S1"])
    calls = fake_claude(lambda spec, prompt, output: answer if spec.name == "tutor" else None)

    async def verifier(system, prompt, schema, **kwargs):
        assert schema is Verification and "[S9]" not in prompt  # invalid citation stripped before verifying
        return Verification(
            supported=False,
            unsupported_claims=["always optimal"],
            corrected_answer="Dijkstra needs nonnegative edges [S1]",
        )

    monkeypatch.setattr(llm, "structured", verifier)
    msg = await ask(client, student, course_id, "Why does Dijkstra not work with negative edges?")
    assert calls[0]["agent"] == "tutor" and "Use only the numbered sources" in calls[0]["system"]
    assert "Persona: Act as a patient tutor" in calls[0]["system"]
    assert msg["content"] == "Dijkstra needs nonnegative edges [S1]"
    assert msg["meta"]["engine"] == "claude" and msg["meta"]["verification"]["method"] == "llm"
