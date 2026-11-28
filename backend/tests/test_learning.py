from datetime import date

from app.services.learning_service import heuristic_edges, sm2


def test_sm2_schedule():
    ease, interval, reps = sm2(2.5, 0, 0, 4)
    assert (interval, reps) == (1.0, 1)
    ease, interval, reps = sm2(ease, interval, reps, 5)
    assert interval == 6.0
    ease2, interval2, reps2 = sm2(ease, interval, reps, 1)
    assert reps2 == 0 and interval2 < 1 and ease2 < ease


def test_heuristic_edges_follow_term_mentions():
    topics = [
        {"name": "Dynamische Programmierung", "document_id": 1},
        {"name": "Dijkstra-Algorithmus", "document_id": 2},
        {"name": "Bellman-Ford", "document_id": 2},
    ]
    texts = [
        "",
        "Greedy mit Prioritätswarteschlange",
        "Bellman-Ford ist selbst ein dynamische Programmierung Algorithmus",
    ]
    edges = heuristic_edges(topics, texts)
    assert (0, 2) in edges and (1, 2) in edges


async def test_flashcards_generated_and_reviewed(client, student, course_id):
    data = (await client.get(f"/api/courses/{course_id}/flashcards/due", headers=student)).json()
    assert data["stats"]["total"] >= 20 and data["cards"]
    card = data["cards"][0]
    assert "_____" in card["front"] and card["new"] is True
    res = (await client.post(f"/api/flashcards/{card['id']}/review", headers=student, json={"grade": 5})).json()
    assert res["repetitions"] == 1 and res["interval_days"] == 1.0
    again = (
        await client.get(f"/api/courses/{course_id}/flashcards/due", params={"limit": 500}, headers=student)
    ).json()
    assert card["id"] not in {c["id"] for c in again["cards"]}
    assert again["stats"]["learned"] >= 1


async def test_knowledge_map_and_missing_foundation(client, student, course_id):
    data = (await client.get(f"/api/courses/{course_id}/knowledge-map", headers=student)).json()
    nodes = {n["name"]: n for n in data["nodes"]}
    assert "Bellman-Ford" in nodes and nodes["Bellman-Ford"]["prerequisites"]
    assert all(0 <= n["mastery"] <= 1 for n in nodes.values())
    # rebuilding is idempotent (same ids)
    again = (await client.get(f"/api/courses/{course_id}/knowledge-map", headers=student)).json()
    assert [n["id"] for n in again["nodes"]] == [n["id"] for n in data["nodes"]]


async def test_study_plan_until_exam(client, student, course_id):
    plan = (await client.get(f"/api/courses/{course_id}/study-plan", headers=student)).json()
    assert plan["days_left"] > 0 and plan["days"]
    assert plan["days"][-1]["mock_exam"] is True
    learned = [t["name"] for d in plan["days"] for t in d["learn"]]
    assert len(learned) == len(set(learned)) == plan["topics_open"]
    assert date.fromisoformat(plan["days"][0]["date"]) <= date.fromisoformat(plan["exam_date"])
