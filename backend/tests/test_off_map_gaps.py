"""Mistakes outside the course material still reach the knowledge map (gap_checks, concept_map.diagnose).

- "I can't multiply fractions" in the chat is filed at once, on a new proposed node under the course node that
  needs it; "I don't understand X" still gets a check question first (test_gap_checks).
- The node is shared: hidden from students who never made the mistake, counted on the same node when another
  student makes it, so the lecturer sees one number.
- In an uploaded solution a systematic basic-skill error grows a node at once; a slip only the second time.
The model is scripted here.
"""

import uuid

from sqlalchemy import delete, select

from app.database.connection import SessionLocal
from app.models import ConceptEdge, ConceptNode, ConceptState, Course, StudentProblem, TutorMessage, User
from app.services import concept_map as cm
from app.services import gap_checks, map_notes
from tests.conftest import login

USERS = ("chris", "ben", "anna")


async def _clean(course_id: int, title_like: str):
    """No trace of earlier runs: the grown node, the users' states on it and their problems about it."""
    async with SessionLocal() as db:
        uids = (await db.scalars(select(User.id).where(User.username.in_(USERS)))).all()
        await db.execute(
            delete(StudentProblem).where(
                StudentProblem.user_id.in_(uids), StudentProblem.topic.ilike(title_like)
            )
        )
        nodes = (
            await db.scalars(
                select(ConceptNode.id).where(ConceptNode.course_id == course_id, ConceptNode.title.ilike(title_like))
            )
        ).all()
        if nodes:
            await db.execute(delete(ConceptState).where(ConceptState.node_id.in_(nodes)))
            await db.execute(delete(ConceptEdge).where(ConceptEdge.child_id.in_(nodes)))
            await db.execute(delete(ConceptNode).where(ConceptNode.id.in_(nodes)))
        await db.commit()


def _cant(confidence: float = 0.8, title: str = "Multiplying fractions") -> map_notes.Placement:
    return map_notes.Placement(
        signal="stated_confusion",
        is_gap=True,
        inability=True,
        statement="You say you cannot multiply fractions; the running-time sums here need it.",
        new_node=map_notes.NewNode(
            title=title,
            description="Multiply numerators and denominators, then reduce.",
            parent="runtime_analysis",
            reason="Running-time sums often multiply fractions.",
            typical_mistake="Adds numerators and denominators instead of multiplying them.",
        ),
        confidence=confidence,
    )


async def _triage(course_id: int, user: str, question: str) -> dict:
    async with SessionLocal() as db:
        course = await db.get(Course, course_id)
        uid = await db.scalar(select(User.id).where(User.username == user))
        session = f"om-{user}-{uuid.uuid4().hex[:8]}"  # a fresh chat: no earlier check question in it
        msg = TutorMessage(course_id=course_id, user_id=uid, session=session, role="assistant", content="…")
        db.add(msg)
        await db.flush()
        await gap_checks.triage(db, course, uid, msg, question, [])
        await db.commit()
        return dict(msg.meta)


async def test_cant_is_filed_at_once_on_one_shared_hidden_node(client, course_id, monkeypatch):
    await _clean(course_id, "%fraction%")
    placements = iter([_cant(), _cant(title="Fraction multiplication")])  # the second student, other wording

    async def detect(db, course, question, answer, history):
        return next(placements)

    monkeypatch.setattr(map_notes, "detect", detect)

    meta = await _triage(course_id, "chris", "I can't multiply fractions")
    note = meta["map_note"]
    assert note["status"] == "confirmed" and note["direct"] and "gap_check" not in meta
    node_id = note["node_id"]
    assert note["path"][0]["title"] == "Running time analysis" and note["path"][-1]["id"] == node_id

    # the same mistake from another student lands on the same node and counts twice
    meta = await _triage(course_id, "anna", "ich kann keine Brüche multiplizieren")
    assert meta["map_note"]["node_id"] == node_id
    async with SessionLocal() as db:
        node = await db.get(ConceptNode, node_id)
        assert node.status == "proposed" and not node.approved and node.evidence_count == 2

    def has(data):
        return next((n for n in data["nodes"] if n["id"] == node_id), None)

    chris = (await client.get(f"/api/courses/{course_id}/concept-map", headers=await login(client, "chris"))).json()
    assert has(chris)["state"] == "gap"
    ben = (await client.get(f"/api/courses/{course_id}/concept-map", headers=await login(client, "ben"))).json()
    assert has(ben) is None  # it exists, but Ben never made the mistake: invisible for him
    staff = (await client.get(f"/api/courses/{course_id}/concept-map", headers=await login(client, "prof"))).json()
    assert has(staff)["students_with_gap"] == 2  # one node, one number for the lecturer
    await _clean(course_id, "%fraction%")


