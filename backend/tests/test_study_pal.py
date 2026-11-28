"""Study Pal (chatbot_harness.md A6, B3-B5): peer turns, the repair ladder, guardrails, summary and privacy."""

import json

from sqlalchemy import select

from app.agents import study_pal
from app.agents.harness import RunContext
from app.agents.study_pal import Analysis, Claim, PalReply
from app.database.connection import SessionLocal
from app.models import StudentProblem, TutorMessage
from tests.conftest import login

PRIVATE_KEYS = ("ledger", "analysis", "verdict", "claims", "setup", "misconceptions", "run_id")


async def start(client, headers, course_id, topic="Dijkstra", **extra):
    res = await client.post(
        f"/api/courses/{course_id}/study-pal", headers=headers, json={"topic": topic, "depth": "solid", **extra}
    )
    assert res.status_code == 201, res.text
    return res.json()


async def say(client, headers, course_id, session, text):
    res = await client.post(f"/api/courses/{course_id}/study-pal/{session}", headers=headers, json={"text": text})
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


def assert_public(turn: dict):
    body = json.dumps(turn)
    assert not any(f'"{k}"' in body for k in PRIVATE_KEYS), body
    assert set(turn) >= {"session_id", "state", "spoken_reply", "question_count", "source_hint", "private_progress"}


DIJKSTRA = (
    "Dijkstra assumes that a vertex which is already final cannot be improved any more. But a negative edge "
    "can later yield a shorter path to a final vertex, so then Dijkstra returns wrong distances."
)


async def test_start_invites_one_explanation(client, student, course_id):
    turn = await start(client, student, course_id)
    assert turn["state"] == "listen" and turn["question_count"] == 1
    assert turn["spoken_reply"].startswith("Explain it to me like I've never seen it")
    assert turn["sources"] and turn["sources"][0]["label"].startswith("Slide")
    assert_public(turn)


async def test_unknown_topic_is_honest_and_does_not_teach(client, student, course_id):
    turn = await start(client, student, course_id, topic="Quantum chromodynamics")
    assert turn["state"] == "ended" and "can't find" in turn["spoken_reply"]
    res = await client.post(
        f"/api/courses/{course_id}/study-pal/{turn['session_id']}",
        headers=student,
        json={"text": "Quarks carry colour charge."},
    )
    assert res.status_code == 409


async def test_sound_explanation_gets_one_extension_question(client, student, course_id):
    s = (await start(client, student, course_id))["session_id"]
    turn = await say(client, student, course_id, s, DIJKSTRA)
    assert turn["state"] == "probe" and turn["question_count"] == 1
    assert "Where else would the same idea show up?" in turn["spoken_reply"]
    assert not any(w in turn["spoken_reply"].lower() for w in ("great job", "perfect", "well done"))
    assert_public(turn)
    meta = await last_meta(s)
    assert meta["verdict"] == "sound" and meta["move"] == "extend" and meta["repair_level"] == 0


async def test_stuck_student_climbs_the_ladder_then_gets_the_slide(client, student, course_id):
    s = (await start(client, student, course_id))["session_id"]
    moves = []
    for _ in range(5):
        turn = await say(client, student, course_id, s, "I don't know, honestly.")
        moves.append((await last_meta(s))["move"])
        assert turn["question_count"] <= 1
    assert moves == ["repair_1", "repair_2", "repair_3", "repair_4", "refer_to_material"]
    assert turn["question_count"] == 0 and turn["source_hint"]["label"].startswith("Slide")
    # after help the student explains again, and a sound explanation resets the ladder
    await say(client, student, course_id, s, DIJKSTRA)
    assert (await last_meta(s))["repair_level"] == 0


