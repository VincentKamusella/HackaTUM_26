"""Everything plays together: the tutor chat files gaps on the map (existing node or a new proposed one), the
student confirms or rejects them, staff see class averages, and the lecturer builds and edits the base map."""

from sqlalchemy import select

from app.database.connection import SessionLocal
from app.models import ConceptNode, Course, TutorMessage, User
from app.services import map_notes
from tests.conftest import login


async def _thermo_id() -> int:
    async with SessionLocal() as db:
        return (await db.scalar(select(Course).where(Course.code == "MW0001"))).id


async def _map(client, headers, cid):
    data = (await client.get(f"/api/courses/{cid}/concept-map", headers=headers)).json()
    return data, {n["id"]: n for n in data["nodes"]}


async def _ask(client, headers, cid, question, session="map-notes"):
    res = await client.post(
        f"/api/courses/{cid}/tutor/ask", headers=headers, json={"question": question, "session": session}
    )
    assert res.status_code == 200, res.text
    return res.json()


async def test_plain_question_is_not_a_gap(client, course_id):
    chris = await login(client, "chris")
    reply = await _ask(client, chris, course_id, "How does Dijkstra's algorithm work?")
    assert "map_note" not in reply["meta"]


async def test_tutor_chat_files_a_gap_only_on_a_second_signal(client, course_id):
    """A node without a check question: the first confusion is a private candidate, the second one files it."""
    chris = await login(client, "chris")
    first = await _ask(client, chris, course_id, "I don't understand edge relaxation, I am stuck")
    assert "map_note" not in first["meta"] and "gap_check" not in first["meta"]  # no question to ask: just noted
    _, nodes = await _map(client, chris, course_id)
    relax = next(n for n in nodes.values() if n["title"] == "Edge relaxation")
    assert relax["state"] == "unknown"  # a suspicion changes nothing visible

    again = await _ask(client, chris, course_id, "Still confused about edge relaxation")
    note = again["meta"]["map_note"]
    assert note["status"] == "confirmed" and note["title"] == "Edge relaxation" and note["node_id"] == relax["id"]
    assert note["path"][-1]["id"] == note["node_id"] and len(note["path"]) >= 2
    _, nodes = await _map(client, chris, course_id)
    assert nodes[relax["id"]]["state"] == "gap"
    async with SessionLocal() as db:  # clean up for the other tests
        from app.models import ConceptState, StudentProblem

        for model in (ConceptState, StudentProblem):
            for row in (
                await db.scalars(
                    select(model).where(
                        model.user_id == (await db.scalar(select(User.id).where(User.username == "chris")))
                    )
                )
            ).all():
                await db.delete(row)
        await db.commit()


async def _place(username: str, cid: int, placement: map_notes.Placement, question: str) -> tuple[int, dict | None]:
    """What the background job does once the model answered: file the placement on a tutor reply."""
    async with SessionLocal() as db:
        user = await db.scalar(select(User).where(User.username == username))
        course = await db.get(Course, cid)
        msg = TutorMessage(course_id=cid, user_id=user.id, session="grow", role="assistant", content="…", meta={})
        db.add(msg)
        await db.flush()
        note = await map_notes.place(db, course, user.id, msg, placement, question)
        await db.commit()
        return msg.id, note


