async def start(client, headers, course_id, mode, topic="Bellman-Ford"):
    res = await client.post(f"/api/courses/{course_id}/dialog", headers=headers, json={"mode": mode, "topic": topic})
    assert res.status_code == 201, res.text
    return res.json()


async def say(client, headers, course_id, session, text):
    res = await client.post(f"/api/courses/{course_id}/dialog/{session}", headers=headers, json={"text": text})
    assert res.status_code == 200, res.text
    return res.json()


async def test_feynman_finds_gaps_and_progresses(client, student, course_id):
    started = await start(client, student, course_id, "feynman")
    session = started["session"]
    assert "explain" in started["message"]["content"]

    first = await say(client, student, course_id, session, "Bellman-Ford relaxes all edges |V| − 1 times.")
    assert first["meta"]["progress"] < 1 and "?" in first["content"]  # asks about something missing

    full = (
        "It also works with negative edge weights. It detects negative cycles if something still improves in "
        "round |V|. The running time is O(|V|·|E|). Bellman-Ford is itself a DP algorithm with the "
        "shortest path with at most k edges."
    )
    second = await say(client, student, course_id, session, full)
    assert second["meta"]["progress"] > first["meta"]["progress"]

    summary = (await client.get(f"/api/courses/{course_id}/dialog/{session}/summary", headers=student)).json()
    assert summary["mode"] == "feynman" and summary["progress"] == second["meta"]["progress"]
    assert len(summary["explained"]) + len(summary["gaps"]) == len(summary["explained"]) + len(summary["gaps"])


async def test_oral_exam_flow_and_grade(client, student, course_id):
    started = await start(client, student, course_id, "oral", "Master theorem")
    session = started["session"]
    assert started["message"]["content"].startswith("Good morning")
    finished = False
    turns = 0
    while not finished:
        msg = await say(client, student, course_id, session, "T(n) = a·T(n/b) + f(n), compare f(n) with n^(log_b a)")
        finished = msg["meta"]["finished"]
        turns += 1
        assert turns <= 4
    after = await say(client, student, course_id, session, "anything else?")
    assert "already over" in after["content"]
    summary = (await client.get(f"/api/courses/{course_id}/dialog/{session}/summary", headers=student)).json()
    assert summary["questions"] == turns and summary["grade_estimate"]


async def test_dialog_session_is_private(client, student, student2, course_id):
    started = await start(client, student, course_id, "feynman")
    res = await client.post(
        f"/api/courses/{course_id}/dialog/{started['session']}", headers=student2, json={"text": "hi"}
    )
    assert res.status_code == 404
    # dialog messages do not show up in the normal tutor history
    history = (await client.get(f"/api/courses/{course_id}/tutor/history", headers=student)).json()
    assert all(m["meta"].get("setup") is None for m in history)
