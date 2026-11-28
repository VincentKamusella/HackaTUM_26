import pytest

from app.services import llm, rag_service
from app.services.rag_service import Hit, TutorAnswer, Verification, lexical_verification


async def ask(client, headers, course_id, question, **extra):
    res = await client.post(f"/api/courses/{course_id}/tutor/ask", headers=headers,
                            json={"question": question, "session": "test", **extra})
    assert res.status_code == 200, res.text
    return res.json()


async def test_answer_cites_slide(client, student, course_id):
    msg = await ask(client, student, course_id, "Warum funktioniert Dijkstra nicht mit negativen Kanten?")
    assert msg["meta"]["covered"] is True
    assert msg["sources"][0]["label"] == "Folie 4, Vorlesung 6"
    assert "[S1]" in msg["content"]
    assert msg["meta"]["verification"]["supported"] is True


@pytest.mark.parametrize("question", ["Wie funktioniert ein Transformer mit Attention?", "Wie backe ich einen Kuchen?"])
async def test_out_of_scope_is_honest(client, student, course_id, question):
    msg = await ask(client, student, course_id, question)
    assert msg["meta"]["covered"] is False
    assert msg["sources"] == []
    assert "nichts im Kursmaterial" in msg["content"]


async def test_homework_mode_gives_no_solution(client, student, course_id):
    msg = await ask(client, student, course_id, "Wie löse ich Aufgabe 6.2 Münzwechsel?")
    assert msg["meta"]["homework_mode"] is True
    assert "Hausaufgaben-Modus" in msg["content"]
    assert all(s["kind"] != "exercise" for s in msg["sources"])


async def test_general_question_is_not_homework(client, student, course_id):
    msg = await ask(client, student, course_id, "Was ist der Unterschied zwischen Memoization und Bottom-up?")
    assert msg["meta"]["homework_mode"] is False
    assert any(s["label"] == "Folie 6, Vorlesung 5" for s in msg["sources"])


async def test_history_roundtrip(client, student2, course_id):
    await ask(client, student2, course_id, "Was ist das Master-Theorem?")
    history = (await client.get(f"/api/courses/{course_id}/tutor/history", params={"session": "test"},
                                headers=student2)).json()
    assert [m["role"] for m in history] == ["user", "assistant"]
    await client.delete(f"/api/courses/{course_id}/tutor/history", params={"session": "test"}, headers=student2)
    history = (await client.get(f"/api/courses/{course_id}/tutor/history", params={"session": "test"},
                                headers=student2)).json()
    assert history == []


async def test_search_jumps_to_slide(client, student, course_id):
    hits = (await client.get(f"/api/courses/{course_id}/search", params={"q": "Bellman-Ford negative Zyklen"},
                             headers=student)).json()
    assert hits[0]["label"] == "Folie 5, Vorlesung 6"


def _hit(text: str) -> Hit:
    return Hit(1, 1, "VL", "slides", 5, 3, "Heading", text, 0.5, False)


def test_lexical_verifier_flags_unsupported_claim():
    hits = [_hit("Dijkstra benötigt nichtnegative Kantengewichte und eine Prioritätswarteschlange")]
    ok = lexical_verification(hits, "- Dijkstra benötigt nichtnegative Kantengewichte [S1]")
    assert ok["supported"] is True
    bad = lexical_verification(hits, "- Transformer nutzen Attention über alle Tokens parallel [S1]")
    assert bad["supported"] is False and bad["unsupported_claims"]


async def test_claude_path_uses_verifier_correction(client, student, course_id, monkeypatch):
    """With an API key, the verifier's corrected answer replaces an unsupported one."""
    calls = []

    async def fake_structured(system, prompt, schema, **kwargs):
        calls.append(schema)
        if schema is TutorAnswer:
            assert "[S1]" in prompt and "Nutze ausschließlich" in system
            return TutorAnswer(covered=True, answer="Dijkstra ist immer optimal [S1]", used_sources=["S1"])
        return Verification(supported=False, unsupported_claims=["immer optimal"],
                            corrected_answer="Dijkstra braucht nichtnegative Kanten [S1]")

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(rag_service.llm, "structured", fake_structured)
    msg = await ask(client, student, course_id, "Warum funktioniert Dijkstra nicht mit negativen Kanten?")
    assert calls == [TutorAnswer, Verification]
    assert msg["content"] == "Dijkstra braucht nichtnegative Kanten [S1]"
    assert msg["meta"]["engine"] == "claude"
    assert msg["meta"]["verification"]["method"] == "llm"