async def test_dont_understand_still_gets_a_check_first(course_id, monkeypatch):
    await _clean(course_id, "%fraction%")
    placement = _cant().model_copy(update={"inability": False, "check_question": "2/3 · 3/4?", "check_answer": "1/2"})

    async def detect(db, course, question, answer, history):
        return placement

    monkeypatch.setattr(map_notes, "detect", detect)
    meta = await _triage(course_id, "ben", "Something about fractions here is unclear")
    assert "map_note" not in meta and meta["gap_check"]["status"] == "offered"
    await _clean(course_id, "%fraction%")


async def test_i_dont_get_x_becomes_its_own_node_at_once(course_id, monkeypatch):
    """The student names one specific thing they do not get: a new node for exactly that, not the broad node
    next to it, and no test first."""
    await _clean(course_id, "%fraction%")
    async with SessionLocal() as db:
        broad = await db.scalar(
            select(ConceptNode).where(ConceptNode.course_id == course_id, ConceptNode.key == "runtime_analysis")
        )
    # the analysis names the broad node AND the precise new one: the precise one wins, the broad one is its parent
    placement = _cant().model_copy(update={"inability": False, "explicit": True, "node_key": "runtime_analysis"})
    placement.new_node.parent = "no such node"

    async def detect(db, course, question, answer, history):
        return placement

    monkeypatch.setattr(map_notes, "detect", detect)
    meta = await _triage(course_id, "ben", "I don't really get how fractions are multiplied")
    note = meta["map_note"]
    assert note["status"] == "confirmed" and note["direct"] and note["created"]
    assert note["title"] == "Multiplying fractions" and note["node_id"] != broad.id
    assert [p["title"] for p in note["path"]][-2:] == [broad.title, "Multiplying fractions"]
    await _clean(course_id, "%fraction%")


def test_offline_detector_tells_cant_from_dont_understand():
    assert map_notes.CANT.search("ich kann nicht Brüche miteinander multiplizieren")
    assert map_notes.CANT.search("I can't multiply fractions")
    assert not map_notes.CANT.search("I don't understand the master theorem")


def _diagnosis(error_type: str, skill: str, new_skill: bool) -> cm.DiagnosisOut:
    return cm.DiagnosisOut(
        steps=["T(n) = 2T(n/2) + n", "a = 2, b = 2, so n^(log_b a) = n", "2/3 · 3/4 = 5/7"],
        findings=[
            cm.StepFinding(step=1, verdict="correct"),
            cm.StepFinding(step=2, verdict="correct"),
            cm.StepFinding(
                step=3,
                verdict="wrong",
                error_type=error_type,
                explanation="Numerators and denominators were added instead of multiplied.",
                node_key="master_theorem",
                confidence=0.9,
                skill=skill,
                new_skill=cm.NewSkill(
                    title="Multiplying fractions",
                    description="Multiply numerators and denominators.",
                    reason="The recurrence needs fraction arithmetic.",
                    typical_mistake="Adds instead of multiplying.",
                )
                if new_skill
                else None,
            ),
        ],
        summary="",
    )


async def _upload(client, headers, course_id, monkeypatch, out):
    async def fake(*args, **kwargs):
        return out

    monkeypatch.setattr(cm, "_claude", fake)
    monkeypatch.setattr(cm.llm, "enabled", lambda: True)
    tasks = (await client.get(f"/api/courses/{course_id}/exam-practice", headers=headers)).json()
    task_id = next(t["id"] for t in tasks if t["number"] == 1)
    res = await client.post(f"/api/exam-tasks/{task_id}/diagnose", headers=headers, data={"text": "see steps"})
    assert res.status_code == 200, res.text
    return res.json()


async def test_upload_a_systematic_basic_error_grows_a_node(client, course_id, monkeypatch):
    await _clean(course_id, "%fraction%")
    chris = await login(client, "chris")
    result = await _upload(client, chris, course_id, monkeypatch, _diagnosis("gap", "Multiplying fractions", True))
    first = next(f for f in result["findings"] if f["verdict"] == "wrong")
    assert first["path"][-1]["title"] == "Multiplying fractions" and not first["uncertain"]
    assert result["next_node"] == first["node_id"]
    async with SessionLocal() as db:
        node = await db.get(ConceptNode, first["node_id"])
        assert node.status == "proposed"
        edges = (await db.scalars(select(ConceptEdge).where(ConceptEdge.child_id == node.id))).all()
        assert edges  # placed under a parent, not an orphan
    await _clean(course_id, "%fraction%")


