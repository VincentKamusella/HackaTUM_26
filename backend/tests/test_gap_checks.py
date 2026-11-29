"""Delia's check questions: a suspected gap is tested before it is filed (services/gap_checks.py).

Offline here (no model): the detector needs an explicit statement of confusion plus a matching map node, and the
check question is the node's own. The model path is covered with scripted model output at the end.
"""

import json

from sqlalchemy import select

from app.database.connection import SessionLocal
from app.models import ConceptNode, ConceptState, StudentProblem, User
from app.services import gap_checks, llm, map_notes
from tests.conftest import login

STUCK = "I don't understand the pseudo-polynomial running time of knapsack"


async def ask(client, headers, cid, question, session):
    res = await client.post(
        f"/api/courses/{cid}/tutor/ask", headers=headers, json={"question": question, "session": session}
    )
    assert res.status_code == 200, res.text
    return res.json()


async def state(user: str, title: str) -> tuple[str | None, list[str]]:
    """The student's map state on a node and the statuses of their problems on knapsack."""
    async with SessionLocal() as db:
        uid = await db.scalar(select(User.id).where(User.username == user))
        node = await db.scalar(select(ConceptNode).where(ConceptNode.title == title))
        row = await db.scalar(select(ConceptState).where(ConceptState.user_id == uid, ConceptState.node_id == node.id))
        problems = (
            await db.scalars(
                select(StudentProblem.status).where(
                    StudentProblem.user_id == uid, StudentProblem.topic.ilike("%knapsack%")
                )
            )
        ).all()
        return (row.state if row else None), list(problems)


async def reset(user: str):
    async with SessionLocal() as db:
        uid = await db.scalar(select(User.id).where(User.username == user))
        for model in (ConceptState, StudentProblem):
            for row in (await db.scalars(select(model).where(model.user_id == uid))).all():
                await db.delete(row)
        await db.commit()


async def test_a_plain_question_asks_nothing_and_stores_nothing(client, course_id):
    await reset("chris")
    chris = await login(client, "chris")
    reply = await ask(client, chris, course_id, "Why is the knapsack DP only pseudo-polynomial?", "gc-plain")
    assert "gap_check" not in reply["meta"] and "map_note" not in reply["meta"]
    assert await state("chris", "Pseudo-polynomial running time") == (None, [])


async def test_confusion_gets_a_check_and_a_wrong_answer_files_the_gap(client, course_id):
    await reset("chris")
    chris = await login(client, "chris")
    reply = await ask(client, chris, course_id, STUCK, "gc-wrong")
    check = reply["meta"]["gap_check"]
    # Delia offers the check first; nothing is asked until the student says yes
    assert check["status"] == "offered" and check["question"].startswith("W needs how many bits")
    url = f"/api/courses/{course_id}/tutor/messages/{reply['id']}/gap-check"
    assert (await client.post(url, headers=chris, json={"action": "accept"})).json()["status"] == "asked"
    assert "answer" not in check and "note" not in check  # the model answer never reaches the client
    # only a private candidate so far: not on the map, not in the student's problems, not for staff
    assert await state("chris", "Pseudo-polynomial running time") == (None, ["candidate"])
    assert (await client.get(f"/api/courses/{course_id}/me/problems", headers=chris)).json() == []

    feedback = await ask(client, chris, course_id, "it is polynomial in n and W so it is fine", "gc-wrong")
    assert feedback["meta"]["check_feedback"]["verdict"] == "wrong" and feedback["meta"]["check_of"] == reply["id"]
    assert feedback["content"].startswith("Not quite.") and "log W bits" in feedback["content"]
    note = feedback["meta"]["map_note"]
    assert note["status"] == "confirmed" and note["title"] == "Pseudo-polynomial running time"
    assert await state("chris", "Pseudo-polynomial running time") == ("gap", ["open"])
    history = (await client.get(f"/api/courses/{course_id}/tutor/history?session=gc-wrong", headers=chris)).json()
    assert history[1]["meta"]["gap_check"]["status"] == "failed"
    assert "log W bits, so" not in json.dumps(history[1]["meta"])  # still no model answer in the history


