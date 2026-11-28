async def test_tutor_is_rate_limited(client, student2, course_id):
    for _ in range(20):
        res = await client.post(
            f"/api/courses/{course_id}/tutor/ask", headers=student2, json={"question": "Was ist Quicksort?"}
        )
        assert res.status_code == 200
    res = await client.post(
        f"/api/courses/{course_id}/tutor/ask", headers=student2, json={"question": "Was ist Quicksort?"}
    )
    assert res.status_code == 429 and int(res.headers["retry-after"]) > 0
