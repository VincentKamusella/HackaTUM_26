from app.core.events import Client, Hub


async def post_question(client, headers, course_id, **body):
    return await client.post(f"/api/courses/{course_id}/questions", headers=headers, json=body)


async def test_question_is_private_and_answered(client, student, student2, prof, course_id):
    res = await post_question(client, student, course_id, text="Why does Dijkstra need nonnegative edges?")
    assert res.status_code == 201
    q = res.json()
    assert "author_id" not in q and q["is_mine"] is True
    assert q["tutor_answer"]["covered"] is True
    assert q["tutor_answer"]["sources"][0]["label"] == "Slide 4, Lecture 6"

    others = (await client.get(f"/api/courses/{course_id}/questions", headers=student2)).json()
    assert all(o["id"] != q["id"] for o in others)  # private: other students never see it
    assert (await client.delete(f"/api/questions/{q['id']}", headers=student2)).status_code == 404

    inbox = (await client.get(f"/api/courses/{course_id}/questions", headers=prof)).json()
    seen = next(o for o in inbox if o["id"] == q["id"])
    assert seen["is_mine"] is False and "author" not in str(seen.keys())


async def test_staff_reply_notifies_only_the_author(client, student, student2, prof, course_id):
    q = (await post_question(client, student, course_id, text="Is Quicksort stable or not?", with_answer=False)).json()
    assert (
        await client.post(f"/api/questions/{q['id']}/reply", headers=student2, json={"text": "no"})
    ).status_code == 404
    assert (
        await client.post(f"/api/questions/{q['id']}/reply", headers=student, json={"text": "self answer"})
    ).status_code == 403

    res = await client.post(
        f"/api/questions/{q['id']}/reply", headers=prof, json={"text": "No – partitioning swaps equal keys."}
    )
    assert res.status_code == 200
    assert res.json()["status"] == "answered" and res.json()["staff_reply"].startswith("No")

    mine = (await client.get(f"/api/courses/{course_id}/questions", headers=student)).json()
    assert next(o for o in mine if o["id"] == q["id"])["staff_reply"]
    notes = (await client.get(f"/api/courses/{course_id}/notifications", headers=student)).json()
    assert any(n["question_id"] == q["id"] for n in notes)
    other = (await client.get(f"/api/courses/{course_id}/notifications", headers=student2)).json()
    assert all(n["question_id"] != q["id"] for n in other)


async def test_related_problems_suggested(client, student, student2, course_id):
    await post_question(
        client, student, course_id, text="When do I use memoization and when bottom-up?", with_answer=False
    )
    res = await client.get(
        f"/api/courses/{course_id}/questions/related",
        params={"text": "Memoization vs bottom-up table, which one?"},
        headers=student2,
    )
    related = res.json()
    assert related and related[0]["size"] >= 1 and "comment_count" in related[0]
    res = await client.get(
        f"/api/courses/{course_id}/questions/related",
        params={"text": "How do I tune a guitar string?"},
        headers=student2,
    )
    assert res.json() == []


async def test_validation(client, student, course_id):
    assert (await post_question(client, student, course_id, text="huh")).status_code == 422
    assert (await post_question(client, student, course_id, text="valid text", context="slide")).status_code == 422


async def test_delete_permissions_and_status(client, student, prof, course_id):
    q = (await post_question(client, student, course_id, text="Is Mergesort in-place?", with_answer=False)).json()
    assert (
        await client.patch(f"/api/questions/{q['id']}", params={"status": "answered"}, headers=student)
    ).status_code == 403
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