async def test_unknown_root_cause_grows_the_map_once_students_confirm(client, prof):
    cid = await _thermo_id()
    anna, ben, chris = await login(client, "anna"), await login(client, "ben"), await login(client, "chris")
    before, _ = await _map(client, anna, cid)
    staff_before, _ = await _map(client, prof, cid)
    parent = next(n for n in before["nodes"] if n["kind"] == "concept")
    fractions = map_notes.Placement(
        signal="wrong_claim",
        is_gap=True,
        statement="You multiplied the numerators but added the denominators.",
        new_node=map_notes.NewNode(
            title="Multiplying two fractions",
            description="a/b times c/d equals (a·c)/(b·d): numerators and denominators are multiplied separately.",
            parent=parent["key"],
            reason="Efficiencies and ratios are multiplied as fractions.",
            typical_mistake="Adds the denominators instead of multiplying them.",
        ),
        confidence=0.85,
    )
    msg_id, note = await _place("anna", cid, fractions, "Why is 1/2 times 3/4 not 3/6?")
    assert note["proposed"] and note["created"] and note["node_id"] is None
    assert note["title"] == "Multiplying two fractions" and note["path"][-1] == {"id": None, "title": note["title"]}

    # only a hypothesis so far: no node, nothing for staff to review
    _, anna_nodes = await _map(client, anna, cid)
    assert len(anna_nodes) == len(before["nodes"])
    staff, _ = await _map(client, prof, cid)
    assert staff["course"]["proposals"] == staff_before["course"]["proposals"]

    # anna confirms: the proposed node appears for her (as her gap), not for ben
    url = f"/api/courses/{cid}/tutor/messages/{msg_id}/map-note"
    note = (await client.post(url, headers=anna, json={"verdict": "right"})).json()
    assert note["status"] == "confirmed" and note["node_id"] and note["counted"]
    _, anna_nodes = await _map(client, anna, cid)
    assert anna_nodes[note["node_id"]]["state"] == "gap" and anna_nodes[note["node_id"]]["status"] == "proposed"
    _, ben_nodes = await _map(client, ben, cid)
    assert note["node_id"] not in ben_nodes

    # staff see it with the class numbers; nobody is named
    data, staff_nodes = await _map(client, prof, cid)
    n = staff_nodes[note["node_id"]]
    assert n["status"] == "proposed" and n["students_with_gap"] == 1 and n["evidence_count"] == 1
    assert data["course"]["students"] >= 3 and data["course"]["proposals"] >= 1
    assert 0 < n["gap_share"] <= 1 and staff_nodes[parent["id"]]["students_below"] >= 1
    detail = (await client.get(f"/api/concepts/{note['node_id']}", headers=prof)).json()
    assert detail["cohort"]["proposal"]["reason"]
    # one affected student: no example is shown (it could point to a person), only that some exist
    assert detail["cohort"]["examples"] == [] and detail["cohort"]["examples_hidden"] is True
    assert "anna" not in str(detail["cohort"]).lower()

    # ben's similar mistake points to the same node, not a second one; it counts once he confirms
    same = fractions.model_copy(
        update={"new_node": fractions.new_node.model_copy(update={"title": "Multiplying fractions"})}
    )
    ben_msg, ben_note = await _place("ben", cid, same, "2/3 * 1/5 = 3/8?")
    assert ben_note["node_id"] == note["node_id"] and not ben_note["created"]
    _, staff_nodes = await _map(client, prof, cid)
    assert staff_nodes[note["node_id"]]["evidence_count"] == 1  # unconfirmed: not counted yet
    url = f"/api/courses/{cid}/tutor/messages/{ben_msg}/map-note"
    assert (await client.post(url, headers=ben, json={"verdict": "right"})).json()["status"] == "confirmed"
    _, ben_nodes = await _map(client, ben, cid)
    assert ben_nodes[note["node_id"]]["state"] == "gap"
    _, staff_nodes = await _map(client, prof, cid)
    assert staff_nodes[note["node_id"]]["students_with_gap"] == 2
    assert staff_nodes[note["node_id"]]["evidence_count"] == 2

    # chris gets the same guess but says "not really": nothing changes anywhere
    chris_msg, _ = await _place("chris", cid, same, "is 1/2 * 1/3 = 2/5?")
    url = f"/api/courses/{cid}/tutor/messages/{chris_msg}/map-note"
    assert (await client.post(url, headers=chris, json={"verdict": "wrong"})).json()["status"] == "rejected"
    _, staff_nodes = await _map(client, prof, cid)
    assert staff_nodes[note["node_id"]]["students_with_gap"] == 2
    assert staff_nodes[note["node_id"]]["evidence_count"] == 2

    # the lecturer confirms it: now it is part of the map for everyone
    res = await client.post(
        f"/api/courses/{cid}/concept-proposals/{note['node_id']}", headers=prof, json={"action": "confirm"}
    )
    assert res.status_code == 200
    _, ben_nodes = await _map(client, ben, cid)
    assert note["node_id"] in ben_nodes and ben_nodes[note["node_id"]]["status"] == "confirmed"
    async with SessionLocal() as db:  # leave the seeded map as it was
        await db.delete(await db.get(ConceptNode, note["node_id"]))
        await db.commit()