async def test_upload_the_same_slip_twice_becomes_a_gap(client, course_id, monkeypatch):
    await _clean(course_id, "%fraction%")
    ben = await login(client, "ben")
    out = _diagnosis("slip", "Multiplying fractions", False)
    first = await _upload(client, ben, course_id, monkeypatch, out)
    assert first["next_node"] is None  # one slip is no knowledge gap: a private candidate only
    out.findings[2].skill = "Fraction multiplication"  # the same mistake, named differently
    second = await _upload(client, ben, course_id, monkeypatch, out)
    wrong = next(f for f in second["findings"] if f["verdict"] == "wrong")
    assert wrong["error_type"] == "gap" and second["next_node"] == wrong["node_id"]
    assert "again" in second["summary"]
    await _clean(course_id, "%fraction%")


async def test_the_same_mistake_in_several_own_calculations_is_filed_at_once(course_id, monkeypatch):
    """Six cross products with the same sign error: no statement needed, the work itself is the evidence."""
    await _clean(course_id, "%cross product%")
    work = map_notes.Placement(
        signal="wrong_work",
        is_gap=True,
        repeated=True,
        statement="In all six cross products the middle component has the wrong sign.",
        new_node=map_notes.NewNode(
            title="Cross product: middle component",
            description="The middle component of a × b is a3·b1 − a1·b3.",
            parent="runtime_analysis",
            reason="Vector calculations in this course use the cross product.",
        ),
        confidence=0.85,
        check_question="(1, 2, 3) × (4, 5, 6), middle component?",
        check_answer="3·4 − 1·6 = 6",
    )

    async def detect(db, course, question, answer, history, files=None):
        return work

    monkeypatch.setattr(map_notes, "detect", detect)
    meta = await _triage(course_id, "chris", "hab mal paar kreuzprodukte gerechnet")
    assert meta["map_note"]["status"] == "confirmed" and meta["map_note"]["direct"]
    # one wrong rule in the student's own work is evidence too: filed at once, with the line it sits in
    await _clean(course_id, "%cross product%")
    work = work.model_copy(update={"repeated": False, "where": "(1,2,3) x (4,5,6) = (-3, -6, -3)"})
    meta = await _triage(course_id, "ben", "hab ein kreuzprodukt gerechnet")
    note = meta["map_note"]
    assert note["status"] == "confirmed" and note["direct"] and note["created"]
    assert note["where"] == "(1,2,3) x (4,5,6) = (-3, -6, -3)" and note["question"].startswith("In your work:")
    # a one-off slip (wrong digit, right method) is no gap: nothing on the map, no test, only a silent candidate
    await _clean(course_id, "%cross product%")
    work = work.model_copy(update={"slip": True})
    meta = await _triage(course_id, "anna", "hab ein kreuzprodukt gerechnet")
    assert "map_note" not in meta and "gap_check" not in meta
    # the same slip a second time is a pattern: now it is filed
    meta = await _triage(course_id, "anna", "nochmal ein kreuzprodukt")
    assert meta["map_note"]["status"] == "confirmed"
    await _clean(course_id, "%cross product%")


def test_attached_work_reaches_the_analysis_as_blocks():
    blocks, text = map_notes.attachment_blocks(
        [{"name": "a.png", "media_type": "image/png", "data": b"x", "text": ""},
         {"name": "b.pdf", "media_type": "application/pdf", "data": b"y", "text": "1. (1,2,3) x (4,5,6)"}]
    )
    assert [b["type"] for b in blocks] == ["image", "document"] and "(1,2,3)" in text


async def test_a_skill_no_course_node_needs_goes_under_foundations(client, course_id, monkeypatch):
    """Delia decides per course: cross products in a course without vectors get the course's Foundations root."""
    await _clean(course_id, "%cross product%")
    await _clean(course_id, "Foundations")
    placement = _cant(title="Cross product").model_copy(
        update={"new_node": map_notes.NewNode(
            title="Cross product",
            description="a × b, component by component.",
            parent="foundations",
            reason="Not part of this course, but the student needs it.",
        )}
    )

    async def detect(db, course, question, answer, history, files=None):
        return placement

    monkeypatch.setattr(map_notes, "detect", detect)
    meta = await _triage(course_id, "chris", "I can't compute cross products")
    note = meta["map_note"]
    assert [p["title"] for p in note["path"]] == ["Foundations", "Cross product"]

    def titles(data):
        return {n["title"] for n in data["nodes"]}

    chris = (await client.get(f"/api/courses/{course_id}/concept-map", headers=await login(client, "chris"))).json()
    assert {"Foundations", "Cross product"} <= titles(chris)  # the root shows with the student's own gap below it
    root = next(n for n in chris["nodes"] if n["title"] == "Foundations")
    assert root["id"] in chris["roots"]
    ben = (await client.get(f"/api/courses/{course_id}/concept-map", headers=await login(client, "ben"))).json()
    assert not {"Foundations", "Cross product"} & titles(ben)
    await _clean(course_id, "%cross product%")
    await _clean(course_id, "Foundations")