async def test_a_correct_answer_drops_the_suspicion(client, course_id):
    await reset("chris")
    chris = await login(client, "chris")
    reply = await ask(client, chris, course_id, STUCK, "gc-right")
    url = f"/api/courses/{course_id}/tutor/messages/{reply['id']}/gap-check"
    await client.post(url, headers=chris, json={"action": "accept"})  # yes, test me
    feedback = await ask(
        client, chris, course_id, "W needs about log W bits, so n*W is exponential in the input length", "gc-right"
    )
    assert feedback["meta"]["check_feedback"]["verdict"] == "correct" and "map_note" not in feedback["meta"]
    assert await state("chris", "Pseudo-polynomial running time") == (None, ["resolved"])


async def test_a_new_question_instead_of_an_answer_goes_to_the_tutor(client, course_id):
    await reset("chris")
    chris = await login(client, "chris")
    reply = await ask(client, chris, course_id, STUCK, "gc-new")
    other = await ask(
        client, chris, course_id, "By the way, how does Dijkstra choose the next vertex to finalise?", "gc-new"
    )
    assert "check_feedback" not in other["meta"] and other["meta"]["covered"]  # a normal tutor answer
    first = (await client.get(f"/api/courses/{course_id}/tutor/messages/{reply['id']}", headers=chris)).json()
    assert first["meta"]["gap_check"]["status"] == "offered"  # an offer the student passed by: never graded
    assert await state("chris", "Pseudo-polynomial running time") == (None, ["candidate"])  # still private


async def test_skip_keeps_it_private_and_a_second_signal_confirms(client, course_id):
    await reset("chris")
    chris = await login(client, "chris")
    reply = await ask(client, chris, course_id, STUCK, "gc-skip")
    url = f"/api/courses/{course_id}/tutor/messages/{reply['id']}/gap-check"
    assert (await client.post(url, headers=chris, json={"action": "skip"})).json()["status"] == "skipped"
    assert await state("chris", "Pseudo-polynomial running time") == (None, ["candidate"])
    # the same confusion again (here a few turns later): the second signal files it without another question
    again = await ask(
        client, chris, course_id, "I still don't understand the pseudo-polynomial running time", "gc-skip"
    )
    assert "gap_check" not in again["meta"] and again["meta"]["map_note"]["status"] == "confirmed"
    assert await state("chris", "Pseudo-polynomial running time") == ("gap", ["open"])


async def test_model_path_grades_and_writes_feedback(client, course_id, monkeypatch):
    """With a model: the detector's own check question is used when the node has none, and the model grades."""
    await reset("ben")
    ben = await login(client, "ben")
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(gap_checks.llm, "enabled", lambda: True)

    async def detect(db, course, question, answer, history):
        return map_notes.Placement(
            signal="wrong_claim",
            is_gap=True,
            kind="misconception",
            statement="You assume a second run helps.",
            node_key="relaxation",
            confidence=0.9,
            check_question="A→B costs 2, A→C 3, C→B −2. B is final at 2. What does a second Dijkstra run change?",
            check_answer="Nothing: B stays final at 2, so the cheaper path via C (1) is never used.",
        )

    async def structured(system, prompt, schema, **kw):
        assert schema is gap_checks.CheckGrade and "MODEL ANSWER: Nothing: B stays final" in prompt
        return gap_checks.CheckGrade(is_answer=True, verdict="partly", feedback="Close. What happens to B's label?")

    monkeypatch.setattr(map_notes, "detect", detect)
    monkeypatch.setattr(gap_checks.llm, "structured", structured)
    async with SessionLocal() as db:  # what the background job does after an answer
        from app.models import Course, TutorMessage

        course = await db.get(Course, course_id)
        uid = await db.scalar(select(User.id).where(User.username == "ben"))
        msg = TutorMessage(
            course_id=course_id,
            user_id=uid,
            session="gc-model",
            role="assistant",
            content="…",
            meta={"topic": "Why no negative edges with Dijkstra?"},
        )
        db.add(msg)
        await db.flush()
        result = await gap_checks.triage(db, course, uid, msg, "Running Dijkstra twice fixes negative edges", [])
        await gap_checks.accept(msg)  # the student says yes to Delia's offer
        await db.commit()
    assert result["check"]["question"].startswith("A→B costs 2") and result["check"]["status"] == "offered"
    feedback = await ask(client, ben, course_id, "B gets updated to 1", "gc-model")
    assert feedback["meta"]["check_feedback"]["verdict"] == "partly" and feedback["content"].startswith("Close.")
    assert "map_note" not in feedback["meta"]  # partly: still private, no gap filed


