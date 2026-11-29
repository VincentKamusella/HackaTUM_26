"""Adaptation over time: the tutor reads the student's knowledge map for every answer and explains accordingly."""

import pytest
from sqlalchemy import delete, select

from app.agents.tutor import Adapted, TutorAnswer
from app.database.connection import SessionLocal
from app.models import ConceptState, User
from app.services import learner_profile


@pytest.fixture
async def empty_map(client, student2, course_id):
    """ben starts with a grey map; his real states come back afterwards so other tests are not affected."""
    async with SessionLocal() as db:
        user_id = await db.scalar(select(User.id).where(User.username == "ben"))
        rows = (await db.scalars(select(ConceptState).where(ConceptState.user_id == user_id))).all()
        saved = [
            {c.name: getattr(r, c.name) for c in ConceptState.__table__.columns if c.name != "id"} for r in rows
        ]
    await client.post(f"/api/courses/{course_id}/concept-map/reset", headers=student2)
    yield user_id
    async with SessionLocal() as db:
        await db.execute(delete(ConceptState).where(ConceptState.user_id == user_id))
        db.add_all(ConceptState(**row) for row in saved)
        await db.commit()


async def the_map(client, headers, course_id) -> dict:
    return (await client.get(f"/api/courses/{course_id}/concept-map", headers=headers)).json()


async def ask(client, headers, course_id, question, session):
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask", headers=headers, json={"question": question, "session": session}
    )
    assert res.status_code == 200, res.text
    return res.json()


