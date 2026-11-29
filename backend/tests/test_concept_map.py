"""Concept map: spec validation, offline diagnosis of the three learner paths, closing a gap."""

import copy

import pytest
from pydantic import ValidationError

from app.seed import ads_map, thermo
from app.services.concept_map import MapSpec
from tests.conftest import login


def _spec(**changes):
    spec = copy.deepcopy(ads_map.CONCEPT_MAP)
    spec.update(changes)
    return spec


def test_seed_maps_are_valid():
    for raw in (ads_map.CONCEPT_MAP, thermo.CONCEPT_MAP):
        spec = MapSpec.model_validate(raw)
        assert any(n.kind == "atom" and n.check for n in spec.nodes)


@pytest.mark.parametrize(
    "bad",
    [
        {"edges": [["master_theorem", "nope"]]},  # unknown node
        {"edges": [["logarithms", "master_theorem"], ["master_theorem", "logarithms"]]},  # cycle
        {"edges": [["eval_log_b_a", "logarithms"]]},  # atom with a child
        {"links": [{"task": 1, "part": "a", "nodes": ["missing"]}]},  # link to an unknown node
    ],
)
def test_invalid_specs_are_rejected(bad):
    with pytest.raises(ValidationError):
        MapSpec.model_validate(_spec(**bad))


def test_duplicate_keys_rejected():
    spec = _spec()
    spec["nodes"].append(dict(spec["nodes"][0]))
    with pytest.raises(ValidationError):
        MapSpec.model_validate(spec)


async def _task_id(client, headers, course_id, number):
    tasks = (await client.get(f"/api/courses/{course_id}/exam-practice", headers=headers)).json()
    return next(t["id"] for t in tasks if t["number"] == number)


async def _diagnose(client, headers, task_id, sample):
    res = await client.post(
        f"/api/exam-tasks/{task_id}/diagnose", headers=headers, data={"text": sample["text"], "label": sample["part"]}
    )
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.parametrize("number", [1, 4])
async def test_three_learner_paths(client, course_id, number):
    headers = await login(client, "chris")
    task_id = await _task_id(client, headers, course_id, number)
    by_path = {s["path"]: s for s in ads_map.SAMPLES[number]}

    correct = await _diagnose(client, headers, task_id, by_path["correct"])
    assert correct["status"] == "correct" and not correct["findings"]

    slip = await _diagnose(client, headers, task_id, by_path["slip"])
    assert slip["findings"][0]["error_type"] == "slip" and slip["next_node"] is None

    gap = await _diagnose(client, headers, task_id, by_path["gap"])
    first = gap["findings"][0]
    assert first["error_type"] in ("gap", "misconception") and not first["uncertain"]
    path = [p["title"] for p in first["path"]]
    assert first["path"][-1]["kind"] == "atom" and len(path) >= 3
    assert gap["next_node"] == first["node_id"]


async def test_gap_shows_on_map_and_check_closes_it(client, course_id):
    headers = await login(client, "ben")
    task_id = await _task_id(client, headers, course_id, 1)
    sample = next(s for s in ads_map.SAMPLES[1] if s["path"] == "gap")
    node_id = (await _diagnose(client, headers, task_id, sample))["next_node"]

    nodes = {
        n["id"]: n for n in (await client.get(f"/api/courses/{course_id}/concept-map", headers=headers)).json()["nodes"]
    }
    assert nodes[node_id]["state"] == "gap"
    assert any(n["state"] == "affected" and n["kind"] == "topic" for n in nodes.values())

    wrong = (await client.post(f"/api/concepts/{node_id}/check", headers=headers, json={"answer": "3"})).json()
    assert not wrong["correct"]
    right = (
        await client.post(f"/api/concepts/{node_id}/check", headers=headers, json={"answer": "2, since 3^2 = 9"})
    ).json()
    assert right["correct"] and right["state"] == "mastered"

    nodes = (await client.get(f"/api/courses/{course_id}/concept-map", headers=headers)).json()["nodes"]
    assert not any(n["state"] in ("gap", "affected") for n in nodes)