def test_statement_language_follows_the_student():
    assert map_notes._language("hab mal paar kreuzprodukte jetzt gerechnet") == "German"
    assert map_notes._language("ich kann nicht brüche miteinander multiplizieren") == "German"
    assert map_notes._language("What was the first law again?") == "English"
    assert map_notes._language("ok", [("user", "warum ist das so"), ("assistant", "Because …")]) == "German"


async def test_staff_review_keeps_foundations_consistent(client, course_id, monkeypatch):
    """Foundations is not a proposal of its own; confirming a skill under it confirms the root too."""
    await _clean(course_id, "%cross product%")
    await _clean(course_id, "Foundations")
    placement = _cant(title="Cross product").model_copy(
        update={"new_node": map_notes.NewNode(
            title="Cross product", description="a × b.", parent="foundations", reason="Needed by the student."
        )}
    )

    async def detect(db, course, question, answer, history, files=None):
        return placement

    monkeypatch.setattr(map_notes, "detect", detect)
    node_id = (await _triage(course_id, "chris", "I can't compute cross products"))["map_note"]["node_id"]
    prof = await login(client, "prof")
    proposals = (await client.get(f"/api/courses/{course_id}/concept-proposals", headers=prof)).json()
    titles = [p["title"] for p in proposals]
    assert "Cross product" in titles and "Foundations" not in titles
    async with SessionLocal() as db:
        root = await db.scalar(select(ConceptNode.id).where(ConceptNode.key == "x-foundations"))
    url = f"/api/courses/{course_id}/concept-proposals"
    assert (await client.post(f"{url}/{root}", headers=prof, json={"action": "reject"})).status_code == 400
    assert (await client.post(f"{url}/{node_id}", headers=prof, json={"action": "confirm"})).status_code == 200
    # now everyone sees the confirmed skill, under a visible Foundations root
    ben = (await client.get(f"/api/courses/{course_id}/concept-map", headers=await login(client, "ben"))).json()
    by_title = {n["title"]: n for n in ben["nodes"]}
    assert "Cross product" in by_title and by_title["Foundations"]["id"] in ben["roots"]
    await _clean(course_id, "%cross product%")
    await _clean(course_id, "Foundations")


async def test_staying_stuck_in_one_chat_files_the_gap_on_the_second_hint(course_id, monkeypatch):
    """Each turn alone is weak (0.45-0.55) and names another node; twice in the same chat is enough."""
    from tests.test_gap_checks import reset

    await reset("ben")
    hints = iter([
        map_notes.Placement(signal="stated_confusion", is_gap=True, node_key="pseudo_polynomial", confidence=0.45,
                            statement="Task 3 is unclear to you."),
        map_notes.Placement(signal="wrong_claim", is_gap=True, node_key="knapsack", confidence=0.5,
                            statement="You take W as polynomial input size."),
        map_notes.Placement(signal="asked_again_after_explanation", is_gap=True, node_key="knapsack",
                            confidence=0.5, statement="Still unclear."),
    ])

    async def detect(db, course, question, answer, history, files=None):
        return next(hints)

    monkeypatch.setattr(map_notes, "detect", detect)

    async def turn(session: str, text: str) -> dict:
        async with SessionLocal() as db:
            course = await db.get(Course, course_id)
            uid = await db.scalar(select(User.id).where(User.username == "ben"))
            msg = TutorMessage(course_id=course_id, user_id=uid, session=session, role="assistant", content="…")
            db.add(msg)
            await db.flush()
            await gap_checks.triage(db, course, uid, msg, text, [])
            await db.commit()
            return dict(msg.meta)

    session = f"stuck-{uuid.uuid4().hex[:8]}"
    first = await turn(session, "Aufgabe 3 verstehe ich noch nicht")
    assert "map_note" not in first and first["suspicion"]["confidence"] == 0.45  # remembered, nothing filed
    second = await turn(session, "also ist W polynomiell?")
    assert second["map_note"]["status"] == "confirmed" and second["map_note"]["direct"]
    third = await turn(session, "ich checke es immer noch nicht")
    assert "map_note" not in third  # already on the map from this chat: not announced again
    await reset("ben")
