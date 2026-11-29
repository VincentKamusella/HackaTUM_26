import asyncio
import itertools

import pytest

from app.agents.tutor import TutorAnswer, Verification
from app.services import llm, verification
from app.services.rag_service import Hit, lexical_verification
from tests.conftest import login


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
    assert "Key idea" in tutor["content"] and "?" not in tutor["content"].split("**Key idea:**")[1]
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
    """Curiosity stores nothing; confusion gets Delia's check; a wrong answer files the gap; the tutor then
    addresses it ("Your focus")."""
    s = {"session": "focus-flow"}
    first = await ask(client, student, course_id, "Why is the knapsack running time pseudo-polynomial?", **s)
    assert first["meta"]["focus"] is None and "gap_check" not in first["meta"]
    stuck = await ask(client, student, course_id, "I don't understand the pseudo-polynomial running time", **s)
    assert stuck["meta"]["gap_check"]["status"] == "offered"  # Delia asks first whether to test it
    url = f"/api/courses/{course_id}/tutor/messages/{stuck['id']}/gap-check"
    assert (await client.post(url, headers=student, json={"action": "accept"})).json()["status"] == "asked"
    problems = (await client.get(f"/api/courses/{course_id}/me/problems", headers=student)).json()
    assert not any(p["topic"] == "Knapsack: running time" for p in problems)  # still only a private suspicion

    wrong = await ask(client, student, course_id, "it is polynomial in n and W so it is fine", **s)
    assert wrong["meta"]["check_feedback"]["verdict"] == "wrong"
    problems = (await client.get(f"/api/courses/{course_id}/me/problems", headers=student)).json()
    assert any(p["topic"] == "Knapsack: running time" for p in problems)  # confirmed: now it counts

    again = await ask(client, student, course_id, "Why is knapsack pseudo-polynomial again?", **s)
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
    answer = TutorAnswer(covered=True, answer="Dijkstra is always optimal [S1] [S999]", used_sources=["S1"])
    calls = fake_claude(lambda spec, prompt, output: answer if spec.name == "chatbot" else None)

    async def verifier(system, prompt, schema, **kwargs):
        assert schema is Verification and "[S999]" not in prompt  # invalid citation stripped before verifying
        return Verification(
            supported=False,
            unsupported_claims=["always optimal"],
            corrected_answer="Dijkstra needs nonnegative edges [S1]",
        )

    monkeypatch.setattr(llm, "structured", verifier)
    msg = await ask(
        client, student, course_id, "Why does Dijkstra not work with negative edges?", session="verify-correction"
    )
    assert calls[0]["agent"] == "chatbot" and "back those statements with their source" in calls[0]["system"]
    assert "Persona: Act as a patient tutor" in calls[0]["system"]
    # the student gets the answer at once; the check runs in the background and corrects it afterwards
    assert msg["meta"]["verification_pending"] is True and msg["content"].strip() == "Dijkstra is always optimal [S1]"
    await asyncio.gather(*verification.pending)
    checked = (await client.get(f"/api/courses/{course_id}/tutor/messages/{msg['id']}", headers=student)).json()
    assert checked["content"] == "Dijkstra needs nonnegative edges [S1]" and checked["meta"]["corrected_after_check"]
    assert checked["meta"]["verification_pending"] is False and checked["meta"]["verification"]["method"] == "llm"


async def test_sessions_list_separate_chats(client, student2, course_id):
    """Each chat is its own session; the list shows the first question as title, newest chat first."""
    for session, question in (
        ("chat-a", "Why does Dijkstra not work with negative edges?"),
        ("chat-b", "How do I apply the master theorem?"),
    ):
        res = await client.post(
            f"/api/courses/{course_id}/tutor/ask", headers=student2, json={"question": question, "session": session}
        )
        assert res.status_code == 200, res.text
    chats = (await client.get(f"/api/courses/{course_id}/tutor/sessions", headers=student2)).json()
    ids = [c["id"] for c in chats]
    assert ids.index("chat-b") < ids.index("chat-a")
    chat_a = next(c for c in chats if c["id"] == "chat-a")
    assert chat_a["title"].startswith("Why does Dijkstra") and chat_a["messages"] == 2
    await client.delete(f"/api/courses/{course_id}/tutor/history?session=chat-b", headers=student2)
    ids = [c["id"] for c in (await client.get(f"/api/courses/{course_id}/tutor/sessions", headers=student2)).json()]
    assert "chat-b" not in ids and "chat-a" in ids


def _pdf(text: str) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cf0000000301"
    "0100c9fe92ef0000000049454e44ae426082"
)


async def test_ask_with_files(client, student2, course_id):
    """A PDF helps retrieval through its text; a photo is stored but cannot be read offline."""
    files = [
        ("files", ("sheet.pdf", _pdf("Dijkstra negative edges final vertex"), "application/pdf")),
        ("files", ("photo.png", PNG, "image/png")),
    ]
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask-files",
        headers=student2,
        data={"question": "What is wrong here?", "session": "files"},
        files=files,
    )
    assert res.status_code == 200, res.text
    reply = res.json()
    assert reply["meta"]["covered"] is True and reply["meta"]["attachments_read"] is True
    history = (await client.get(f"/api/courses/{course_id}/tutor/history?session=files", headers=student2)).json()
    stored = history[0]["meta"]["attachments"]
    assert [a["name"] for a in stored] == ["sheet.pdf", "photo.png"]
    token = student2["Authorization"].split()[1]
    got = await client.get(f"/api/courses/{course_id}/tutor/files/{stored[1]['id']}?token={token}")
    assert got.status_code == 200 and got.content == PNG and got.headers["content-type"] == "image/png"
    other = await login(client, "chris")
    nope = await client.get(f"/api/courses/{course_id}/tutor/files/{stored[1]['id']}", headers=other)
    assert nope.status_code in (401, 404)