async def test_lecturer_builds_a_draft_from_the_knowledge_base_and_publishes_it(client, prof):
    cid = await _thermo_id()
    anna = await login(client, "anna")
    before, _ = await _map(client, anna, cid)

    info = (await client.get(f"/api/courses/{cid}/concept-map/build", headers=prof)).json()
    assert info["status"] == "idle" and info["knowledge_base"]["documents"] and info["model"] is False

    job = (
        await client.post(
            f"/api/courses/{cid}/concept-map/build", headers=prof, json={"instructions": "Also Baehr, chapter 2."}
        )
    ).json()
    assert job["status"] == "done" and job["engine"] == "offline" and job["added"] > 0
    assert any("needs a model" in n for n in job["notes"])  # offline: the extra wish is reported, not faked

    # the draft is staff-only; the published map and its students are untouched
    after, _ = await _map(client, anna, cid)
    assert len(after["nodes"]) == len(before["nodes"]) and after["approved"]
    staff, nodes = await _map(client, prof, cid)
    drafts = [n for n in nodes.values() if n["draft"]]
    assert len(drafts) == job["added"] and staff["approved"] is False and staff["course"]["drafts"] == job["added"]

    # the lecturer edits: rename a draft node, add a skill below it, remove another one
    concept = next(n for n in drafts if n["kind"] == "concept")
    res = await client.patch(f"/api/concepts/{concept['id']}", headers=prof, json={"title": "Renamed by the lecturer"})
    assert res.status_code == 200 and res.json()["title"] == "Renamed by the lecturer"
    added = await client.post(
        f"/api/courses/{cid}/concepts",
        headers=prof,
        json={"title": "Reading a p-V diagram", "kind": "atom", "parent_id": concept["id"]},
    )
    assert added.status_code == 201
    assert (await client.post(f"/api/courses/{cid}/concepts", headers=anna, json={"title": "x y"})).status_code == 403
    victim = next(n for n in drafts if n["kind"] == "concept" and n["id"] != concept["id"])
    assert (await client.delete(f"/api/concepts/{victim['id']}", headers=prof)).status_code == 200

    # publish: the draft becomes part of the base map every student starts from
    assert (await client.post(f"/api/courses/{cid}/concept-map/approve", headers=prof)).json()["approved"]
    after, nodes = await _map(client, anna, cid)
    assert len(after["nodes"]) == len(before["nodes"]) + job["added"]  # +1 added, -1 deleted
    assert any(n["title"] == "Renamed by the lecturer" for n in nodes.values())

    # a second build only brings back the heading the lecturer deleted; discarding it leaves published nodes alone
    again = (await client.post(f"/api/courses/{cid}/concept-map/build", headers=prof, json={})).json()
    assert again["added"] == 1 and again["reused"] > 0
    assert (await client.post(f"/api/courses/{cid}/concept-map/discard-draft", headers=prof)).json()["deleted"] == 1
    final, _ = await _map(client, anna, cid)
    assert len(final["nodes"]) == len(after["nodes"])
    async with SessionLocal() as db:  # leave the seeded map as it was
        rows = (
            await db.scalars(
                select(ConceptNode).where(
                    ConceptNode.course_id == cid, ConceptNode.source.in_(["research", "lecturer"])
                )
            )
        ).all()
        for r in rows:
            await db.delete(r)
        await db.commit()


def test_strict_schema_keeps_fields_named_like_json_schema_keywords():
    """A field called `title` is data, not the schema annotation: the model must be asked for it."""
    from app.services.bedrock import strict_schema
    from app.services.map_builder import Additions

    schema = strict_schema(Additions)
    node = schema["$defs"]["NodeSpec"]
    assert "title" in node["properties"] and "title" in node["required"]
    assert "title" in strict_schema(map_notes.NewNode)["properties"]