async def test_a_wrong_claim_gets_the_claim_specific_question(course_id, monkeypatch):
    """On a node with a stored check question: a wrong claim is tested on that very belief, confusion with the
    map's own question."""
    from app.models import Course, TutorMessage

    await reset("ben")
    contrast = "W = 1024 needs 11 bits. If W doubles to 2048, how do the table size and the input length change?"
    for signal, expected in (("wrong_claim", contrast), ("stated_confusion", "W needs how many bits")):

        async def detect(db, course, question, answer, history, signal=signal):
            return map_notes.Placement(
                signal=signal,
                is_gap=True,
                kind="misconception",
                statement="…",
                node_key="pseudo_polynomial",
                confidence=0.9,
                check_question=contrast,
                check_answer="Table doubles, input grows by one bit.",
            )

        monkeypatch.setattr(map_notes, "detect", detect)
        async with SessionLocal() as db:
            course = await db.get(Course, course_id)
            uid = await db.scalar(select(User.id).where(User.username == "ben"))
            msg = TutorMessage(
                course_id=course_id,
                user_id=uid,
                session=f"gc-choice-{signal}",
                role="assistant",
                content="…",
                meta={"topic": f"Knapsack ({signal})"},
            )
            db.add(msg)
            await db.flush()
            result = await gap_checks.triage(db, course, uid, msg, "Pseudo-polynomial is basically polynomial", [])
            await db.rollback()
        assert result["check"]["question"].startswith(expected), signal


async def test_only_a_confident_suspicion_gets_an_offer_and_a_lost_student_is_filed_at_once(course_id, monkeypatch):
    """A weak suspicion stays a silent candidate; "I understand nothing here" needs no test: it is filed directly."""
    from app.models import Course, TutorMessage, User

    await reset("ben")
    placement = map_notes.Placement(
        signal="stated_confusion",
        is_gap=True,
        statement="You are unsure about the pseudo-polynomial running time.",
        node_key="pseudo_polynomial",
        confidence=0.65,
        check_question="How many bits does W need?",
        check_answer="About log W bits.",
    )

    async def detect(db, course, question, answer, history):
        return placement

    monkeypatch.setattr(map_notes, "detect", detect)

    async def triage(session: str) -> tuple[dict, dict]:
        async with SessionLocal() as db:
            course = await db.get(Course, course_id)
            uid = await db.scalar(select(User.id).where(User.username == "ben"))
            msg = TutorMessage(
                course_id=course_id, user_id=uid, session=session, role="assistant", content="…",
                meta={"topic": "Knapsack: running time"},
            )
            db.add(msg)
            await db.flush()
            result = await gap_checks.triage(db, course, uid, msg, "hm, the running time", [])
            await db.commit()
            return result, dict(msg.meta)

    result, meta = await triage("gc-weak")
    assert result == {"check": None} and "gap_check" not in meta and "map_note" not in meta  # too unsure to ask
    assert await state("ben", "Pseudo-polynomial running time") == (None, ["candidate"])

    await reset("ben")
    placement = placement.model_copy(update={"confidence": 0.9, "lost": True})
    result, meta = await triage("gc-lost")
    assert "gap_check" not in meta and meta["map_note"]["status"] == "confirmed" and meta["map_note"]["direct"]
    assert await state("ben", "Pseudo-polynomial running time") == ("gap", ["open"])
