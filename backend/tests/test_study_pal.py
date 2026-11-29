"""The one chatbot in Study Pal mode (chatbot_harness.md A6, B3-B5): same chats and API as Tutor mode,
peer turns, the repair ladder, guardrails, summary and privacy."""

import json

from sqlalchemy import delete, select

from app.agents import chatbot, study_pal
from app.agents.harness import RunContext
from app.agents.study_pal import Analysis, Claim, PalReply
from app.database.connection import SessionLocal
from app.models import AgentRun, ConceptNode, ConceptState, Course, StudentProblem, TutorMessage, User
from app.services import gap_checks, map_notes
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
                    Claim(student_claim="it is greedy", status="correct", reason="invented", source_refs=["S999"]),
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
        "it is greedy": "uncertain",  # S999 is no page of the course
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


# --- spoken Study Pal: the realtime voice model phrases the move, the analysis and the record stay here ---------


async def test_voice_turn_runs_the_check_and_stores_what_was_said(client, student, student2, course_id):
    await start(client, student, course_id, "pal-voice")
    base = f"/api/courses/{course_id}/tutor/study-pal/voice"
    res = await client.post(f"{base}/turn", headers=student, json={"session": "pal-voice", "text": DIJKSTRA})
    assert res.status_code == 200, res.text
    turn = res.json()
    assert turn["guide"]["move"] == "extend" and turn["guide"]["how"] and turn["state"] == "probe"
    assert set(turn) == {"message_id", "question_id", "state", "guide"}  # no verdict, no ledger

    said = "Okay, that makes sense to me. What happens if only one edge is negative?"
    res = await client.post(f"{base}/said", headers=student, json={"message_id": turn["message_id"], "text": said})
    assert res.status_code == 200, res.text
    msg = res.json()
    assert msg["content"] == said and msg["meta"]["question_count"] == 1
    assert_public(msg)
    meta = await last_meta("pal-voice")
    assert meta["engine"] == "realtime" and meta["verdict"] == "sound"

    # another student cannot rewrite the turn; a turn needs a started round
    res = await client.post(f"{base}/said", headers=student2, json={"message_id": turn["message_id"], "text": "x"})
    assert res.status_code == 404
    res = await client.post(f"{base}/turn", headers=student, json={"session": "pal-voice-none", "text": "hello"})
    assert res.status_code == 409


async def test_voice_session_mints_a_secret_and_keeps_the_key_private(client, student, course_id, monkeypatch):
    from app.services import realtime

    base = f"/api/courses/{course_id}/tutor/study-pal/voice"
    assert (await client.post(f"{base}/session", headers=student, json={"session": "pal-mint"})).status_code == 409
    await start(client, student, course_id, "pal-mint")

    monkeypatch.setattr(realtime, "enabled", lambda: False)
    res = await client.post(f"{base}/session", headers=student, json={"session": "pal-mint"})
    assert res.status_code == 503 and "OPENAI_API_KEY" in res.json()["detail"]

    seen = {}

    async def fake_mint(*, instructions, tools, user_id):
        seen.update(instructions=instructions, tools=tools)
        return {"client_secret": "ek_test", "expires_at": 1, "model": "m", "sdp_url": realtime.SDP_URL}

    monkeypatch.setattr(realtime, "mint", fake_mint)
    res = await client.post(f"{base}/session", headers=student, json={"session": "pal-mint"})
    assert res.status_code == 200 and res.json()["client_secret"] == "ek_test"
    assert "TOPIC: Dijkstra" in seen["instructions"] and "check_explanation" in seen["instructions"]
    assert seen["tools"][0]["name"] == "check_explanation"


# --- free round: no topic up front, the talk is anchored in the course material as it goes -----------------------


async def test_free_round_follows_what_the_student_talks_about(client, student, course_id):
    msg = await start(client, student, course_id, "pal-free", topic="")
    assert msg["meta"]["state"] == "listen" and "Just start talking" in msg["content"] and msg["sources"] == []

    # not part of this course (offline: no analysis): the round stays open and goes through it anyway
    msg = await say(client, student, course_id, "pal-free", "Quarks carry colour charge and gluons bind them together.")
    assert "let's go through it" in msg["content"] and msg["meta"]["state"] == "listen"
    assert_public(msg)

    # now something from the course: the round anchors itself there and the normal check runs
    msg = await say(client, student, course_id, "pal-free", DIJKSTRA)
    assert msg["meta"]["state"] == "probe" and msg["meta"]["question_count"] == 1
    meta = await last_meta("pal-free")
    assert meta["verdict"] == "sound"
    async with SessionLocal() as db:
        first = (
            await db.scalars(
                select(TutorMessage)
                .where(TutorMessage.session == "pal-free", TutorMessage.role == "assistant")
                .order_by(TutorMessage.id)
            )
        ).first()
    setup = first.meta["setup"]
    assert setup["free"] and setup["hits"] and "Dijkstra" in setup["topic"]