async def test_replies_in_the_students_language(client, student, course_id):
    s = (await start(client, student, course_id))["session_id"]
    turn = await say(client, student, course_id, s, "Ich weiß nicht, wie das mit den Kanten und der Reihenfolge ist.")
    assert "verliere ich dich" in turn["spoken_reply"]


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
        return PalReply(
            spoken_reply="Great job! **Nice** 🎉\n- Why does a negative edge break it? And what about "
            "cycles? Also, is it greedy?"
        )

    calls = fake_claude(respond)
    s = (await start(client, student, course_id))["session_id"]
    turn = await say(client, student, course_id, s, "Final vertices can never improve again in Dijkstra, I think.")
    reply = turn["spoken_reply"]
    assert turn["question_count"] == 1 and reply.endswith("?")
    assert "Great job" not in reply and "*" not in reply and "🎉" not in reply and "\n" not in reply
    assert {c["agent"] for c in calls} == {"study_pal_analyst", "study_pal"}
    ledger = {c["student_claim"]: c["status"] for c in (await last_meta(s))["ledger"]}
    assert ledger == {
        "final vertices cannot improve": "correct",
        "it is greedy": "uncertain",  # S9 was never read
        "wrong distances": "correct",
    }  # "[S1]" is normalised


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
        return PalReply(spoken_reply="Hm, I lose you at running it twice. Why would that change anything?")

    fake_claude(respond)
    s = (await start(client, headers, course_id))["session_id"]
    await say(client, headers, course_id, s, "A final vertex is never improved again, that is what Dijkstra assumes.")
    await say(client, headers, course_id, s, "With negative edges you just run Dijkstra twice and then it is fine.")
    res = await client.post(f"/api/courses/{course_id}/study-pal/{s}/end", headers=headers)
    summary = res.json()
    assert summary["key_epiphanies"] == ["a final vertex is never improved"]  # only demonstrated claims
    gaps = [g["text"] for g in summary["remaining_gaps"]]
    assert "why a negative edge yields a shorter path later" in gaps and misconception.reason in gaps
    assert summary["reflection_question"].count("?") == 1 and summary["summary_confidence"] == "grounded"
    assert summary["course_sources"][0]["label"].startswith("Slide")
    assert (await client.post(f"/api/courses/{course_id}/study-pal/{s}/end", headers=headers)).json() == summary
    async with SessionLocal() as db:
        problem = await db.scalar(
            select(StudentProblem).where(
                StudentProblem.kind == "misconception", StudentProblem.description.like("Study Pal:%")
            )
        )
        assert problem is not None and "twice" not in problem.evidence[0]["text"]  # no raw student text stored


async def test_sessions_are_private_and_separate_from_tutor_chats(client, student, student2, course_id):
    s = (await start(client, student, course_id))["session_id"]
    await say(client, student, course_id, s, DIJKSTRA)
    for method, path in (("get", ""), ("post", "/end")):
        res = await getattr(client, method)(f"/api/courses/{course_id}/study-pal/{s}{path}", headers=student2)
        assert res.status_code == 404
    chats = (await client.get(f"/api/courses/{course_id}/tutor/sessions", headers=student)).json()
    assert s not in json.dumps(chats)
    own = (await client.get(f"/api/courses/{course_id}/study-pal/{s}", headers=student)).json()
    assert [t["role"] for t in own["transcript"]] == ["study_pal", "student", "study_pal"]
    assert_public(own | {"spoken_reply": "", "question_count": 0, "source_hint": None, "private_progress": {}})


async def test_stop_request_and_ended_session(client, student, course_id):
    s = (await start(client, student, course_id))["session_id"]
    turn = await say(client, student, course_id, s, "stop")
    assert turn["state"] == "wrap_up" and turn["question_count"] == 0
    summary = (await client.post(f"/api/courses/{course_id}/study-pal/{s}/end", headers=student)).json()
    assert summary["key_epiphanies"] == [] and summary["summary_confidence"] == "uncertain"
    res = await client.post(f"/api/courses/{course_id}/study-pal/{s}", headers=student, json={"text": "more"})
    assert res.status_code == 409


async def test_homework_guardrail_keeps_to_ideas():
    ctx = RunContext(db=None, course=None, data={"homework": True, "fallback_question": "What is the idea?"})
    out = await study_pal._no_homework_result(ctx, PalReply(spoken_reply="So the result is 42. Why does it hold?"))
    assert out.output.spoken_reply == "Why does it hold?"
