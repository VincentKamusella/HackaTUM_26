import pytest

from app.services import llm, rag_service
from app.services.rag_service import Hit, TutorAnswer, Verification, lexical_verification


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


async def test_history_roundtrip(client, student2, course_id):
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


async def test_claude_path_uses_verifier_correction(client, student, course_id, monkeypatch):
    """With an API key, the verifier's corrected answer replaces an unsupported one."""
    calls = []

    async def fake_structured(system, prompt, schema, **kwargs):
        calls.append(schema)
        if schema is TutorAnswer:
            assert "[S1]" in prompt and "Use only the numbered sources" in system
            return TutorAnswer(covered=True, answer="Dijkstra is always optimal [S1]", used_sources=["S1"])
        return Verification(
            supported=False,
            unsupported_claims=["always optimal"],
            corrected_answer="Dijkstra needs nonnegative edges [S1]",
        )

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(rag_service.llm, "structured", fake_structured)
    msg = await ask(client, student, course_id, "Why does Dijkstra not work with negative edges?")
    assert calls == [TutorAnswer, Verification]
    assert msg["content"] == "Dijkstra needs nonnegative edges [S1]"
    assert msg["meta"]["engine"] == "claude"
    assert msg["meta"]["verification"]["method"] == "llm"
