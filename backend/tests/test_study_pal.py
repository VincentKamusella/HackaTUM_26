"""The one chatbot in Study Pal mode (chatbot_harness.md A6, B3-B5): same chats and API as Tutor mode,
peer turns, the repair ladder, guardrails, summary and privacy."""

import json

from sqlalchemy import select

from app.agents import chatbot, study_pal
from app.agents.harness import RunContext
from app.agents.study_pal import Analysis, Claim, PalReply
from app.database.connection import SessionLocal
from app.models import AgentRun, StudentProblem, TutorMessage
from tests.conftest import login

PRIVATE_KEYS = ("ledger", "analysis", "verdict", "claims", "setup", "misconceptions", "run_id", "open_gaps")

DIJKSTRA = (
    "Dijkstra assumes that a vertex which is already final cannot be improved any more. But a negative edge "
    "can later yield a shorter path to a final vertex, so then Dijkstra returns wrong distances."
)


async def start(client, headers, course_id, session, topic="Dijkstra", **extra):
    res = await client.post(
        f"/api/courses/{course_id}/tutor/study-pal/start",
        headers=headers,
        json={"session": session, "topic": topic, "depth": "solid", **extra},
    )
    assert res.status_code == 201, res.text
    return res.json()


async def say(client, headers, course_id, session, text, mode="study_pal"):
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask",
        headers=headers,
        json={"question": text, "session": session, "mode": mode},
    )
    assert res.status_code == 200, res.text
    return res.json()


async def end(client, headers, course_id, session):
    res = await client.post(f"/api/courses/{course_id}/tutor/study-pal/end", headers=headers, json={"session": session})
    assert res.status_code == 200, res.text
    return res.json()


async def last_meta(session: str) -> dict:
    async with SessionLocal() as db:
        msg = await db.scalar(
            select(TutorMessage)
            .where(TutorMessage.session == session, TutorMessage.role == "assistant")
            .order_by(TutorMessage.id.desc())
            .limit(1)
        )
        return msg.meta


def assert_public(message: dict):
    body = json.dumps(message["meta"])
    assert not any(f'"{k}"' in body for k in PRIVATE_KEYS), body


async def test_modes_are_listed_for_the_selector(client, student, course_id):
    modes = (await client.get(f"/api/courses/{course_id}/tutor/modes", headers=student)).json()
    by_name = {m["name"]: m for m in modes}
    assert list(by_name) == ["tutor", "study_pal"]
    assert by_name["study_pal"]["setup"] == ["topic", "depth"] and by_name["tutor"]["setup"] == []
    assert {p["name"] for p in by_name["tutor"]["options"]["personas"]} == {"tutor", "friend", "strict"}


def test_both_modes_are_the_same_agent_with_one_harness():
    tutor_spec, pal_spec = chatbot.spec(chatbot.get("tutor")), chatbot.spec(chatbot.get("study_pal"))
    assert tutor_spec.name == pal_spec.name == "chatbot"
    for spec in (tutor_spec, pal_spec):
        assert spec.system.startswith(chatbot.PRINCIPLES[0])  # the shared principles propagate into every mode
    assert "Study Pal" in pal_spec.system and "Study Pal" not in tutor_spec.system
    assert {g.name for g in pal_spec.guardrails} >= {"one_question", "peer_voice"}
    assert {g.name for g in tutor_spec.guardrails} >= {"valid_citations", "grounded"}


async def test_start_invites_one_explanation(client, student, course_id):
    msg = await start(client, student, course_id, "pal-start")
    assert msg["mode"] == "study_pal" and msg["meta"]["state"] == "listen" and msg["meta"]["question_count"] == 1
    assert msg["content"].startswith("Explain it to me like I've never seen it")
    assert msg["meta"]["topic"] == "Dijkstra" and msg["sources"][0]["label"].startswith("Slide")
    assert_public(msg)


async def test_unknown_topic_is_honest_and_does_not_teach(client, student, course_id):
    msg = await start(client, student, course_id, "pal-unknown", topic="Quantum chromodynamics")
    assert msg["meta"]["state"] == "ended" and "can't find" in msg["content"]
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask",
        headers=student,
        json={"question": "Quarks carry colour charge.", "session": "pal-unknown", "mode": "study_pal"},
    )
    assert res.status_code == 409


async def test_study_pal_needs_a_start_in_the_chat(client, student, course_id):
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask",
        headers=student,
        json={"question": "Let me explain Dijkstra.", "session": "pal-none", "mode": "study_pal"},
    )
    assert res.status_code == 409


