"""Knowledge-map node, staff side panel: is it explained in the material, and clarification slides for it."""

import io

from pptx import Presentation
from sqlalchemy import select

from app.database.connection import SessionLocal
from app.models import Chunk, ConceptNode, ConceptState, Document, Material, Notification, User
from app.services import llm, node_coverage


async def node_id(key: str) -> int:
    async with SessionLocal() as db:
        return await db.scalar(select(ConceptNode.id).where(ConceptNode.key == key))


async def test_coverage_finds_the_explaining_slide_with_its_exact_location(client, prof, course_id):
    nid = await node_id("pseudo_polynomial")
    detail = (await client.get(f"/api/concepts/{nid}", headers=prof)).json()
    assert detail["coverage"] is None  # nothing runs until the lecturer asks (a button)

    cov = (await client.post(f"/api/concepts/{nid}/coverage", headers=prof)).json()
    assert cov["overall"] in ("covered", "partly") and cov["engine"] == "offline" and cov["passages"]
    best = cov["passages"][0]
    assert best["level"] in ("direct", "brief") and best["label"].startswith("Slide")
    async with SessionLocal() as db:  # the excerpt really is on that page
        text = " ".join(
            (
                await db.scalars(
                    select(Chunk.text).where(Chunk.document_id == best["document_id"], Chunk.page == best["page"])
                )
            ).all()
        )
    assert " ".join(best["excerpt"].split()) in " ".join(text.split())
    pdf = next((p for p in cov["passages"] if p["renderable"]), None)
    assert pdf and pdf["highlight"] and all(0 <= v <= 1 for box in pdf["highlight"] for v in box)

    detail = (await client.get(f"/api/concepts/{nid}", headers=prof)).json()
    assert detail["coverage"]["overall"] == cov["overall"] and detail["coverage"]["stale"] is False
    assert detail["explanation"]["text"]  # the node's other cache entry survives

    async with SessionLocal() as db:  # the knowledge base changes: the result is marked stale
        doc = await db.get(Document, best["document_id"])
        doc.in_knowledge_base = False
        await db.commit()
    try:
        assert (await client.get(f"/api/concepts/{nid}", headers=prof)).json()["coverage"]["stale"] is True
    finally:
        async with SessionLocal() as db:
            doc = await db.get(Document, best["document_id"])
            doc.in_knowledge_base = True
            await db.commit()


async def test_a_topic_the_material_lacks_is_not_covered(client, prof, course_id):
    res = await client.post(
        f"/api/courses/{course_id}/concepts",
        headers=prof,
        json={
            "title": "Quantum chromodynamics colour charge",
            "kind": "topic",
            "description": "Gluons and quarks carry colour charge.",
        },
    )
    nid = res.json()["id"]
    try:
        cov = (await client.post(f"/api/concepts/{nid}/coverage", headers=prof)).json()
        assert cov["overall"] == "not_covered" and not [p for p in cov["passages"] if p["level"] != "related"]
    finally:
        async with SessionLocal() as db:
            await db.delete(await db.get(ConceptNode, nid))
            await db.commit()


async def test_students_cannot_use_the_staff_tools(client, student, course_id):
    nid = await node_id("pseudo_polynomial")
    assert (await client.post(f"/api/concepts/{nid}/coverage", headers=student)).status_code == 403
    assert (await client.post(f"/api/concepts/{nid}/slides", headers=student)).status_code == 403
    detail = (await client.get(f"/api/concepts/{nid}", headers=student)).json()
    assert "coverage" not in detail and "node_materials" not in detail


async def test_model_coverage_is_kept_honest(client, prof, course_id, monkeypatch):
    """A paraphrased excerpt is replaced by the real sentence; 'covered' needs a passage that explains it."""
    nid = await node_id("pseudo_polynomial")
    monkeypatch.setattr(llm, "enabled", lambda: True)

    async def structured(system, prompt, schema, **kw):
        assert schema is node_coverage.Coverage and "TYPICAL MISTAKE: Thinks Θ(n·W) is polynomial" in prompt
        return node_coverage.Coverage(
            overall="covered",
            summary="It is on the slide.",
            missing="",
            passages=[
                node_coverage.Passage(
                    ref="P1", level="brief", excerpt="runtime is pseudo poly (paraphrased)", why="Only states it."
                ),
                node_coverage.Passage(ref="P2", level="irrelevant", excerpt="x", why="Other topic."),
            ],
        )

    monkeypatch.setattr(node_coverage.llm, "structured", structured)
    cov = (await client.post(f"/api/concepts/{nid}/coverage", headers=prof)).json()
    assert cov["engine"] == "llm" and cov["overall"] == "partly"  # no direct passage: not "covered"
    assert len(cov["passages"]) == 1 and "paraphrased" not in cov["passages"][0]["excerpt"]


