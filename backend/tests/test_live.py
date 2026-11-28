async def test_confusion_signal_cooldown_and_state(client, student, student2, prof, course_id):
    docs = (await client.get(f"/api/courses/{course_id}/documents", headers=prof)).json()
    dp = next(d for d in docs if d["kind"] == "slides" and "Dynamic" in d["title"])
    body = {"document_id": dp["id"], "page": 9}

    assert (await client.post(f"/api/courses/{course_id}/live/confusion", headers=student, json=body)).json() == {
        "accepted": True
    }
    # cooldown: a second press within 30 s is ignored
    again = await client.post(f"/api/courses/{course_id}/live/confusion", headers=student, json=body)
    assert again.json() == {"accepted": False}
    await client.post(f"/api/courses/{course_id}/live/confusion", headers=student2, json=body)

    assert (await client.get(f"/api/courses/{course_id}/live", headers=student)).status_code == 403
    state = (await client.get(f"/api/courses/{course_id}/live", headers=prof)).json()
    assert state["confused_now"] == 2 and sum(state["per_minute"]) == 2
    assert state["hot_slides"][0] == {
        "document_id": dp["id"],
        "page": 9,
        "count": 2,
        "heading": "Knapsack: running time",
    }

    heat = (await client.get(f"/api/courses/{course_id}/dashboard", headers=prof)).json()["heatmap"]
    slide9 = next(p for h in heat if h["document_id"] == dp["id"] for p in h["pages"] if p["page"] == 9)
    assert slide9["live"] == 2