async def test_free_voice_turn_off_course_gets_a_fixed_line(client, student, course_id):
    await start(client, student, course_id, "pal-free-voice", topic="")
    res = await client.post(
        f"/api/courses/{course_id}/tutor/study-pal/voice/turn",
        headers=student,
        json={"session": "pal-free-voice", "text": "Quarks carry colour charge and gluons bind them together."},
    )
    assert res.status_code == 200, res.text
    guide = res.json()["guide"]
    assert guide["move"] == "ask_for_course_topic" and "go through it" in guide["how"]


async def test_with_a_model_every_turn_is_answered_by_it_with_the_whole_course(client, student, course_id, fake_claude):
    """No keyword gate with a model: the analyst gets the whole course and decides; no canned line is repeated."""

    def model(spec, prompt, output):
        if spec.name == "study_pal_analyst":
            assert prompt.startswith("COURSE MATERIAL (the whole course):") and "Bellman-Ford" in prompt
            return Analysis(
                verdict="not_covered" if "Quarks" in prompt.split("NEWEST STUDENT TURN:")[1] else "unclear",
                claims=[],
                reasoning_links=[],
                missing_essentials=[],
                highest_priority="what the student wants to talk about",
                suggested_move="listen",
                confidence="medium",
            )
        if "MOVE: off_course" in prompt:
            return PalReply(spoken_reply="Hm, that one I can't find in our course. Which part do you mean?")
        return PalReply(spoken_reply="Okay, Dijkstra. How would you explain what it does?")

    calls = fake_claude(model)
    msg = await start(client, student, course_id, "pal-llm-free", topic="")
    assert msg["meta"]["state"] == "listen"
    one = await say(client, student, course_id, "pal-llm-free", "dijkstra")  # one word is enough, no gate
    assert one["content"] == "Okay, Dijkstra. How would you explain what it does?"
    two = await say(client, student, course_id, "pal-llm-free", "Quarks carry colour charge and gluons bind them.")
    assert "can't find in our course" in two["content"] and two["meta"]["state"] == "listen"
    assert [c["agent"] for c in calls] == ["study_pal_analyst", "chatbot"] * 2
    # a typed topic the search does not find starts the round anyway; the model judges it
    msg = await start(client, student, course_id, "pal-llm-topic", topic="Quantum chromodynamics")
    assert msg["meta"]["state"] == "listen"


# --- Study Pal feeds the knowledge map (gap_checks.pal_triage) -----------------------------------


async def _map_row(username: str, key: str, course_id: int):
    async with SessionLocal() as db:
        uid = await db.scalar(select(User.id).where(User.username == username))
        node = await db.scalar(select(ConceptNode).where(ConceptNode.course_id == course_id, ConceptNode.key == key))
        row = await db.scalar(select(ConceptState).where(ConceptState.user_id == uid, ConceptState.node_id == node.id))
        return uid, node, (row.state, list(row.evidence)) if row else None


async def _restore_map(username: str, key: str, course_id: int, before):
    """Leave the shared test database as it was: the node's state and the problems this test filed."""
    async with SessionLocal() as db:
        uid = await db.scalar(select(User.id).where(User.username == username))
        node = await db.scalar(select(ConceptNode).where(ConceptNode.course_id == course_id, ConceptNode.key == key))
        row = await db.scalar(select(ConceptState).where(ConceptState.user_id == uid, ConceptState.node_id == node.id))
        if row is not None and before is None:
            await db.delete(row)
        elif row is not None:
            row.state, row.evidence = before
        await db.execute(
            delete(StudentProblem).where(StudentProblem.user_id == uid, StudentProblem.topic == node.title)
        )
        await db.commit()


