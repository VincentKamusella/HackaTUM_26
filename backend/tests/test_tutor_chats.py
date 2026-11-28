"""AI tutor chat list: rename, pin, archive, folders, search, delete, feedback, regenerate, edit."""

from tests.conftest import login


async def _ask(client, headers, course_id, session, question):
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask", headers=headers, json={"question": question, "session": session}
    )
    assert res.status_code == 200, res.text
    return res.json()


async def _chats(client, headers, course_id, archived=False):
    res = await client.get(f"/api/courses/{course_id}/tutor/sessions?archived={str(archived).lower()}", headers=headers)
    assert res.status_code == 200, res.text
    return {c["id"]: c for c in res.json()}


async def test_rename_pin_archive(client, course_id):
    h = await login(client, "chris")
    await _ask(client, h, course_id, "cl-1", "Why does Dijkstra not work with negative edges?")
    base = f"/api/courses/{course_id}/tutor/sessions/cl-1"
    assert (await client.patch(base, headers=h, json={"title": "Dijkstra trap", "pinned": True})).status_code == 200
    chat = (await _chats(client, h, course_id))["cl-1"]
    assert chat["title"] == "Dijkstra trap" and chat["pinned"] is True
    await client.patch(base, headers=h, json={"archived": True})
    assert "cl-1" not in await _chats(client, h, course_id)
    archived = (await _chats(client, h, course_id, archived=True))["cl-1"]
    assert archived["archived"] is True and archived["pinned"] is False
    await client.patch(base, headers=h, json={"archived": False})
    assert "cl-1" in await _chats(client, h, course_id)
    # other students cannot touch it
    other = await login(client, "anna")
    assert (await client.patch(base, headers=other, json={"title": "x"})).status_code == 404


async def test_folders(client, course_id):
    h = await login(client, "chris")
    await _ask(client, h, course_id, "cl-2", "How do I apply the master theorem?")
    url = f"/api/courses/{course_id}/tutor/folders"
    folder = (await client.post(url, headers=h, json={"name": "Exam prep"})).json()
    await client.patch(f"/api/courses/{course_id}/tutor/sessions/cl-2", headers=h, json={"folder_id": folder["id"]})
    assert (await _chats(client, h, course_id))["cl-2"]["folder_id"] == folder["id"]
    renamed = (await client.patch(f"{url}/{folder['id']}", headers=h, json={"name": "Exam"})).json()
    assert renamed["name"] == "Exam"
    other = await login(client, "anna")
    assert (await client.delete(f"{url}/{folder['id']}", headers=other)).status_code == 404
    assert (await client.delete(f"{url}/{folder['id']}", headers=h)).status_code == 204
    assert (await _chats(client, h, course_id))["cl-2"]["folder_id"] is None  # chat kept, back in the list


async def test_search_and_delete(client, course_id):
    h = await login(client, "chris")
    await _ask(client, h, course_id, "cl-3", "When do I use memoization?")
    hits = (await client.get(f"/api/courses/{course_id}/tutor/search-chats?q=memoization", headers=h)).json()
    assert any(c["id"] == "cl-3" and "memoization" in c["snippet"].lower() for c in hits)
    assert (await client.delete(f"/api/courses/{course_id}/tutor/sessions/cl-3", headers=h)).status_code == 204
    assert "cl-3" not in await _chats(client, h, course_id)


async def test_feedback_regenerate_edit(client, course_id):
    h = await login(client, "chris")
    reply = await _ask(client, h, course_id, "cl-4", "Why does Dijkstra not work with negative edges?")
    base = f"/api/courses/{course_id}/tutor/messages"
    res = await client.patch(f"{base}/{reply['id']}/feedback", headers=h, json={"value": "up"})
    assert res.status_code == 200 and res.json()["feedback"] == "up"
    again = await client.post(f"{base}/{reply['id']}/regenerate", headers=h)
    assert again.status_code == 200, again.text
    new = again.json()
    assert new["id"] != reply["id"] and new["meta"]["regenerated"] is True
    history = (await client.get(f"/api/courses/{course_id}/tutor/history?session=cl-4", headers=h)).json()
    assert [m["role"] for m in history] == ["user", "assistant"]
    # editing the question drops it and the answer
    assert (await client.post(f"{base}/{history[0]['id']}/truncate", headers=h)).status_code == 204
    assert (await client.get(f"/api/courses/{course_id}/tutor/history?session=cl-4", headers=h)).json() == []
