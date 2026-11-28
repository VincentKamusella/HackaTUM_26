async def test_misconceptions_from_failed_exercises(client, student, student2, prof, course_id):
    for headers in (student, student2):
        ex = (
            await client.post(f"/api/courses/{course_id}/exercises", headers=headers, json={"topic": "Mergesort"})
        ).json()
        for _ in range(3):
            await client.post(f"/api/exercises/{ex['id']}/hint", headers=headers)
        await client.post(f"/api/exercises/{ex['id']}/solution", headers=headers)

    assert (await client.get(f"/api/courses/{course_id}/misconceptions", headers=student)).status_code == 403
    items = (await client.get(f"/api/courses/{course_id}/misconceptions", headers=prof)).json()
    merge = next(i for i in items if i["topic"] == "Mergesort")
    assert merge["source"] == "exercises" and "without an own solution" in merge["text"]


async def test_digest_json_html_and_send_without_smtp(client, prof, course_id):
    d = (await client.get(f"/api/courses/{course_id}/digest", headers=prof)).json()
    assert d["course"].startswith("IN0007") and "top_problems" in d and "pending" in d

    token = prof["Authorization"].split()[1]
    page = await client.get(f"/api/courses/{course_id}/digest.html", params={"token": token})
    assert page.status_code == 200 and "weekly digest" in page.text and "<script" not in page.text

    res = await client.post(f"/api/courses/{course_id}/digest/send", headers=prof, json={"to": "prof@example.org"})
    assert res.status_code == 501
    bad = await client.post(f"/api/courses/{course_id}/digest/send", headers=prof, json={"to": "not-an-email"})
    assert bad.status_code == 422
