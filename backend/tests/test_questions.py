from app.core.events import Client, Hub


async def post_question(client, headers, course_id, **body):
    return await client.post(f"/api/courses/{course_id}/questions", headers=headers, json=body)


async def slides_doc(client, headers, course_id, title_part="Dynamische"):
    docs = (await client.get(f"/api/courses/{course_id}/documents", headers=headers)).json()
    return next(d for d in docs if title_part in d["title"] and d["kind"] == "slides")


async def test_question_is_anonymous_and_answered(client, student, student2, course_id):
    res = await post_question(client, student, course_id, text="Warum braucht Dijkstra nichtnegative Kanten?")
    assert res.status_code == 201
    q = res.json()
    assert "author_id" not in q and q["is_mine"] is True
    assert q["tutor_answer"]["covered"] is True
    assert q["tutor_answer"]["sources"][0]["label"] == "Folie 4, Vorlesung 6"

    others = (await client.get(f"/api/courses/{course_id}/questions", headers=student2)).json()
    seen = next(o for o in others if o["id"] == q["id"])
    assert seen["is_mine"] is False


async def test_vote_toggle_and_sort(client, student, student2, prof, course_id):
    q1 = (await post_question(client, student, course_id, text="Wie stelle ich die Rekurrenz beim Rucksack auf?",
                              with_answer=False)).json()
    await post_question(client, student, course_id, text="Was ist ein Entscheidungsbaum?", with_answer=False)
    for headers in (student2, prof):
        res = await client.post(f"/api/questions/{q1['id']}/vote", headers=headers)
        assert res.json()["has_voted"] is True
    top = (await client.get(f"/api/courses/{course_id}/questions", params={"sort": "top"}, headers=student)).json()
    assert top[0]["id"] == q1["id"] and top[0]["votes"] == 2

    res = await client.post(f"/api/questions/{q1['id']}/vote", headers=student2)  # toggle off
    assert res.json()["votes"] == 1 and res.json()["has_voted"] is False


async def test_similar_questions_suggested(client, student, student2, course_id):
    await post_question(client, student, course_id, text="Wann nehme ich Memoization und wann Bottom-up?",
                        with_answer=False)
    res = await client.get(f"/api/courses/{course_id}/questions/similar",
                           params={"text": "Unterschied Memoization vs Bottom-up Tabelle?"}, headers=student2)
    assert any("Memoization" in s["text"] for s in res.json())
    res = await client.get(f"/api/courses/{course_id}/questions/similar",
                           params={"text": "Wie backe ich Brot im Ofen?"}, headers=student2)
    assert res.json() == []


async def test_marker_on_slide(client, student, course_id):
    doc = await slides_doc(client, student, course_id)
    res = await post_question(client, student, course_id, is_marker=True, document_id=doc["id"], page=8)
    assert res.status_code == 201
    marker = res.json()
    assert marker["text"] == "Hier verstehe ich nichts: 0/1-Rucksackproblem"
    assert marker["source_label"] == "Folie 8, Vorlesung 5"
    assert marker["tutor_answer"] is None

    default = (await client.get(f"/api/courses/{course_id}/questions", headers=student)).json()
    assert all(not q["is_marker"] for q in default)
    on_page = (await client.get(f"/api/courses/{course_id}/questions",
                                params={"document_id": doc["id"], "page": 8, "include_markers": True},
                                headers=student)).json()
    assert any(q["id"] == marker["id"] for q in on_page)


async def test_validation(client, student, course_id):
    assert (await post_question(client, student, course_id, text="hä")).status_code == 422
    assert (await post_question(client, student, course_id, is_marker=True)).status_code == 400


async def test_delete_permissions_and_status(client, student, student2, prof, course_id):
    q = (await post_question(client, student, course_id, text="Ist Quicksort stabil?", with_answer=False)).json()
    assert (await client.delete(f"/api/questions/{q['id']}", headers=student2)).status_code == 403
    assert (await client.patch(f"/api/questions/{q['id']}", params={"status": "answered"},
                               headers=student)).status_code == 403
    res = await client.patch(f"/api/questions/{q['id']}", params={"status": "answered"}, headers=prof)
    assert res.json()["status"] == "answered"
    assert (await client.delete(f"/api/questions/{q['id']}", headers=student)).status_code == 204


class FakeWS:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    async def send_json(self, message):
        if self.fail:
            raise RuntimeError("closed")
        self.sent.append(message)


async def test_hub_broadcast_filters_and_drops_dead_clients():
    hub = Hub()
    student, staff, dead = Client(FakeWS(), 1, False), Client(FakeWS(), 2, True), Client(FakeWS(fail=True), 3, False)
    for c in (student, staff, dead):
        hub.add(7, c)
    await hub.broadcast(7, "x", {"a": 1})
    assert student.ws.sent == [{"event": "x", "data": {"a": 1}}] and hub.online(7) == 2
    await hub.broadcast(7, "secret", staff_only=True)
    assert len(student.ws.sent) == 1 and staff.ws.sent[-1]["event"] == "secret"
    await hub.broadcast(7, "personal", user_id=1)
    assert student.ws.sent[-1]["event"] == "personal" and staff.ws.sent[-1]["event"] == "secret"