async def test_ask_files_rejects_other_types(client, student2, course_id):
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask-files",
        headers=student2,
        data={"question": "Look at this", "session": "files"},
        files=[("files", ("x.exe", b"MZ", "application/octet-stream"))],
    )
    assert res.status_code == 400


async def test_with_a_model_every_question_reaches_it_with_the_whole_course(client, student, course_id, fake_claude):
    """No keyword gate: a question the slide search cannot match still goes to the model, which gets the complete
    knowledge base, explains the topic from its own knowledge and marks the answer as not from the course."""
    reply = TutorAnswer(
        covered=False,
        answer="This is not in your course material. The Coriolis force is an apparent force in a rotating "
        "frame, F = -2m (ω × v). Related in the course: shortest paths [S1].",
        used_sources=["S1"],
    )
    calls = fake_claude(lambda spec, prompt, output: reply if spec.name == "chatbot" else None)
    msg = await ask(client, student, course_id, "How does the Coriolis force work?", session="whole-course")
    assert len(calls) == 1 and calls[0]["agent"] == "chatbot"  # the model was asked
    prompt = calls[0]["prompt"]
    for title in ("Sorting", "Dynamic Programming", "Shortest Paths"):  # every lecture is in the context
        assert title in prompt
    assert "COURSE MATERIAL:" in prompt and "old exam" in prompt and "[S40]" in prompt
    assert "complete knowledge base of this course" in calls[0]["system"]
    assert "Judge by meaning, not by wording" in calls[0]["system"]
    assert "Answer every question. Never refuse" in calls[0]["system"]  # a normal chatbot, not a gatekeeper
    # the model's own words reach the student, marked as not covered, with the page it pointed to
    assert msg["meta"]["covered"] is False and msg["meta"]["engine"] == "llm"
    assert "apparent force in a rotating frame" in msg["content"]  # explained, not refused
    assert len(msg["sources"]) == 1 and msg["sources"][0]["ref"] == "S1"

    # a short follow-up is answered from the conversation, not rejected for lack of keywords
    calls.clear()
    await ask(client, student, course_id, "sure?", session="whole-course")
    assert len(calls) == 1 and "How does the Coriolis force work?" in calls[0]["prompt"]


async def test_large_course_gets_contents_plus_closest_pages(client, student, course_id, fake_claude, monkeypatch):
    """Over the budget the model still sees every page heading; only the closest pages come in full."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "tutor_context_chars", 1500)
    calls = fake_claude(
        lambda spec, prompt, output: (
            TutorAnswer(covered=True, answer="Relax edges [S1]", used_sources=["S1"])
            if spec.name == "chatbot"
            else None
        )
    )
    await ask(client, student, course_id, "Why does Dijkstra not work with negative edges?", session="big-course")
    prompt, system = calls[0]["prompt"], calls[0]["system"]
    assert "complete table of contents" in system and "heading only" in prompt
    assert "Why no negative edges with Dijkstra?" in prompt  # the closest page, in full
    assert "Master theorem" in prompt  # a far-away page still appears as a heading
    assert "[S40]" not in prompt  # only the pages given in full are citable


def sse_events(body: str) -> list[tuple[str, dict]]:
    import json

    out = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        out.append((lines["event"], json.loads(lines["data"])))
    return out


async def test_streamed_answer_arrives_while_written(client, student, course_id, fake_claude):
    """/tutor/ask-stream sends the growing answer, then the stored message; the course is one cacheable block."""

    async def streaming(spec, prompt, output):  # the model writes its JSON reply token by token
        raw = '{"covered": true, "answer": "Relax every edge |V|-1 times [S1].", "used_sources": ["S1"]}'
        for end in range(20, len(raw) + 1, 9):
            await calls[-1]["ctx"].data["on_delta"](raw[:end])
        return TutorAnswer(covered=True, answer="Relax every edge |V|-1 times [S1].", used_sources=["S1"])

    calls = fake_claude(lambda spec, prompt, output: None)
    from app.agents import harness

    original = harness._model_loop

    async def loop(spec, ctx, prompt, output):
        await original(spec, ctx, prompt, output)  # records the call (the fixture's loop)
        return await streaming(spec, prompt, output)

    harness._model_loop = loop
    try:
        res = await client.post(
            f"/api/courses/{course_id}/tutor/ask-stream",
            headers=student,
            json={"question": "How does Bellman-Ford work?", "session": "stream"},
        )
    finally:
        harness._model_loop = original
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/event-stream")
    events = sse_events(res.text)
    deltas = [d["text"] for kind, d in events if kind == "delta"]
    assert (
        deltas
        and deltas[-1].startswith("Relax every edge")
        and all(b.startswith(a) for a, b in itertools.pairwise(deltas))
    )
    kind, msg = events[-1]
    assert kind == "done" and msg["content"].startswith("Relax every edge") and msg["meta"]["verification_pending"]
    call = calls[0]
    assert call["offer_tools"] is False  # whole course in context: one call, no tool round trips
    first = call["blocks"][0]
    assert first["text"].startswith("COURSE MATERIAL:") and first["cache_control"] == {"type": "ephemeral"}
    assert "How does Bellman-Ford work?" not in first["text"]  # the question stays out of the cached block
    await asyncio.gather(*verification.pending)


async def test_streamed_answer_offline_sends_the_message(client, student, course_id):
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask-stream",
        headers=student,
        json={"question": "Why does Dijkstra not work with negative edges?", "session": "stream-offline"},
    )
    events = sse_events(res.text)
    assert [k for k, _ in events] == ["done"] and events[0][1]["meta"]["verification"]["method"] == "lexical"
    assert "verification_pending" not in events[0][1]["meta"]  # offline the check is instant
