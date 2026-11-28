import numpy as np

from app.services import clustering_service, llm
from app.services.clustering_service import ClusterLabel, agglomerate

MEMO = [
    "Wann nehme ich Memoization und wann bottom-up?",
    "Was ist der Unterschied zwischen Memoization und Bottom-up?",
    "Ist top-down mit Memo schneller als die Tabelle bottom-up?",
]
KNAPSACK = [
    "Warum ist der Rucksack-Algorithmus pseudopolynomiell?",
    "Was heißt pseudopolynomielle Laufzeit genau?",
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
    assert cluster["reference"] == "Folie 9, Vorlesung 5"
    assert cluster["chapter"] == "Vorlesung 5: Dynamische Programmierung"
    assert cluster["exam_relevance"] > 0.3  # the old exam has a knapsack task
    assert len(cluster["questions"]) == 2 and all("author" not in q for q in cluster["questions"])
    assert cluster["title"]


async def test_dashboard_stats_heatmap_and_access(client, student, prof, course_id):
    docs = (await client.get(f"/api/courses/{course_id}/documents", headers=prof)).json()
    dp = next(d for d in docs if d["kind"] == "slides" and "Dynamische" in d["title"])
    await ask(client, student, course_id, "", is_marker=True, document_id=dp["id"], page=9)

    assert (await client.get(f"/api/courses/{course_id}/dashboard", headers=student)).status_code == 403
    data = (await client.get(f"/api/courses/{course_id}/dashboard", headers=prof)).json()
    assert data["stats"]["questions_total"] >= 5 and data["stats"]["markers_total"] >= 1
    assert data["top_clusters"] and data["top_clusters"][0]["priority"] >= data["top_clusters"][-1]["priority"]
    dp_map = next(h for h in data["heatmap"] if h["document_id"] == dp["id"])
    slide9 = next(p for p in dp_map["pages"] if p["page"] == 9)
    assert slide9["markers"] >= 1 and slide9["heading"] == "Rucksack: Laufzeit"
    assert len(data["timeline"]) == 14 and data["timeline"][-1]["questions"] >= 5


async def test_addressed_cluster_and_recluster(client, prof, course_id):
    clusters = (await client.get(f"/api/courses/{course_id}/clusters", headers=prof)).json()
    target = clusters[0]
    res = await client.patch(f"/api/clusters/{target['id']}", headers=prof, json={"status": "addressed"})
    assert res.json()["status"] == "addressed"
    open_ids = {c["id"] for c in (await client.get(f"/api/courses/{course_id}/clusters", headers=prof)).json()}
    assert target["id"] not in open_ids

    res = await client.post(f"/api/courses/{course_id}/clusters/recluster", headers=prof)
    assert res.status_code == 200 and res.json()["clusters"] >= 1
    after = (
        await client.get(f"/api/courses/{course_id}/clusters", params={"include_addressed": True}, headers=prof)
    ).json()
    assert any(c["id"] == target["id"] and c["status"] == "addressed" for c in after)


async def test_llm_labels_cluster(client, student, prof, course_id, monkeypatch):
    async def fake_structured(system, prompt, schema, **kwargs):
        assert schema is ClusterLabel and "Fragen:" in prompt
        return ClusterLabel(
            title="Dijkstra & negative Kanten",
            summary="s",
            learning_objective="lo",
            misconception="Dijkstra funktioniert immer",
        )

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(clustering_service.llm, "structured", fake_structured)
    q = await ask(client, student, course_id, "Warum funktioniert Dijkstra nicht mit negativen Kanten?")
    cluster = (await client.get(f"/api/clusters/{q['cluster_id']}", headers=prof)).json()
    assert cluster["title"] == "Dijkstra & negative Kanten"
    assert cluster["misconception"] == "Dijkstra funktioniert immer"
