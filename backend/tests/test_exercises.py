from app.services import exercise_service, llm
from app.services.agent_service import ExerciseDraft
from app.services.exercise_service import level_delta, lexical_grade, make_cloze


def test_cloze_prefers_technical_terms():
    idf = {"relax": 3.0, "edg": 2.0, "negativ": 2.5, "cycl": 3.5, "improv": 4.0}
    text, word = make_cloze("Detects negative cycles: if something still improves", idf)
    assert word == "cycles" and "_____" in text  # "improves" occurs once only, "something" is generic
    assert make_cloze("Detects negative cycles", idf, {"negativ"})[1] == "negative"  # heading vocabulary wins


def test_level_delta_rules():
    assert level_delta(True, 0, False) > level_delta(True, 2, False) > 0
    assert level_delta(False, 3, True) < level_delta(False, 1, False) < 0


def test_lexical_grade_cloze_uses_blanks_only():
    solution = "1. Relax – Relax all edges\n2. cycles – Detects negative cycles"
    assert lexical_grade(solution, "relax and cycles")["correct"] is True
    assert lexical_grade(solution, "no idea")["correct"] is False


async def test_topics_have_exam_relevance(client, student, course_id):
    topics = (await client.get(f"/api/courses/{course_id}/exercises/topics", headers=student)).json()
    names = {t["name"]: t for t in topics}
    assert "Learning goals" not in names  # overview slides are not practice topics
    assert names["Master theorem"]["exam_relevance"] > names["Top-down: memoization"]["exam_relevance"]
    assert all(t["level"] == 2.0 for t in topics)


async def test_hints_are_graduated_and_solution_gated(client, student, course_id):
    ex = (
        await client.post(f"/api/courses/{course_id}/exercises", headers=student, json={"topic": "Bellman-Ford"})
    ).json()
    assert ex["hints"] == [] and ex["solution"] is None and ex["hints_total"] == 3
    assert (await client.post(f"/api/exercises/{ex['id']}/solution", headers=student)).status_code == 409

    for expected in (1, 2, 3):
        state = (await client.post(f"/api/exercises/{ex['id']}/hint", headers=student)).json()
        assert len(state["hints"]) == expected
    assert state["hints"][0].startswith("Direction") and state["hints"][2].startswith("First step")

    state = (await client.post(f"/api/exercises/{ex['id']}/solution", headers=student)).json()
    assert state["solution"] and state["level"] == 1.5  # needed everything -> easier next time


async def test_correct_answer_raises_level_once(client, student2, course_id):
    ex = (
        await client.post(f"/api/courses/{course_id}/exercises", headers=student2, json={"topic": "Bellman-Ford"})
    ).json()
    answer = {"answer": "Relax all edges, negative edge weights, negative cycles"}
    first = (await client.post(f"/api/exercises/{ex['id']}/check", headers=student2, json=answer)).json()
    assert first["correct"] is True and first["level"] == 2.75 and first["solution"]
    again = (await client.post(f"/api/exercises/{ex['id']}/check", headers=student2, json=answer)).json()
    assert again["level"] == 2.75  # no double counting

    # higher level -> exam-style task next time
    harder = (
        await client.post(f"/api/courses/{course_id}/exercises", headers=student2, json={"topic": "Bellman-Ford"})
    ).json()
    assert harder["difficulty"] >= 3


async def test_exercises_are_private(client, student, student2, course_id):
    ex = (await client.post(f"/api/courses/{course_id}/exercises", headers=student, json={"topic": "Quicksort"})).json()
    assert (await client.get(f"/api/exercises/{ex['id']}", headers=student2)).status_code == 404


async def test_claude_exercise_path(client, student, course_id, monkeypatch):
    async def fake_structured(system, prompt, schema, **kwargs):
        assert schema is ExerciseDraft and "difficulty" in prompt
        return ExerciseDraft(
            title="t",
            statement="New task",
            hints=["a", "b", "c"],
            solution="s",
            difficulty=9,
            bloom_level="apply",
            source_refs=["S1"],
        )

    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(exercise_service.llm, "enabled", lambda: True)
    monkeypatch.setattr("app.services.agent_service.llm.structured", fake_structured)
    ex = (await client.post(f"/api/courses/{course_id}/exercises", headers=student, json={"topic": "Mergesort"})).json()
    assert ex["statement"] == "New task" and ex["difficulty"] == 5  # clamped