async def test_sound_explanation_gets_one_extension_question(client, student, course_id):
    await start(client, student, course_id, "pal-sound")
    msg = await say(client, student, course_id, "pal-sound", DIJKSTRA)
    assert msg["meta"]["state"] == "probe" and msg["meta"]["question_count"] == 1
    assert "Where else would the same idea show up?" in msg["content"]
    assert msg["meta"]["question_id"]
    assert_public(msg)
    meta = await last_meta("pal-sound")
    assert meta["verdict"] == "sound" and meta["move"] == "extend" and meta["repair_level"] == 0


async def test_stuck_student_climbs_the_ladder_then_gets_the_slide(client, student, course_id):
    await start(client, student, course_id, "pal-stuck")
    moves = []
    for _ in range(5):
        msg = await say(client, student, course_id, "pal-stuck", "I don't know, honestly.")
        moves.append((await last_meta("pal-stuck"))["move"])
        assert msg["meta"]["question_count"] <= 1
    assert moves == ["repair_1", "repair_2", "repair_3", "repair_4", "refer_to_material"]
    assert msg["meta"]["question_count"] == 0 and msg["meta"]["source_hint"]["label"].startswith("Slide")
    await say(client, student, course_id, "pal-stuck", DIJKSTRA)  # the student explains again
    assert (await last_meta("pal-stuck"))["repair_level"] == 0


async def test_replies_in_the_students_language(client, student, course_id):
    await start(client, student, course_id, "pal-de")
    msg = await say(
        client, student, course_id, "pal-de", "Ich weiß nicht, wie das mit den Kanten und der Reihenfolge ist."
    )
    assert "verliere ich dich" in msg["content"]


async def test_one_chat_switches_between_modes(client, student, course_id):
    """Tutor -> Study Pal -> Tutor in the same chat: one history, one chat in the list, every turn by `chatbot`."""
    first = await say(client, student, course_id, "pal-switch", "Why does Dijkstra fail with negative edges?", "tutor")
    assert first["mode"] == "tutor" and first["meta"]["covered"]
    await start(client, student, course_id, "pal-switch")
    await say(client, student, course_id, "pal-switch", DIJKSTRA)
    await end(client, student, course_id, "pal-switch")
    back = await say(client, student, course_id, "pal-switch", "And how does Bellman-Ford handle them?", "tutor")
    assert back["mode"] == "tutor"
    history = (await client.get(f"/api/courses/{course_id}/tutor/history?session=pal-switch", headers=student)).json()
    assert [m["mode"] for m in history] == ["tutor", "tutor", *["study_pal"] * 4, "tutor", "tutor"]
    for m in history:
        if m["mode"] == "study_pal":
            assert_public(m)
    chats = (await client.get(f"/api/courses/{course_id}/tutor/sessions", headers=student)).json()
    assert [c["id"] for c in chats].count("pal-switch") == 1
    async with SessionLocal() as db:
        tasks = ("study_pal_turn",)
        rows = (await db.execute(select(AgentRun.agent, AgentRun.task))).all()
    agents = {agent for agent, task in rows if task.startswith("tutor:") or task in tasks}
    assert agents == {"chatbot"}


async def test_model_reply_is_forced_into_peer_voice(client, student, course_id, fake_claude):
    def respond(spec, prompt, output):
        if output is Analysis:
            return Analysis(
                verdict="partly_sound",
                claims=[
                    Claim(
                        student_claim="final vertices cannot improve",
                        status="correct",
                        reason="slide",
                        source_refs=["S1"],
                    ),
                    Claim(student_claim="it is greedy", status="correct", reason="invented", source_refs=["S9"]),
                    Claim(student_claim="wrong distances", status="correct", reason="slide", source_refs=["[S1]"]),
                ],
                reasoning_links=[],
                missing_essentials=["negative edges"],
                highest_priority="negative edges",
                suggested_move="probe",
                confidence="high",
            )
        if output is PalReply:
            return PalReply(
                spoken_reply="Great job! **Nice** 🎉\n- Why does a negative edge break it? And what about cycles? "
                "Also, is it greedy?"
            )
        return None

    calls = fake_claude(respond)
    await start(client, student, course_id, "pal-voice")
    msg = await say(client, student, course_id, "pal-voice", "Final vertices can never improve again in Dijkstra.")
    reply = msg["content"]
    assert msg["meta"]["question_count"] == 1 and reply.endswith("?")
    assert "Great job" not in reply and "*" not in reply and "🎉" not in reply and "\n" not in reply
    assert {c["agent"] for c in calls} == {"study_pal_analyst", "chatbot"}
    ledger = {c["student_claim"]: c["status"] for c in (await last_meta("pal-voice"))["ledger"]}
    assert ledger == {
        "final vertices cannot improve": "correct",
        "it is greedy": "uncertain",  # S9 was never read
        "wrong distances": "correct",  # "[S1]" is normalised
    }


