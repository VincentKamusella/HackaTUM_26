"""Exam practice folders: course folders shared by staff, private folders only their owner sees."""


async def tree(client, headers, course_id):
    res = await client.get(f"/api/courses/{course_id}/practice-folders", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


async def make(client, headers, course_id, **body):
    res = await client.post(f"/api/courses/{course_id}/practice-folders", headers=headers, json=body)
    assert res.status_code == 201, res.text
    return res.json()


async def test_course_folders_are_shared_only_when_visible(client, prof, student, course_id):
    assert (
        await client.post(
            f"/api/courses/{course_id}/practice-folders", headers=student, json={"name": "x", "scope": "course"}
        )
    ).status_code == 403
    parent = await make(client, prof, course_id, name="Exams", scope="course")
    child = await make(client, prof, course_id, name="WS25", scope="course", parent_id=parent["id"], visible=True)
    docs = (await client.get(f"/api/courses/{course_id}/documents", headers=prof)).json()
    exam = next(d for d in docs if d["kind"] == "exam")
    res = await client.post(
        f"/api/practice-folders/{child['id']}/items", headers=prof, json={"kind": "document", "ref_id": exam["id"]}
    )
    assert res.status_code == 201

    # the parent is hidden, so the visible child is hidden too
    assert {f["name"] for f in (await tree(client, prof, course_id))["course"]} >= {"Exams", "WS25"}
    assert not {f["name"] for f in (await tree(client, student, course_id))["course"]} & {"Exams", "WS25"}

    await client.patch(f"/api/practice-folders/{parent['id']}", headers=prof, json={"visible": True})
    shared = {f["name"]: f for f in (await tree(client, student, course_id))["course"]}
    assert shared["WS25"]["items"][0]["ref_id"] == exam["id"]
    assert (await client.delete(f"/api/practice-folders/{parent['id']}", headers=student)).status_code == 403

    # cannot move a folder into its own subtree
    res = await client.patch(
        f"/api/practice-folders/{parent['id']}", headers=prof, json={"move": True, "parent_id": child["id"]}
    )
    assert res.status_code == 400
    assert (await client.delete(f"/api/practice-folders/{parent['id']}", headers=prof)).status_code == 204
    assert (await client.get(f"/api/courses/{course_id}/documents", headers=prof)).json()  # documents stay


async def test_private_folders_are_invisible_to_others(client, prof, student, student2, course_id):
    mine = await make(client, student, course_id, name="My notes")
    res = await client.post(
        f"/api/practice-folders/{mine['id']}/upload",
        headers=student,
        files={"file": ("notes.txt", b"step 1: dU = 0", "text/plain")},
        data={"title": "Notes"},
    )
    assert res.status_code == 201, res.text
    file_id = res.json()["ref_id"]

    own = (await tree(client, student, course_id))["mine"]
    assert own[0]["items"][0]["title"] == "Notes"
    for other in (prof, student2):
        assert (await tree(client, other, course_id))["mine"] == []
        assert (await client.patch(f"/api/practice-folders/{mine['id']}", headers=other, json={"name": "x"})).status_code == 404
        token = other["Authorization"].split()[1]
        assert (await client.get(f"/api/student-files/{file_id}/file?token={token}")).status_code == 404
    token = student["Authorization"].split()[1]
    res = await client.get(f"/api/student-files/{file_id}/file?token={token}")
    assert res.status_code == 200 and res.content == b"step 1: dU = 0"

    # private uploads never become course documents
    docs = (await client.get(f"/api/courses/{course_id}/documents", headers=prof)).json()
    assert not any(d["title"] == "Notes" for d in docs)
    assert (await client.delete(f"/api/practice-folders/{mine['id']}", headers=student)).status_code == 204
    assert (await client.get(f"/api/student-files/{file_id}/file?token={token}")).status_code == 404
