"""Per document: in the knowledge base (the agents read it) and visible to students."""

from app.database.connection import SessionLocal
from app.services.rag_service import retrieve


async def exam_doc(client, prof, course_id) -> dict:
    docs = (await client.get(f"/api/courses/{course_id}/documents", headers=prof)).json()
    return next(d for d in docs if d["kind"] == "exam")


async def test_hidden_document_and_its_tasks_are_invisible_to_students(client, prof, student, course_id):
    doc = await exam_doc(client, prof, course_id)
    assert doc["visible_to_students"] and doc["in_knowledge_base"]
    tasks = (await client.get(f"/api/courses/{course_id}/exam-practice", headers=student)).json()
    task_id = next(t["id"] for t in tasks if t["document_id"] == doc["id"])

    res = await client.patch(f"/api/documents/{doc['id']}", headers=prof, json={"visible_to_students": False})
    assert res.status_code == 200 and res.json()["visible_to_students"] is False
    try:
        listed = (await client.get(f"/api/courses/{course_id}/documents", headers=student)).json()
        assert doc["id"] not in [d["id"] for d in listed]
        assert (await client.get(f"/api/documents/{doc['id']}", headers=student)).status_code == 404
        tasks = (await client.get(f"/api/courses/{course_id}/exam-practice", headers=student)).json()
        assert all(t["document_id"] != doc["id"] for t in tasks)
        assert (await client.get(f"/api/exam-tasks/{task_id}", headers=student)).status_code == 404
        # staff still see and use everything
        assert (await client.get(f"/api/documents/{doc['id']}", headers=prof)).status_code == 200
        assert (await client.get(f"/api/exam-tasks/{task_id}", headers=prof)).status_code == 200
        assert (await client.patch(f"/api/documents/{doc['id']}", headers=student, json={"visible_to_students": True})).status_code in (403, 404)
    finally:
        await client.patch(f"/api/documents/{doc['id']}", headers=prof, json={"visible_to_students": True})


async def test_documents_outside_the_knowledge_base_are_not_retrieved(client, prof, course_id):
    doc = await exam_doc(client, prof, course_id)

    async def exam_hits():
        async with SessionLocal() as db:
            return await retrieve(db, course_id, "dynamic programming knapsack table", k=8, kinds=["exam"])

    assert any(h.document_id == doc["id"] for h in await exam_hits())
    await client.patch(f"/api/documents/{doc['id']}", headers=prof, json={"in_knowledge_base": False})
    try:
        assert not any(h.document_id == doc["id"] for h in await exam_hits())
    finally:
        await client.patch(f"/api/documents/{doc['id']}", headers=prof, json={"in_knowledge_base": True})


async def test_upload_with_knowledge_base_and_visibility_flags(client, prof, student, course_id):
    res = await client.post(
        f"/api/courses/{course_id}/documents",
        headers=prof,
        files={"file": ("private_notes.txt", b"Lecturer notes: grading scheme for task 3.", "text/plain")},
        data={"title": "Grading notes", "kind": "other", "in_knowledge_base": "true", "visible_to_students": "false"},
    )
    assert res.status_code == 201, res.text
    doc = res.json()
    assert doc["in_knowledge_base"] is True and doc["visible_to_students"] is False
    assert (await client.get(f"/api/documents/{doc['id']}", headers=student)).status_code == 404
    assert (await client.delete(f"/api/documents/{doc['id']}", headers=prof)).status_code == 204