async def test_staff_sees_anonymous_counts_only(client, course_id, prof):
    data = (await client.get(f"/api/courses/{course_id}/concept-map", headers=prof)).json()
    assert all("students_with_gap" in n for n in data["nodes"])


async def test_photo_needs_claude_offline(client, course_id, student):
    task_id = await _task_id(client, student, course_id, 1)
    res = await client.post(
        f"/api/exam-tasks/{task_id}/diagnose",
        headers=student,
        files={"file": ("x.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )
    assert res.status_code == 503


async def test_research_needs_claude_offline(client, course_id, prof):
    bundle = {"course": "ADS", "topics": [{"title": "Sorting"}]}
    res = await client.post(f"/api/courses/{course_id}/concept-map/research", headers=prof, json=bundle)
    assert res.status_code == 503


async def test_map_carries_progress_shared_parents_and_slide_sources(client, course_id, student):
    data = (await client.get(f"/api/courses/{course_id}/concept-map", headers=student)).json()
    nodes = {n["key"]: n for n in data["nodes"]}
    assert data["course"]["total"] == len(data["nodes"])
    topic = nodes["runtime_analysis"]
    assert topic["progress"]["total"] > 1 and topic["id"] in data["roots"]
    # a shared foundation lists every node that needs it
    assert {p["title"] for p in nodes["logarithms"]["also_in"]} == {"Master theorem", "Input size and complexity"}
    detail = (await client.get(f"/api/concepts/{nodes['eval_log_b_a']['id']}", headers=student)).json()
    assert detail["sources"] and detail["sources"][0]["page"] == 5


async def test_map_lists_exam_subtasks_for_the_filter(client, course_id, student):
    data = (await client.get(f"/api/courses/{course_id}/concept-map", headers=student)).json()
    labels = {t["label"]: t for t in data["tasks"]}
    assert {"1a", "4a"} <= set(labels) and labels["1a"]["task_id"] and labels["1a"]["nodes"]
    assert all("self_rating" in n for n in data["nodes"])


async def test_self_rating_sets_the_state_and_a_check_answer_proves_it(client, course_id):
    headers = await login(client, "chris")
    nodes = {n["key"]: n for n in (await client.get(f"/api/courses/{course_id}/concept-map", headers=headers)).json()["nodes"]}
    node_id = nodes["min_extraction"]["id"]
    assert (await client.post(f"/api/concepts/{node_id}/rate", headers=headers, json={"rating": "maybe"})).status_code == 422
    for rating, state in (("not_yet", "gap"), ("partly", "partly"), ("got_it", "mastered")):
        res = await client.post(f"/api/concepts/{node_id}/rate", headers=headers, json={"rating": rating})
        assert res.status_code == 200 and res.json()["state"] == state and res.json()["proven"] is False
        detail = (await client.get(f"/api/concepts/{node_id}", headers=headers)).json()
        assert detail["self_rating"] == rating and detail["state"] == state
    # "No idea" marks the topics above as affected, like a diagnosed gap
    await client.post(f"/api/concepts/{node_id}/rate", headers=headers, json={"rating": "not_yet"})
    data = (await client.get(f"/api/courses/{course_id}/concept-map", headers=headers)).json()
    parent = next(p for p, c in data["edges"] if c == node_id)
    assert next(n for n in data["nodes"] if n["id"] == parent)["state"] == "affected"
    # self-assessed "Got it" is not proven; a right check answer is (offline: the seed's accept pattern)
    await client.post(f"/api/concepts/{node_id}/rate", headers=headers, json={"rating": "got_it"})
    res = await client.post(f"/api/concepts/{node_id}/check", headers=headers, json={"answer": "b"})
    assert res.json()["correct"] is True
    assert (await client.get(f"/api/concepts/{node_id}", headers=headers)).json()["proven"] is True
    # leave chris as he was for the other tests
    from sqlalchemy import delete, select

    from app.database.connection import SessionLocal
    from app.models import ConceptState, User

    async with SessionLocal() as db:
        chris = select(User.id).where(User.username == "chris").scalar_subquery()
        await db.execute(delete(ConceptState).where(ConceptState.node_id == node_id, ConceptState.user_id == chris))
        await db.commit()


async def test_detail_explains_from_slides_and_shows_where_the_gap_came_from(client, course_id):
    headers = await login(client, "anna")
    task_id = await _task_id(client, headers, course_id, 4)
    sample = next(s for s in ads_map.SAMPLES[4] if s["path"] == "gap")
    node_id = (await _diagnose(client, headers, task_id, sample))["next_node"]
    detail = (await client.get(f"/api/concepts/{node_id}", headers=headers)).json()
    assert detail["explanation"]["text"] and detail["explanation"]["engine"] == "offline"
    assert detail["explanation"]["sources"]  # Dijkstra slides exist in the seed
    upload = next(e for e in detail["evidence"] if e["source"] == "upload")
    assert upload["task"] == 4 and upload["step_text"] and upload["explanation"]


async def test_got_it_on_a_level_marks_everything_below(client, student2, course_id):
    """Got it on a foundation, concept or exam topic covers the whole branch below; the other ratings do not."""

    async def the_map():
        data = (await client.get(f"/api/courses/{course_id}/concept-map", headers=student2)).json()
        kids: dict[int, list[int]] = {}
        for p, c in data["edges"]:
            kids.setdefault(p, []).append(c)
        return {n["id"]: n for n in data["nodes"]}, kids

    def below(kids, start):
        seen, todo = set(), [start]
        while todo:
            for c in kids.get(todo.pop(), []):
                if c not in seen:
                    seen.add(c)
                    todo.append(c)
        return seen

    nodes, kids = await the_map()
    before = {i: (n["state"], n["self_rating"]) for i, n in nodes.items()}
    concept = next(i for i, n in nodes.items() if n["kind"] == "concept" and below(kids, i))
    branch = below(kids, concept)

    # "No idea" stays on the node itself
    res = await client.post(f"/api/concepts/{concept}/rate", headers=student2, json={"rating": "not_yet"})
    assert res.json()["also"] == []
    nodes, _ = await the_map()
    assert all(nodes[i]["self_rating"] == before[i][1] for i in branch)

    res = await client.post(f"/api/concepts/{concept}/rate", headers=student2, json={"rating": "got_it"})
    also = set(res.json()["also"])
    assert res.status_code == 200 and also and also <= branch  # proven nodes keep their proof and are left out
    nodes, _ = await the_map()
    assert all(nodes[i]["state"] == "mastered" for i in branch | {concept})
    assert all(nodes[i]["self_rating"] == "got_it" for i in also | {concept})
    outside = set(nodes) - branch - {concept}
    assert all(nodes[i]["self_rating"] == before[i][1] for i in outside)  # nothing outside the branch is rated


async def test_reset_sets_only_my_own_map_back(client, student, student2, course_id):
    async def touched(headers):
        data = (await client.get(f"/api/courses/{course_id}/concept-map", headers=headers)).json()
        return [n["id"] for n in data["nodes"] if n["state"] != "unknown" or n["self_rating"]], data["nodes"][0]["id"]

    _, node = await touched(student)
    await client.post(f"/api/concepts/{node}/rate", headers=student, json={"rating": "got_it"})
    await client.post(f"/api/concepts/{node}/rate", headers=student2, json={"rating": "partly"})
    mine, _ = await touched(student)
    assert mine
    res = await client.post(f"/api/courses/{course_id}/concept-map/reset", headers=student)
    assert res.status_code == 200 and res.json()["reset"] >= 1
    assert (await touched(student))[0] == []
    assert node in (await touched(student2))[0]  # the other student keeps their map
