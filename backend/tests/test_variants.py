import random

from app.services.variant_service import grading_scheme, perturb_numbers


def test_perturb_keeps_task_numbers_and_labels():
    text = "Aufgabe 3: Rucksack\na) Gegenstände (1, 1), (3, 4), (5, 7) mit W = 7\nb) Laufzeit n^2?"
    out = perturb_numbers(text, random.Random(1))
    assert out.splitlines()[0] == "Aufgabe 3: Rucksack"
    assert out.splitlines()[1].startswith("a)") and "n^2" in out
    assert out != text
    numbers = [
        int(x)
        for x in perturb_numbers("Sortiere [5, 3, 8, 1, 9, 2]", random.Random(7)).strip("Sortiere []").split(", ")
    ]
    assert len(set(numbers)) == len(numbers)


def test_grading_scheme_splits_points():
    assert grading_scheme("a) x\nb) y", 10) == "a) 5 Punkte\nb) 5 Punkte"
    assert grading_scheme("ohne Teilaufgaben", 8) == "8 Punkte"


async def test_variants_offline(client, prof, student, course_id):
    assert (await client.get(f"/api/courses/{course_id}/exam-tasks", headers=student)).status_code == 403
    tasks = (await client.get(f"/api/courses/{course_id}/exam-tasks", headers=prof)).json()
    assert all(not t["heading"].startswith("Altklausur") for t in tasks)  # cover page is not a task
    knapsack = next(t for t in tasks if "Dynamische" in t["heading"] and not t["is_homework"])
    res = await client.post(
        f"/api/courses/{course_id}/materials/variants",
        headers=prof,
        json={"chunk_id": knapsack["chunk_id"], "count": 3},
    )
    assert res.status_code == 201
    m = res.json()
    assert m["kind"] == "exam" and len(m["content"]["tasks"]) == 3
    statements = {t["statement"] for t in m["content"]["tasks"]}
    assert len(statements) == 3  # really different variants
    assert all("Bewertung" in t["solution"] and t["points"] == 25 for t in m["content"]["tasks"])
    missing = await client.post(f"/api/courses/{course_id}/materials/variants", headers=prof, json={"chunk_id": 999999})
    assert missing.status_code == 404
