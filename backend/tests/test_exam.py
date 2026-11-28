from app.services.exam_service import classify_bloom, coverage_matrix


def test_classify_bloom_by_operator_verbs():
    assert classify_bloom("Define the subproblem") == "remember"
    assert classify_bloom("Run Quicksort on [5, 3, 8]") == "apply"
    assert classify_bloom("Show with an example that Dijkstra computes wrong distances") == "analyze"
    assert classify_bloom("Explain the term pseudo-polynomial") == "understand"


def test_coverage_matrix_marks_gaps():
    objectives = ["We can analyse Mergesort and Quicksort", "We know shortest paths"]
    tasks = [{"title": "Quicksort", "statement": "Run Quicksort", "bloom_level": "apply", "objective_index": 0}]
    cov = coverage_matrix(tasks, objectives)
    assert cov["cells"] == {"0": {"apply": [1]}}
    assert cov["uncovered"] == ["We know shortest paths"]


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
    assert all("Exercise sheet 6" not in t.get("source", "") for t in c["tasks"])  # graded homework excluded
    objectives = c["coverage"]["objectives"]
    by_title = {t["title"]: objectives[t["objective_index"]] for t in c["tasks"] if t["objective_index"] is not None}
    assert "Quicksort" in by_title["Task 2: Sorting"]
    assert by_title["Task 4: Shortest paths"] == "Shortest Paths"  # lecture without a learning goals slide


async def test_tutorial_sheet_from_clusters(client, prof, student, course_id):
    await client.post(
        f"/api/courses/{course_id}/questions",
        headers=student,
        json={"text": "How does partitioning work in Quicksort?", "with_answer": False},
    )
    sheet = (await client.post(f"/api/courses/{course_id}/materials/tutorial", headers=prof)).json()
    c = sheet["content"]
    assert c["tasks"] and all(len(t["hints"]) == 3 for t in c["tasks"])
    assert sum(step["minutes"] for step in c["plan"]) <= 120
    assert c["plan"][-1]["start"] + c["plan"][-1]["minutes"] == sum(s["minutes"] for s in c["plan"])
