import numpy as np

from app.services.clustering_service import ClusterLabel, agglomerate

MEMO = [
    "When do I use memoization and when bottom-up?",
    "What is the difference between memoization and bottom-up?",
    "Is top-down with a memo faster than the bottom-up table?",
]
KNAPSACK = [
    "Why is the knapsack algorithm pseudo-polynomial?",
    "What exactly does pseudo-polynomial running time mean?",
]


async def ask(client, headers, course_id, text, **extra):
    res = await client.post(
        f"/api/courses/{course_id}/questions", headers=headers, json={"text": text, "with_answer": False, **extra}
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_agglomerate_merges_similar_vectors():
    v = np.array([[1, 0], [0.95, 0.31], [0, 1]], dtype=np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    assert sorted(map(sorted, agglomerate(v, 0.8))) == [[0, 1], [2]]


async def test_paraphrases_cluster_together_and_map_to_slide(client, student, student2, prof, course_id):
    memo = [await ask(client, h, course_id, t) for h, t in zip((student, student2, prof), MEMO, strict=True)]
    knap = [await ask(client, student, course_id, t) for t in KNAPSACK]
    memo_ids = {q["cluster_id"] for q in memo}
    knap_ids = {q["cluster_id"] for q in knap}
    assert len(memo_ids) == 1 and len(knap_ids) == 1 and memo_ids != knap_ids

    cluster = (await client.get(f"/api/clusters/{knap_ids.pop()}", headers=prof)).json()
    assert cluster["reference"] == "Slide 9, Lecture 5"
    assert cluster["chapter"] == "Lecture 5: Dynamic Programming"
    assert cluster["exam_relevance"] > 0.3  # the old exam has a knapsack task
    assert len(cluster["questions"]) == 2 and all("author" not in q for q in cluster["questions"])
    assert cluster["title"]


async def test_problem_board_comments_are_anonymous(client, student, student2, prof, course_id):
    q = await ask(client, student, course_id, "Why is knapsack NP-hard although the DP is n times W?")
    cid = q["cluster_id"]
    board = (await client.get(f"/api/courses/{course_id}/clusters", headers=student2)).json()
    entry = next(c for c in board if c["id"] == cid)
    assert entry["sample_questions"] == []  # private questions never reach other students

    res = await client.post(f"/api/clusters/{cid}/comments", headers=student2, json={"text": "Same problem here!"})
    assert res.status_code == 201 and res.json()["author_label"] == "You"
    await client.post(f"/api/clusters/{cid}/comments", headers=prof, json={"text": "We will cover it on Monday."})

    detail = (await client.get(f"/api/clusters/{cid}", headers=student)).json()
    assert detail["questions"] == []
    labels = [c["author_label"] for c in detail["comments"]]
    assert labels[-2:] == ["Student", "Teaching team"]
    staff_view = (await client.get(f"/api/clusters/{cid}", headers=prof)).json()
    assert staff_view["questions"] and staff_view["comment_count"] >= 2

    own = detail["comments"][-2]["id"]
    assert (await client.delete(f"/api/comments/{own}", headers=student)).status_code == 403
    assert (await client.delete(f"/api/comments/{own}", headers=student2)).status_code == 204


async def test_dashboard_stats_heatmap_and_access(client, student, prof, course_id):
    docs = (await client.get(f"/api/courses/{course_id}/documents", headers=prof)).json()
    dp = next(d for d in docs if d["kind"] == "slides" and "Dynamic" in d["title"])
    await ask(
        client, student, course_id, "I do not get this slide about the running time", document_id=dp["id"], page=9
    )

    assert (await client.get(f"/api/courses/{course_id}/dashboard", headers=student)).status_code == 403
    data = (await client.get(f"/api/courses/{course_id}/dashboard", headers=prof)).json()
    assert data["stats"]["questions_total"] >= 5 and data["stats"]["questions_unanswered"] >= 1
    assert data["top_clusters"] and data["top_clusters"][0]["priority"] >= data["top_clusters"][-1]["priority"]
    dp_map = next(h for h in data["heatmap"] if h["document_id"] == dp["id"])
    slide9 = next(p for p in dp_map["pages"] if p["page"] == 9)
    assert slide9["questions"] >= 1 and slide9["heading"] == "Knapsack: running time"
    assert len(data["timeline"]) == 14 and data["timeline"][-1]["questions"] >= 5


async def test_addressed_cluster_and_recluster_keeps_comments(client, student, prof, course_id):
    clusters = (await client.get(f"/api/courses/{course_id}/clusters", headers=prof)).json()
    commented = next(c for c in clusters if c["comment_count"])
    target = next(c for c in clusters if c["id"] != commented["id"])
    res = await client.patch(f"/api/clusters/{target['id']}", headers=prof, json={"status": "addressed"})
    assert res.json()["status"] == "addressed"
    open_ids = {c["id"] for c in (await client.get(f"/api/courses/{course_id}/clusters", headers=prof)).json()}
    assert target["id"] not in open_ids
    assert (await client.patch(f"/api/clusters/{target['id']}", headers=student, json={})).status_code == 403

    res = await client.post(f"/api/courses/{course_id}/clusters/recluster", headers=prof)
    assert res.status_code == 200 and res.json()["clusters"] >= 1
    after = (
        await client.get(f"/api/courses/{course_id}/clusters", params={"include_addressed": True}, headers=prof)
    ).json()
    assert any(c["id"] == target["id"] and c["status"] == "addressed" for c in after)
    assert sum(c["comment_count"] for c in after if c["status"] == "open") >= commented["comment_count"]


async def test_assistant_labels_cluster(client, student, prof, course_id, fake_claude):
    label = ClusterLabel(
        title="Dijkstra & negative edges according to Anna",
        summary="s",
        learning_objective="lo",
        misconception="Dijkstra always works",
    )
    calls = fake_claude(lambda spec, prompt, output: label if output is ClusterLabel else None)
    q = await ask(client, student, course_id, "Why does Dijkstra fail with negative edges?")
    assert any(c["agent"] == "assistant" and "Questions and comments:" in c["prompt"] for c in calls)
    cluster = (await client.get(f"/api/clusters/{q['cluster_id']}", headers=prof)).json()
    assert cluster["title"] == "Dijkstra & negative edges according to a student"  # anonymity guardrail
    assert cluster["misconception"] == "Dijkstra always works"


async def test_out_of_scope_question_stays_unmapped(client, student, prof, course_id):
    q = await ask(client, student, course_id, "How do I bake sourdough bread in the oven?")
    cluster = (await client.get(f"/api/clusters/{q['cluster_id']}", headers=prof)).json()
    assert cluster["reference"] is None and cluster["document_id"] is None  # not pinned to a random slide
    assert "bread" in cluster["title"].lower() or "sourdough" in cluster["title"].lower()
