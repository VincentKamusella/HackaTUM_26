from app.services.exam_service import classify_bloom, coverage_matrix


def test_classify_bloom_by_operator_verbs():
    assert classify_bloom("Definieren Sie das Teilproblem") == "remember"
    assert classify_bloom("Führen Sie Quicksort auf [5, 3, 8] aus") == "apply"
    assert classify_bloom("Zeigen Sie an einem Beispiel, dass Dijkstra falsch rechnet") == "analyze"
    assert classify_bloom("Erklären Sie den Begriff pseudopolynomiell") == "understand"


def test_coverage_matrix_marks_gaps():
    objectives = ["Wir können Mergesort und Quicksort analysieren", "Wir kennen kürzeste Wege"]
    tasks = [{"title": "Quicksort", "statement": "Quicksort ausführen", "bloom_level": "apply", "objective_index": 0}]
    cov = coverage_matrix(tasks, objectives)
    assert cov["cells"] == {"0": {"apply": [1]}}
    assert cov["uncovered"] == ["Wir kennen kürzeste Wege"]


async def test_mock_exam_offline(client, prof, student, course_id):
    assert (await client.post(f"/api/courses/{course_id}/materials/exam", headers=student)).status_code == 403
    res = await client.post(f"/api/courses/{course_id}/materials/exam", headers=prof, json={"duration_minutes": 60})
    assert res.status_code == 201
    exam = res.json()
    c = exam["content"]
    assert exam["kind"] == "exam" and exam["status"] == "draft"
    assert len(c["tasks"]) >= 4 and c["total_points"] >= 60 and c["duration_minutes"] == 60
    assert {t["bloom_level"] for t in c["tasks"]} >= {"apply", "analyze"}
    assert c["coverage"]["objectives"] and c["coverage"]["cells"]
    assert all("Übungsblatt 6" not in t.get("source", "") for t in c["tasks"])  # graded homework excluded
    objectives = c["coverage"]["objectives"]
    by_title = {t["title"]: objectives[t["objective_index"]] for t in c["tasks"] if t["objective_index"] is not None}
    assert "Quicksort" in by_title["Aufgabe 2: Sortieren"]
    assert by_title["Aufgabe 4: Kürzeste Wege"] == "Kürzeste Wege"  # lecture without a Lernziele slide


async def test_tutorial_sheet_from_clusters(client, prof, student, course_id):
    await client.post(
        f"/api/courses/{course_id}/questions",
        headers=student,
        json={"text": "Wie funktioniert die Partition bei Quicksort?", "with_answer": False},
    )
    sheet = (await client.post(f"/api/courses/{course_id}/materials/tutorial", headers=prof)).json()
    c = sheet["content"]
    assert c["tasks"] and all(len(t["hints"]) == 3 for t in c["tasks"])
    assert sum(step["minutes"] for step in c["plan"]) <= 120
    assert c["plan"][-1]["start"] + c["plan"][-1]["minutes"] == sum(s["minutes"] for s in c["plan"])
