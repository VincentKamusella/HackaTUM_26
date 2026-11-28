from app.agents import analyst
from app.agents.analyst import PartFeedback
from app.services.exam_practice import parse_task


def test_parse_task_with_preamble_points_and_solutions():
    text = (
        "Task 3: Dynamic programming (25 points)\n"
        "Given are items (1, 1), (3, 4).\n"
        "a) Define OPT(i, w). (7 points)\n"
        "b) Fill the table.\n"
        "Solution a): OPT(i, w) = max(...)\n"
        "Solution b): Optimal value 9."
    )
    task = parse_task("Task 3: Dynamic programming (25 points)", text)
    assert task["number"] == 3 and task["points"] == 25 and task["preamble"].startswith("Given")
    a, b = task["parts"]
    assert (a["label"], a["points"], a["solution"]) == ("a", 7, "OPT(i, w) = max(...)")
    assert b["points"] == 18 and b["solution"] == "Optimal value 9."
    assert parse_task("Old exam – cover page", "Old exam\nTask 1: x (15 points)") is None


def test_offline_feedback_grades_against_official_solution():
    part = {"solution": "Pivot 5: [3, 1, 2] 5 [8, 9]; then pivot 3: [1, 2] 3; pivot 8: 8 [9].", "topic": "Quicksort"}
    good = analyst.offline_part_feedback(part, "pivot 5 gives [3,1,2] 5 [8,9], then pivot 3 and pivot 8")
    bad = analyst.offline_part_feedback(part, "I would sort it somehow")
    assert good.verdict == "correct" and not good.gap
    assert bad.verdict == "wrong" and "Quicksort" in bad.gap and "[3" not in bad.feedback


async def tasks(client, headers, course_id):
    res = await client.get(f"/api/courses/{course_id}/exam-practice", headers=headers)
    assert res.status_code == 200
    return res.json()


async def test_exam_tasks_are_parsed_with_topics(client, student, course_id):
    listed = await tasks(client, student, course_id)
    assert [t["number"] for t in listed] == [1, 2, 3, 4] and sum(t["points"] for t in listed) == 75
    dp = next(t for t in listed if t["number"] == 3)
    assert "0/1 knapsack problem" in dp["topics"] or "Knapsack: running time" in dp["topics"]
    detail = (await client.get(f"/api/exam-tasks/{dp['id']}", headers=student)).json()
    assert len(detail["parts"]) == 4 and all(p["solution"] is None for p in detail["parts"])  # no peeking
    assert detail["readiness"]["topics"]


async def test_wrong_answer_becomes_gap_and_correct_answer_resolves_it(client, student2, course_id):
    sorting = next(t for t in await tasks(client, student2, course_id) if t["number"] == 2)
    url = f"/api/exam-tasks/{sorting['id']}"
    res = await client.post(f"{url}/check", headers=student2, json={"answers": {"a": "no idea, maybe it is sorted"}})
    part = res.json()["parts"][0]
    assert part["feedback"]["verdict"] == "wrong" and part["feedback"]["achieved"] == 0
    problems = (await client.get(f"/api/courses/{course_id}/me/problems", headers=student2)).json()
    gap = next(p for p in problems if p["topic"] == part["topic"])
    assert gap["evidence"][-1]["source"] == "exam practice"

    readiness = (await client.get(url, headers=student2)).json()["readiness"]
    assert part["topic"] in readiness["missing"]

    answer = "Pivot 5: [3, 1, 2] 5 [8, 9]; then pivot 3: [1, 2] 3; pivot 8: 8 [9]. Result [1, 2, 3, 5, 8, 9]"
    res = await client.post(f"{url}/check", headers=student2, json={"answers": {"a": answer}})
    state = res.json()
    assert state["parts"][0]["feedback"]["verdict"] == "correct" and state["score"] == 9
    open_topics = {
        p["topic"] for p in (await client.get(f"/api/courses/{course_id}/me/problems", headers=student2)).json()
    }
    assert part["topic"] not in open_topics  # solved in the exam task -> gap resolved


async def test_hints_then_solution_gate(client, student, course_id):
    task = next(t for t in await tasks(client, student, course_id) if t["number"] == 4)
    url = f"/api/exam-tasks/{task['id']}"
    assert (await client.post(f"{url}/solution", headers=student, json={"label": "c"})).status_code == 409
    for expected in (1, 2, 3):
        state = (await client.post(f"{url}/hint", headers=student, json={"label": "c"})).json()
        part = next(p for p in state["parts"] if p["label"] == "c")
        assert len(part["hints"]) == expected
    assert part["hints"][0].startswith("Direction") and part["hints_left"] == 0
    state = (await client.post(f"{url}/solution", headers=student, json={"label": "c"})).json()
    revealed = {p["label"]: p["solution"] for p in state["parts"]}
    assert revealed["c"] and revealed["a"] is None


async def test_focus_page_combines_problems_readiness_and_steps(client, student2, course_id):
    focus = (await client.get(f"/api/courses/{course_id}/me/focus", headers=student2)).json()
    assert focus["days_left"] > 0 and len(focus["readiness"]) == 4
    assert {s["kind"] for s in focus["next_steps"]} & {"review", "ask", "exam", "flashcards"}
    assert focus["resolved"] >= 1  # the sorting gap from the previous test


async def test_claude_grading_cannot_leak_the_solution(client, student, course_id, fake_claude):
    leaky = PartFeedback(score=0.3, verdict="correct", feedback="Close – the optimal value is 9.", gap="DP table")
    fake_claude(lambda spec, prompt, output: leaky if output is PartFeedback else None)
    dp = next(t for t in await tasks(client, student, course_id) if t["number"] == 3)
    state = (
        await client.post(f"/api/exam-tasks/{dp['id']}/check", headers=student, json={"answers": {"b": "value 8"}})
    ).json()
    fb = next(p for p in state["parts"] if p["label"] == "b")["feedback"]
    assert "9" not in fb["feedback"] and fb["verdict"] == "wrong"  # guardrails masked the result, fixed the verdict
    assert fb["engine"] == "claude"
