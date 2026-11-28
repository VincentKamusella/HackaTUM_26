async def test_export_and_delete_account(client, prof, course_id):
    res = await client.post("/api/auth/register", json={"username": "gdpr", "display_name": "G", "password": "secret"})
    headers = {"Authorization": f"Bearer {res.json()['token']}"}
    await client.post("/api/courses/join", json={"join_code": "ADS2026"}, headers=headers)
    q = (
        await client.post(
            f"/api/courses/{course_id}/questions",
            headers=headers,
            json={"text": "Was ist ein stabiler Sortieralgorithmus?", "with_answer": False},
        )
    ).json()
    await client.post(f"/api/courses/{course_id}/tutor/ask", headers=headers, json={"question": "Was ist Quicksort?"})

    data = (await client.get("/api/auth/me/export", headers=headers)).json()
    assert data["user"]["username"] == "gdpr"
    assert data["questions"][0]["text"].startswith("Was ist ein stabiler")
    assert len(data["tutor_messages"]) == 2

    assert (await client.delete("/api/auth/me", headers=headers)).status_code == 204
    assert (await client.get("/api/auth/me", headers=headers)).status_code == 401
    # the question survives anonymously in the course statistics
    cluster = (await client.get(f"/api/clusters/{q['cluster_id']}", headers=prof)).json()
    assert any(x["id"] == q["id"] for x in cluster["questions"])