async def test_summary_is_truthful_and_feeds_the_private_focus(client, course_id, fake_claude):
    headers = await login(client, "chris")
    misconception = Claim(
        student_claim="Dijkstra handles negative edges if you run it twice",
        status="unsound",
        reason="Final vertices are never revisited, so a second run does not help",
        source_refs=["S1"],
    )

    def respond(spec, prompt, output):
        if output is Analysis:
            return Analysis(
                verdict="misconception",
                claims=[
                    Claim(
                        student_claim="a final vertex is never improved",
                        status="correct",
                        reason="slide",
                        source_refs=["S1"],
                    ),
                    misconception,
                ],
                reasoning_links=[],
                missing_essentials=["why a negative edge yields a shorter path later"],
                highest_priority="running it twice",
                suggested_move="repair_1",
                confidence="high",
            )
        if output is PalReply:
            return PalReply(spoken_reply="Hm, I lose you at running it twice. Why would that change anything?")
        return None

    fake_claude(respond)
    await start(client, headers, course_id, "pal-summary")
    await say(client, headers, course_id, "pal-summary", "A final vertex is never improved again, Dijkstra assumes.")
    await say(
        client, headers, course_id, "pal-summary", "With negative edges you just run Dijkstra twice, then it works."
    )
    done = await end(client, headers, course_id, "pal-summary")
    summary = done["meta"]["summary"]
    assert done["meta"]["state"] == "ended" and done["mode"] == "study_pal"
    assert summary["key_epiphanies"] == ["a final vertex is never improved"]  # only demonstrated claims
    gaps = [g["text"] for g in summary["remaining_gaps"]]
    assert "why a negative edge yields a shorter path later" in gaps and misconception.reason in gaps
    assert summary["reflection_question"].count("?") == 1 and summary["summary_confidence"] == "grounded"
    assert summary["course_sources"][0]["label"].startswith("Slide")
    assert (await end(client, headers, course_id, "pal-summary"))["id"] == done["id"]  # idempotent
    async with SessionLocal() as db:
        problem = await db.scalar(
            select(StudentProblem).where(
                StudentProblem.kind == "misconception", StudentProblem.description.like("Study Pal:%")
            )
        )
        assert problem is not None and "twice" not in problem.evidence[0]["text"]  # no raw student text stored


async def test_sessions_are_private(client, student, student2, course_id):
    await start(client, student, course_id, "pal-private")
    await say(client, student, course_id, "pal-private", DIJKSTRA)
    other = (await client.get(f"/api/courses/{course_id}/tutor/history?session=pal-private", headers=student2)).json()
    assert other == []
    res = await client.post(
        f"/api/courses/{course_id}/tutor/study-pal/end", headers=student2, json={"session": "pal-private"}
    )
    assert res.status_code == 409
    theirs = (await client.get(f"/api/courses/{course_id}/tutor/sessions", headers=student2)).json()
    assert "pal-private" not in json.dumps(theirs)


async def test_stop_request_and_ended_session(client, student, course_id):
    await start(client, student, course_id, "pal-stop")
    msg = await say(client, student, course_id, "pal-stop", "stop")
    assert msg["meta"]["state"] == "wrap_up" and msg["meta"]["question_count"] == 0
    summary = (await end(client, student, course_id, "pal-stop"))["meta"]["summary"]
    assert summary["key_epiphanies"] == [] and summary["summary_confidence"] == "uncertain"
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask",
        headers=student,
        json={"question": "more", "session": "pal-stop", "mode": "study_pal"},
    )
    assert res.status_code == 409


async def test_study_pal_does_not_take_files(client, student, course_id):
    await start(client, student, course_id, "pal-files")
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask-files",
        headers=student,
        data={"question": "My explanation", "session": "pal-files", "mode": "study_pal"},
        files={"files": ("x.png", b"\x89PNG\r\n\x1a\n" + b"0" * 100, "image/png")},
    )
    assert res.status_code == 400


async def test_homework_guardrail_keeps_to_ideas():
    ctx = RunContext(db=None, course=None, data={"homework": True, "fallback_question": "What is the idea?"})
    out = await study_pal._no_homework_result(ctx, PalReply(spoken_reply="So the result is 42. Why does it hold?"))
    assert out.output.spoken_reply == "Why does it hold?"
