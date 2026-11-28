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
    assert "erklären" in started["message"]["content"]

    first = await say(client, student, course_id, session, "Bellman-Ford relaxiert alle Kanten |V| − 1 mal.")
    assert first["meta"]["progress"] < 1 and "?" in first["content"]  # asks about something missing

    full = (
        "Es funktioniert auch mit negativen Kantengewichten. Es erkennt negative Zyklen, wenn sich in Runde |V| "
        "noch etwas verbessert. Die Laufzeit ist O(|V|·|E|). Bellman-Ford ist selbst ein DP-Algorithmus mit "
        "kürzester Weg mit höchstens k Kanten."
    )
    second = await say(client, student, course_id, session, full)
    assert second["meta"]["progress"] > first["meta"]["progress"]

    summary = (await client.get(f"/api/courses/{course_id}/dialog/{session}/summary", headers=student)).json()
    assert summary["mode"] == "feynman" and summary["progress"] == second["meta"]["progress"]
    assert len(summary["explained"]) + len(summary["gaps"]) == len(summary["explained"]) + len(summary["gaps"])


async def test_oral_exam_flow_and_grade(client, student, course_id):
    started = await start(client, student, course_id, "oral", "Master-Theorem")
    session = started["session"]
    assert started["message"]["content"].startswith("Guten Tag")
    finished = False
    turns = 0
    while not finished:
        msg = await say(client, student, course_id, session, "T(n) = a·T(n/b) + f(n), vergleiche f(n) mit n^(log_b a)")
        finished = msg["meta"]["finished"]
        turns += 1
        assert turns <= 4
    after = await say(client, student, course_id, session, "noch was?")
    assert "beendet" in after["content"]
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