async def test_clarification_slides_from_a_node(client, prof, course_id):
    nid = await node_id("pseudo_polynomial")
    await client.post(f"/api/concepts/{nid}/coverage", headers=prof)
    res = await client.post(f"/api/concepts/{nid}/slides", headers=prof)
    assert res.status_code == 201
    m = res.json()
    c = m["content"]
    assert m["kind"] == "slides" and m["status"] == "draft" and 2 <= len(c["slides"]) <= 3
    assert c["node_id"] == nid and c["slides"][0]["purpose"] == "misconception" and m["sources"]
    assert c["builds_on"].startswith("Slide")  # partly covered: it builds on the existing slide

    detail = (await client.get(f"/api/concepts/{nid}", headers=prof)).json()
    assert {"id": m["id"], "title": m["title"], "status": "draft", "slides": len(c["slides"])} in detail[
        "node_materials"
    ]

    token = prof["Authorization"].split()[1]
    pptx = await client.get(f"/api/materials/{m['id']}/export.pptx", params={"token": token})
    deck = Presentation(io.BytesIO(pptx.content))
    assert len(deck.slides) == len(c["slides"])
    assert deck.slides[0].has_notes_slide and "Follows" in deck.slides[0].notes_slide.notes_text_frame.text

    # the lecturer approves: everyone in the course is notified
    assert (await client.post(f"/api/materials/{m['id']}/publish", headers=prof)).json()["status"] == "published"
    async with SessionLocal() as db:
        notes = (await db.scalars(select(Notification.text).where(Notification.material_id == m["id"]))).all()
        assert len(notes) >= 3 and all("clarification slides" in n for n in notes)
        await db.delete(await db.get(Material, m["id"]))
        await db.commit()


async def test_lecturer_selects_a_style_deck_and_the_draft_keeps_that_choice(client, prof, course_id):
    styles = (await client.get(f"/api/courses/{course_id}/slide-style", headers=prof)).json()
    deck = next(item for item in styles["decks"] if item["is_pptx"])
    layout = next(item for item in deck["layouts"] if item["usable"])
    chosen = (
        await client.patch(
            f"/api/courses/{course_id}/slide-style",
            headers=prof,
            json={"source_document_id": deck["id"], "layout_index": layout["index"]},
        )
    ).json()
    assert chosen["selection"] == {
        "fidelity": "template_native",
        "source_document_id": deck["id"],
        "source_title": deck["title"],
        "source_filename": deck["filename"],
        "layout_index": layout["index"],
        "layout_name": layout["name"],
        "template_document_id": deck["id"],
    }

    nid = await node_id("pseudo_polynomial")
    material = (await client.post(f"/api/concepts/{nid}/slides", headers=prof)).json()
    assert material["content"]["style"] == chosen["selection"]
    token = prof["Authorization"].split()[1]
    exported = await client.get(f"/api/materials/{material['id']}/export.pptx", params={"token": token})
    rendered = Presentation(io.BytesIO(exported.content))
    assert rendered.slides and all(slide.slide_layout.name == layout["name"] for slide in rendered.slides)
    async with SessionLocal() as db:
        await db.delete(await db.get(Material, material["id"]))
        await db.commit()


async def test_attention_queue_combines_anonymous_map_signal_and_coverage(client, prof, course_id):
    node = (
        await client.post(
            f"/api/courses/{course_id}/concepts",
            headers=prof,
            json={"title": "Attention test concept", "kind": "topic", "description": "A test concept for the queue."},
        )
    ).json()
    async with SessionLocal() as db:
        anna = await db.scalar(select(User).where(User.username == "anna"))
        db.add(
            ConceptState(
                user_id=anna.id,
                course_id=course_id,
                node_id=node["id"],
                state="gap",
                evidence=[{"source": "tutor chat", "text": "An anonymous learning signal."}],
            )
        )
        await db.commit()
    try:
        queue = (await client.get(f"/api/courses/{course_id}/attention", headers=prof)).json()
        item = next(row for row in queue if row["node_id"] == node["id"])
        assert item["students"] == 1 and item["total_students"] >= 1
        assert item["coverage"] is None and item["issue"] == "A test concept for the queue."
    finally:
        await client.delete(f"/api/concepts/{node['id']}", headers=prof)


async def test_student_examples_need_a_group_of_three(client, prof, course_id):
    """Below three affected students the panel shows no examples and the generator gets none."""
    nid = await node_id("pseudo_polynomial")
    async with SessionLocal() as db:
        users = (
            await db.scalars(select(User).where(User.username.in_(["anna", "ben", "chris"])).order_by(User.id))
        ).all()
        for row in (await db.scalars(select(ConceptState).where(ConceptState.node_id == nid))).all():
            await db.delete(row)
        node = await db.get(ConceptNode, nid)
        for u in users[:2]:
            db.add(
                ConceptState(
                    user_id=u.id,
                    course_id=course_id,
                    node_id=nid,
                    state="gap",
                    evidence=[{"source": "tutor chat", "text": f"example by {u.username}"}],
                )
            )
        await db.commit()
        assert await node_coverage.student_examples(db, node) == []
    cohort = (await client.get(f"/api/concepts/{nid}", headers=prof)).json()["cohort"]
    assert cohort["examples"] == [] and cohort["examples_hidden"] is True

    async with SessionLocal() as db:
        db.add(
            ConceptState(
                user_id=users[2].id,
                course_id=course_id,
                node_id=nid,
                state="gap",
                evidence=[{"source": "tutor chat", "text": "example by chris"}],
            )
        )
        await db.commit()
        node = await db.get(ConceptNode, nid)
        assert len(await node_coverage.student_examples(db, node)) == 3
    cohort = (await client.get(f"/api/concepts/{nid}", headers=prof)).json()["cohort"]
    assert len(cohort["examples"]) == 3 and cohort["examples_hidden"] is False
    async with SessionLocal() as db:
        for row in (await db.scalars(select(ConceptState).where(ConceptState.node_id == nid))).all():
            await db.delete(row)
        await db.commit()
