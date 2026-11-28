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


async def test_self_rating_is_stored_but_does_not_close_a_gap(client, course_id):
    headers = await login(client, "chris")
    nodes = {n["key"]: n for n in (await client.get(f"/api/courses/{course_id}/concept-map", headers=headers)).json()["nodes"]}
    node_id = nodes["min_extraction"]["id"]
    assert (await client.post(f"/api/concepts/{node_id}/rate", headers=headers, json={"rating": "maybe"})).status_code == 422
    res = await client.post(f"/api/concepts/{node_id}/rate", headers=headers, json={"rating": "got_it"})
    assert res.status_code == 200
    detail = (await client.get(f"/api/concepts/{node_id}", headers=headers)).json()
    assert detail["self_rating"] == "got_it" and detail["state"] != "mastered"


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