async def test_no_idea_is_filed_on_the_knowledge_map_at_once(client, student, course_id):
    """'I have no idea' in reply to Study Pal: the gap is on the map at once, the reply carries the note, and
    the next turn does not announce it again."""
    _, node, before = await _map_row("anna", "dijkstra", course_id)
    try:
        await start(client, student, course_id, "pal-map")
        reply = await say(client, student, course_id, "pal-map", "I have absolutely no idea how this works.")
        note = reply["meta"]["map_note"]
        assert note["status"] == "confirmed" and note["direct"] is True, note
        assert note["node_id"] == node.id and note["title"] == "Dijkstra's algorithm"
        assert "new_node" not in note
        assert_public(reply)
        _, _, now = await _map_row("anna", "dijkstra", course_id)
        assert now[0] == "gap" and now[1][-1]["source"] == "study pal"
        assert "no idea" in now[1][-1]["text"]

        again = await say(client, student, course_id, "pal-map", "I really don't know, no idea.")
        assert "map_note" not in again["meta"]
        # a sound explanation in another chat files nothing
        await start(client, student, course_id, "pal-map-sound")
        sound = await say(client, student, course_id, "pal-map-sound", DIJKSTRA)
        assert "map_note" not in sound["meta"]
    finally:
        await _restore_map("anna", "dijkstra", course_id, before)


async def test_spoken_no_idea_is_filed_and_the_voice_says_so(client, student, course_id):
    _, node, before = await _map_row("anna", "dijkstra", course_id)
    try:
        await start(client, student, course_id, "pal-map-voice")
        res = await client.post(
            f"/api/courses/{course_id}/tutor/study-pal/voice/turn",
            headers=student,
            json={"session": "pal-map-voice", "text": "I have hundred percent no idea of how this works."},
        )
        assert res.status_code == 200, res.text
        guide = res.json()["guide"]
        assert "Dijkstra's algorithm" in guide["say_first"] and "knowledge map" in guide["say_first"]
        meta = await last_meta("pal-map-voice")
        assert meta["map_note"]["status"] == "confirmed" and meta["map_note"]["source"] == "study pal"
        # what the page gets for the spoken turn carries the note, so the chat shows the card
        said = await client.post(
            f"/api/courses/{course_id}/tutor/study-pal/voice/said",
            headers=student,
            json={"message_id": res.json()["message_id"], "text": "Okay, no worries. What do you remember of it?"},
        )
        assert said.json()["meta"]["map_note"]["node_id"] == node.id
    finally:
        await _restore_map("anna", "dijkstra", course_id, before)


async def test_a_suspicion_is_only_a_note_until_the_student_confirms_it(client, student, course_id):
    """A shaky answer files nothing: the reply carries a pending note, and 'Yes, that's it' puts it on the map."""
    uid, node, before = await _map_row("anna", "relaxation", course_id)
    try:
        async with SessionLocal() as db:
            await db.execute(
                delete(StudentProblem).where(StudentProblem.user_id == uid, StudentProblem.topic == node.title)
            )
            course = await db.get(Course, course_id)
            msg = TutorMessage(
                course_id=course_id,
                user_id=uid,
                session="pal-map-soft",
                mode="study_pal",
                role="assistant",
                content="…",
            )
            db.add(msg)
            await db.flush()
            shaky = map_notes.Placement(
                signal="wrong_claim",
                is_gap=True,
                node_key="relaxation",
                confidence=0.5,
                statement="You may not be so sure about edge relaxation yet. I would look at it again.",
            )
            said = "I think you just add all the edges?"
            note = await gap_checks.pal_triage(
                db, course, uid, msg, said, shaky, asked="What does relaxing do?", stuck=False
            )
            await db.commit()
            message_id = msg.id
        assert note["status"] == "pending" and note["source"] == "study pal" and "direct" not in note
        _, _, now = await _map_row("anna", "relaxation", course_id)
        assert now == before  # nothing on the map yet

        res = await client.post(
            f"/api/courses/{course_id}/tutor/messages/{message_id}/map-note", headers=student, json={"verdict": "right"}
        )
        assert res.status_code == 200, res.text
        assert res.json()["status"] == "confirmed"
        _, _, now = await _map_row("anna", "relaxation", course_id)
        assert now[0] == "gap" and now[1][-1]["source"] == "study pal"
    finally:
        await _restore_map("anna", "relaxation", course_id, before)


# --- beyond the course material: the research agent's web lookup; everything spoken is in the chat --------------