async def test_self_assessment_fills_an_empty_map(client, student2, course_id, empty_map):
    data = await the_map(client, student2, course_id)
    assert all(n["state"] == "unknown" and not n["self_rating"] for n in data["nodes"])  # the trigger for the start
    kids: dict[int, list[int]] = {}
    for p, c in data["edges"]:
        kids.setdefault(p, []).append(c)
    topic = next(n for n in data["nodes"] if n["kind"] == "topic" and kids.get(n["id"]))
    child = kids[topic["id"]][0]
    other = next(n for n in data["nodes"] if n["kind"] == "topic" and n["id"] != topic["id"])
    res = await client.post(
        f"/api/courses/{course_id}/concept-map/self-assessment",
        headers=student2,
        json={
            "ratings": [
                {"node_id": child, "rating": "partly"},  # the specific rating wins over the topic's "Got it"
                {"node_id": topic["id"], "rating": "got_it"},
                {"node_id": other["id"], "rating": "not_yet"},
                {"node_id": 999999, "rating": "got_it"},  # not on this map: ignored
            ]
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["saved"] == 3 and res.json()["cannot_yet"] == 1
    after = {n["id"]: n for n in (await the_map(client, student2, course_id))["nodes"]}
    assert after[topic["id"]]["self_rating"] == "got_it"
    assert after[child]["self_rating"] == "partly" and after[child]["state"] == "partly"
    assert after[other["id"]]["state"] == "gap"


async def test_own_words_become_a_proposal_without_saving(client, student2, course_id, empty_map):
    data = await the_map(client, student2, course_id)
    a, b = [n for n in data["nodes"] if n["kind"] == "concept"][:2]
    res = await client.post(
        f"/api/courses/{course_id}/concept-map/self-assessment/draft",
        headers=student2,
        json={"text": f"I can do {a['title']}. I have no idea about {b['title']}."},
    )
    assert res.status_code == 200, res.text
    items = {i["node_id"]: i["rating"] for i in res.json()["items"]}
    assert items[a["id"]] == "got_it" and items[b["id"]] == "not_yet"
    after = await the_map(client, student2, course_id)
    assert all(not n["self_rating"] for n in after["nodes"])  # a proposal only


async def test_the_same_question_is_answered_differently_per_learner_state(
    client, student2, course_id, empty_map, fake_claude
):
    """The comparison the adaptation rests on: one question, three states of the same node, three prompts."""
    data = await the_map(client, student2, course_id)
    node = next(n for n in data["nodes"] if n["kind"] == "concept")
    title = node["title"]
    reply = TutorAnswer(
        covered=True,
        answer="An answer [S1]",
        used_sources=["S1"],
        adapted=[Adapted(node=title, how="shaped by its state"), Adapted(node="Not on the map", how="made up")],
    )
    calls = fake_claude(lambda spec, prompt, output: reply if spec.name == "chatbot" else None)
    question = f"Can you explain {title}?"

    msg = await ask(client, student2, course_id, question, "adapt-new")
    assert "LEARNER STATE" not in calls[-1]["prompt"] and "LEARNER STATE" not in calls[-1]["system"]
    assert not msg["meta"].get("adapted")  # nothing rated: nothing to adapt to, the model's claim is dropped

    await client.post(f"/api/concepts/{node['id']}/rate", headers=student2, json={"rating": "not_yet"})
    msg = await ask(client, student2, course_id, question, "adapt-gap")
    prompt = calls[-1]["prompt"]
    block = prompt[prompt.index("LEARNER STATE") :]
    assert "CANNOT YET" in block and title in block and "CAN DO (" not in block
    assert "explain these from the ground up" in block and "from the ground up" in calls[-1]["system"]
    assert msg["meta"]["adapted"] == [
        {"node_id": node["id"], "title": title, "state": "gap", "how": "shaped by its state"}
    ]  # the made-up node is gone, the state comes from the map
    assert msg["meta"]["learner_level"] == "beginner"

    # the map changed, so the very next answer is built differently
    await client.post(f"/api/concepts/{node['id']}/rate", headers=student2, json={"rating": "got_it"})
    msg = await ask(client, student2, course_id, question, "adapt-known")
    prompt = calls[-1]["prompt"]
    block = prompt[prompt.index("LEARNER STATE") :]
    assert "CAN DO (start from these, do not re-explain them)" in block and "CANNOT YET" not in block
    assert msg["meta"]["adapted"][0]["state"] == "mastered"


async def test_feedback_changes_the_default_explanation(client, student2, course_id, empty_map, fake_claude):
    reply = TutorAnswer(covered=True, answer="An answer [S1]", used_sources=["S1"])
    calls = fake_claude(lambda spec, prompt, output: reply if spec.name == "chatbot" else None)
    for _ in range(2):  # the student asks for the simpler version twice
        res = await client.post(
            f"/api/courses/{course_id}/tutor/ask",
            headers=student2,
            json={"question": "What is a heap?", "session": "adapt-feedback", "style": "simple"},
        )
        assert res.status_code == 200, res.text
    msg = await ask(client, student2, course_id, "And what is quicksort?", "adapt-feedback")
    assert "repeatedly asked for simpler explanations" in calls[-1]["prompt"]
    await client.patch(
        f"/api/courses/{course_id}/tutor/messages/{msg['id']}/feedback", headers=student2, json={"value": "down"}
    )
    await ask(client, student2, course_id, "Explain quicksort again", "adapt-feedback")
    assert "marked your last answer as not helpful" in calls[-1]["prompt"]


async def test_without_a_model_a_gap_shortens_the_answer(client, student2, course_id, empty_map):
    data = await the_map(client, student2, course_id)
    question = "How does Dijkstra find shortest paths?"
    before = await ask(client, student2, course_id, question, "adapt-offline-a")
    async with SessionLocal() as db:
        profile = await learner_profile.load(db, course_id, empty_map, feedback=False)
        assert profile.level == "new" and learner_profile.render(profile) == ""
    node = next(n for n in data["nodes"] if "dijkstra" in n["title"].lower() or "shortest" in n["title"].lower())
    await client.post(f"/api/concepts/{node['id']}/rate", headers=student2, json={"rating": "not_yet"})
    after = await ask(client, student2, course_id, question, "adapt-offline-b")
    assert after["meta"]["adapted"][0]["node_id"] == node["id"]
    assert len(after["content"]) < len(before["content"])  # the simple form: one slide, fewer lines
