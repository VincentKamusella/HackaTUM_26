async def make_draft(client, student, prof, course_id, text="Warum funktioniert Dijkstra nicht mit negativen Kanten?"):
    q = (
        await client.post(
            f"/api/courses/{course_id}/questions", headers=student, json={"text": text, "with_answer": False}
        )
    ).json()
    material = (
        await client.post(f"/api/clusters/{q['cluster_id']}/materials", headers=prof, json={"kind": "slide"})
    ).json()
    return q, material


async def test_publish_flow_notifies_and_resolves(client, student, student2, prof, course_id):
    await client.post(f"/api/courses/{course_id}/notifications/read", headers=student)
    await client.post(f"/api/courses/{course_id}/notifications/read", headers=student2)
    question, draft = await make_draft(client, student, prof, course_id)

    # students cannot publish, and do not see the draft yet
    assert (await client.post(f"/api/materials/{draft['id']}/publish", headers=student)).status_code in (403, 404)
    assert (await client.get(f"/api/materials/{draft['id']}", headers=student2)).status_code == 404

    published = (await client.post(f"/api/materials/{draft['id']}/publish", headers=prof)).json()
    assert published["status"] == "published" and published["reviewed_at"]

    # now visible to students
    assert (await client.get(f"/api/materials/{draft['id']}", headers=student2)).status_code == 200
    listed = (await client.get(f"/api/courses/{course_id}/materials", headers=student2)).json()
    assert any(m["id"] == draft["id"] for m in listed)

    # cluster resolved, questions answered
    cluster = (await client.get(f"/api/clusters/{question['cluster_id']}", headers=prof)).json()
    assert cluster["status"] == "addressed"
    assert all(q["status"] == "answered" for q in cluster["questions"])

    # personal notification for the asker, generic for others
    mine = (
        await client.get(f"/api/courses/{course_id}/notifications", params={"unread_only": True}, headers=student)
    ).json()
    other = (
        await client.get(f"/api/courses/{course_id}/notifications", params={"unread_only": True}, headers=student2)
    ).json()
    assert any("Zu deiner Frage" in n["text"] and n["material_id"] == draft["id"] for n in mine)
    assert any("freigegeben" in n["text"] and "Zu deiner Frage" not in n["text"] for n in other)

    await client.post(f"/api/courses/{course_id}/notifications/read", headers=student)
    assert (
        await client.get(f"/api/courses/{course_id}/notifications", params={"unread_only": True}, headers=student)
    ).json() == []

    # dashboard counts the saved time
    stats = (await client.get(f"/api/courses/{course_id}/dashboard", headers=prof)).json()["stats"]
    assert stats["minutes_saved"] >= 30 and stats["materials_published"] >= 1


async def test_reject_and_unpublish(client, student, prof, course_id):
    _, draft = await make_draft(client, student, prof, course_id, "Wie funktioniert Mergesort genau?")
    rejected = (await client.post(f"/api/materials/{draft['id']}/reject", headers=prof)).json()
    assert rejected["status"] == "rejected"
    assert (await client.get(f"/api/materials/{draft['id']}", headers=student)).status_code == 404

    await client.post(f"/api/materials/{draft['id']}/publish", headers=prof)
    back = (await client.post(f"/api/materials/{draft['id']}/unpublish", headers=prof)).json()
    assert back["status"] == "draft"
    assert (await client.get(f"/api/materials/{draft['id']}", headers=student)).status_code == 404