async def test_not_in_the_course_is_looked_up_on_the_web_and_never_sent_away(
    client, student, course_id, fake_claude, monkeypatch
):
    """cp vs cv is not in the slides: the research agent looks it up, the analysis judges against it, the student
    sees the explanation with its sources, and Study Pal goes through it instead of asking for another topic."""
    from app.services import web_research

    looked_up = []

    async def lookup(course_id_, title, question, language="en"):
        looked_up.append(question)
        return {"summary": "For an ideal gas $c_p - c_v = R$: at constant pressure the gas also does work.",
                "sources": [{"title": "OpenStax", "url": "https://openstax.org/heat-capacity"}]}

    monkeypatch.setattr(web_research, "lookup", lookup)

    def model(spec, prompt, output):
        if spec.name == "study_pal_analyst":
            with_web = "REFERENCE FROM THE WEB" in prompt
            return Analysis(
                verdict="partly_sound" if with_web else "not_covered",
                claims=[],
                reasoning_links=[],
                missing_essentials=["why c_p is larger than c_v"],
                highest_priority="the difference between c_p and c_v",
                suggested_move="probe",
                confidence="medium",
            )
        assert "MOVE: off_course" not in prompt
        return PalReply(spoken_reply="Okay. Why would heating at constant pressure need more energy?")

    calls = fake_claude(model)
    await start(client, student, course_id, "pal-web", topic="")
    msg = await say(client, student, course_id, "pal-web", "I wanna talk about how c_v and c_p differ for a gas.")
    assert msg["content"].startswith("Okay. Why would heating")
    assert msg["meta"]["web"]["sources"][0]["url"] == "https://openstax.org/heat-capacity"
    assert "$c_p - c_v = R$" in msg["meta"]["web"]["summary"]
    assert looked_up and [c["agent"] for c in calls] == ["study_pal_analyst", "study_pal_analyst", "chatbot"]
    meta = await last_meta("pal-web")
    assert meta["move"] != "off_course" and meta["web_ref"]["summary"]

    # the next turn keeps the reference: judged against it at once, no second lookup
    calls.clear()
    await say(client, student, course_id, "pal-web", "At constant pressure the gas expands and does work on the outside.")
    assert len(looked_up) == 1 and [c["agent"] for c in calls] == ["study_pal_analyst", "chatbot"]


async def test_everything_spoken_is_stored_once_and_the_voice_follows_the_language(client, student, course_id):
    await start(client, student, course_id, "pal-notes")
    base = f"/api/courses/{course_id}/tutor/study-pal/voice"
    # a greeting the check never sees, and Study Pal's own reply to it
    hi = await client.post(f"{base}/note", headers=student, json={"session": "pal-notes", "role": "user", "text": "Hey, how's it going?"})
    assert hi.status_code == 200, hi.text
    reply = await client.post(
        f"{base}/note", headers=student, json={"session": "pal-notes", "role": "assistant", "text": "Good! What's on your mind?"}
    )
    assert reply.status_code == 200 and reply.json()["meta"]["voice_free"] is True
    # the explanation is stored when heard; the check reuses it instead of storing it twice
    heard = await client.post(f"{base}/note", headers=student, json={"session": "pal-notes", "role": "user", "text": DIJKSTRA})
    turn = await client.post(
        f"{base}/turn", headers=student, json={"session": "pal-notes", "text": DIJKSTRA, "question_id": heard.json()["id"]}
    )
    assert turn.status_code == 200, turn.text
    assert turn.json()["question_id"] == heard.json()["id"] and turn.json()["guide"]["language"] == "English"
    async with SessionLocal() as db:
        rows = (await db.scalars(select(TutorMessage).where(TutorMessage.session == "pal-notes").order_by(TutorMessage.id))).all()
    assert [m.content for m in rows if m.role == "user"] == ["Hey, how's it going?", DIJKSTRA]
    # free sentences carry no state: the round goes on as before
    assert (await last_meta("pal-notes"))["move"] == "extend"
    # German words, German voice
    de = "Der Algorithmus nimmt immer den Knoten mit der kleinsten Distanz, weil die Kanten nicht negativ sind und das so bleibt."
    turn = await client.post(f"{base}/turn", headers=student, json={"session": "pal-notes", "text": de})
    assert turn.json()["guide"]["language"] == "German"
