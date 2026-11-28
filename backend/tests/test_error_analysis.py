"""Error-analysis agent: calculator, mechanism simulation, scenes, verification, map growth, routes."""

import copy

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.agents.calc import CalcError, Calculator
from app.agents.demo_cases import CASES, TM_SCENE
from app.agents.error_analysis import AnalysisOut, _numbers_from_sheet
from app.agents.harness import RunContext
from app.agents.scene import Scene, SceneError, compile_scene
from app.agents.verify import CheckSpec, verify
from app.database.connection import SessionLocal
from app.models import ConceptNode, Course, ExamTask, User
from tests.conftest import login


def _sheet(case: str) -> Calculator:
    calc = Calculator()
    for name, expr, unit, source in CASES[case][1]:
        calc.define(name, expr, unit, source)
    return calc


# --- calculator -------------------------------------------------------------------------------------------


def test_calc_symbolic_and_units():
    calc = _sheet("kinematics")
    assert calc.quantities["omega_2"].display()["symbolic"] == "omega_1/2"
    assert calc.equal("v_D", "v_D_ratio")
    assert not calc.equal("v_B", "v_B_student")


def test_calc_numeric_thermo():
    calc = _sheet("thermodynamics")
    assert calc.quantities["T_H4"].display()["text"] == "565.9"
    assert calc.quantities["w_t"].display()["text"] == "568.3"


@pytest.mark.parametrize(
    ("name", "expr", "unit"),
    [
        ("x", "omega_1+r", "m"),  # adding unlike dimensions
        ("y", "v_B", "m"),  # wrong declared unit
        ("z", "__import__('os')", "1"),  # code injection
        ("w", "foo*2", "1"),  # unknown name
        ("q", "Integer(3)", "1"),  # sympy internals are not reachable
        ("k", "sin(r)", "1"),  # function of a dimensional value
        ("u", "2", "furlong"),  # unknown unit
    ],
)
def test_calc_rejects(name, expr, unit):
    calc = _sheet("kinematics")
    with pytest.raises(CalcError):
        calc.define(name, expr, unit)


# --- mechanism and scenes ---------------------------------------------------------------------------------


def test_gear_scene_simulates_true_velocities():
    calc = _sheet("kinematics")
    compiled = compile_scene(Scene.model_validate(TM_SCENE), calc)
    panel = compiled["panels"][0]
    assert panel["dof"] == 1 and len(panel["frames"]) > 50
    t0 = panel["t0"]
    assert t0["omega"]["d2"] == pytest.approx(0.5, rel=1e-6)  # ω₂ = ω₁/2 with ω₁ = 1
    assert t0["omega"]["l3"] == pytest.approx(0.1, rel=1e-6)
    assert t0["speed"]["P4"] == pytest.approx(0.4, rel=1e-6)
    vectors = {v["id"]: v for v in panel["vectors"]}
    student, correct = vectors["vB_student"]["frames"][0], vectors["vB"]["frames"][0]
    assert (student[0] ** 2 + student[1] ** 2) ** 0.5 == pytest.approx(2 * (correct[0] ** 2 + correct[1] ** 2) ** 0.5)


def _broken(update):
    scene = copy.deepcopy(TM_SCENE)
    update(scene)
    return scene


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: s["panels"][0]["points"][2].update(x="2.2*r*cos(-0.349)"),  # contact point off both rims
        lambda s: s["panels"][0]["joints"].pop(),  # block 4 loose: 2 degrees of freedom
        lambda s: s["beats"][1]["show"].append("nope"),  # unknown element
        lambda s: s["beats"][1]["values"].append("v_X"),  # value not on the sheet
        lambda s: s["panels"][0]["vectors"][0].update(calc="v_unknown"),
    ],
)
def test_scene_problems_are_reported(mutate):
    with pytest.raises(SceneError):
        compile_scene(Scene.model_validate(_broken(mutate)), _sheet("kinematics"))


def test_scene_schema_rejects_missing_fields_and_wrong_types():
    with pytest.raises(ValidationError):
        Scene.model_validate(_broken(lambda s: s["panels"][0].pop("joints")))
    with pytest.raises(ValidationError):
        Scene.model_validate(_broken(lambda s: s["panels"][0]["bodies"][1].update(shape="triangle")))
    with pytest.raises(ValidationError):
        Scene.model_validate(_broken(lambda s: s.update(beats=[])))


def test_isentropic_line_needs_equal_entropy():
    scene = copy.deepcopy(CASES["thermodynamics"][3])
    scene["panels"][1]["lines"][1].update(kind="isentropic")  # the real expansion is not isentropic
    with pytest.raises(SceneError, match="isentropic"):
        compile_scene(Scene.model_validate(scene), _sheet("thermodynamics"))


# --- verification -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("case", ["kinematics", "thermodynamics"])
def test_demo_cases_verify(case):
    task, sheet, analysis, scene, checks = CASES[case]
    calc = _sheet(case)
    compiled = compile_scene(Scene.model_validate(scene), calc)
    sim = next((p.get("t0") for p in compiled["panels"] if p.get("kind") == "mechanism"), None)
    report = verify([CheckSpec(**c) for c in checks], calc, compiled["sample"], sim, analysis["key_values"])
    assert report["verified"], report["failed"]
    assert report["student_refuted"]


def test_dependent_paths_do_not_count():
    calc = _sheet("kinematics")
    report = verify([CheckSpec(kind="paths_agree", a="v_D", b="omega_2")], calc, {}, None, ["v_D"])
    assert not report["verified"]
    assert "not independent" in report["checks"][0]["detail"]


def test_simulation_catches_a_wrong_reference_solution():
    calc = _sheet("kinematics")
    calc.define("omega_3_wrong", "omega_1/5", "rad/s", "path 1")
    compiled = compile_scene(Scene.model_validate(TM_SCENE), calc)
    sim = compiled["panels"][0]["t0"]
    check = CheckSpec(kind="simulation", a="omega_3_wrong", element="l3", measure="omega_abs")
    report = verify([check], calc, compiled["sample"], sim, ["omega_3_wrong"])
    assert not report["verified"]


def test_student_value_must_really_be_wrong():
    calc = _sheet("kinematics")
    compiled = compile_scene(Scene.model_validate(TM_SCENE), calc)
    sim = compiled["panels"][0]["t0"]
    # claiming the CORRECT value is wrong fails the check
    check = CheckSpec(kind="simulation", a="v_B", element="B", measure="speed", expect="fails")
    assert not verify([check], calc, compiled["sample"], sim, [])["checks"][0]["passed"]


async def test_malformed_check_is_reported_but_not_kept():
    from app.agents.error_analysis import ChecksIn, _run_checks

    ctx = RunContext(db=None, course=None)
    ctx.data.update(calc=_sheet("kinematics"))
    bad = CheckSpec(kind="official", a="v_B", b="v_D")  # v_D is not an official value
    good = CheckSpec(kind="paths_agree", a="v_D", b="v_D_ratio")
    results = await _run_checks(ctx, ChecksIn(checks=[bad, good]))
    assert results[0]["invalid"] and "not recorded" in results[0]["detail"]
    assert ctx.data["checks"] == [good]


async def test_numbers_guardrail_flags_invented_numbers():
    calc = _sheet("thermodynamics")
    ctx = RunContext(db=None, course=None)
    ctx.data.update(calc=calc, source_text="T3 = 850 K, eta_s = 0.7")
    ok = AnalysisOut(status="error", steps=[], why_right="The real outlet is 565.9 K, not 444.1 K.")
    assert (await _numbers_from_sheet(ctx, ok)).passed
    bad = AnalysisOut(status="error", steps=[], why_right="The real outlet is 612 K.")
    result = await _numbers_from_sheet(ctx, bad)
    assert not result.passed and "612" in result.detail


# --- routes and map growth --------------------------------------------------------------------------------


async def _thermo_id() -> int:
    async with SessionLocal() as db:
        return await db.scalar(select(Course.id).where(Course.title == "Thermodynamics I"))


async def test_demo_route_offline_places_root_cause(client):
    headers = await login(client, "chris")
    cid = await _thermo_id()
    res = await client.post(f"/api/courses/{cid}/analyses/demo/thermodynamics", headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["verified"] and data["status"] == "error"
    assert data["analysis"]["category"] == "wrong_assumption"
    assert [p for p in data["scene"]["panels"] if p["kind"] == "diagram"]
    assert data["node_id"] and data["path"]
    assert data["path"][0]["kind"] == "topic"
    again = await client.get(f"/api/analyses/{data['id']}", headers=headers)
    assert again.status_code == 200
    other = await client.get(f"/api/analyses/{data['id']}", headers=await login(client, "anna"))
    assert other.status_code == 403


async def test_proposed_node_visible_to_owner_and_staff_only(client):
    cid = await _thermo_id()
    chris, anna, prof = await login(client, "chris"), await login(client, "anna"), await login(client, "prof")
    data = (await client.post(f"/api/courses/{cid}/analyses/demo/thermodynamics", headers=chris)).json()
    node_id = data["node_id"]
    async with SessionLocal() as db:
        node = await db.get(ConceptNode, node_id)
        proposed = node.status == "proposed"
    if not proposed:
        pytest.skip("the root cause matched an existing node")

    def ids(res):
        return {n["id"] for n in res.json()["nodes"]}

    own = await client.get(f"/api/courses/{cid}/concept-map", headers=chris)
    others = await client.get(f"/api/courses/{cid}/concept-map", headers=anna)
    staff = await client.get(f"/api/courses/{cid}/concept-map", headers=prof)
    assert node_id in ids(own) and node_id in ids(staff)
    assert node_id not in ids(others)
    assert others.json()["nodes"], "a proposed node must not empty the map for other students"
    queue = (await client.get(f"/api/courses/{cid}/concept-proposals", headers=prof)).json()
    assert any(p["id"] == node_id for p in queue)
    assert (await client.get(f"/api/courses/{cid}/concept-proposals", headers=anna)).status_code == 403
    res = await client.post(f"/api/courses/{cid}/concept-proposals/{node_id}", headers=prof, json={"action": "confirm"})
    assert res.status_code == 200 and res.json()["status"] == "confirmed"
    assert node_id in ids(await client.get(f"/api/courses/{cid}/concept-map", headers=anna))


async def test_second_student_adds_evidence_not_a_duplicate(client):
    cid = await _thermo_id()
    first = (await client.post(f"/api/courses/{cid}/analyses/demo/thermodynamics",
                               headers=await login(client, "ben"))).json()
    second = (await client.post(f"/api/courses/{cid}/analyses/demo/thermodynamics",
                                headers=await login(client, "anna"))).json()
    assert first["node_id"] == second["node_id"]


async def test_free_upload_needs_claude_offline(client, student, course_id):
    res = await client.post(f"/api/courses/{course_id}/analyses", headers=student,
                            data={"task_text": "Find v.", "text": "v = 3"})
    assert res.status_code == 503


async def test_latest_analysis_per_task(client):
    """Links from the map: the student's newest analysis of a task, 404 for others or without one."""
    from app.models.analysis import ErrorAnalysis

    cid = await _thermo_id()
    async with SessionLocal() as db:
        task_id = await db.scalar(select(ExamTask.id).where(ExamTask.course_id == cid).order_by(ExamTask.id).limit(1))
        chris = await db.scalar(select(User.id).where(User.username == "chris"))
        db.add(ErrorAnalysis(user_id=chris, course_id=cid, task_id=task_id, status="error", verified=True))
        await db.commit()
    chris_h, anna_h = await login(client, "chris"), await login(client, "anna")
    url = f"/api/courses/{cid}/analyses/latest?task_id={task_id}"
    res = await client.get(url, headers=chris_h)
    assert res.status_code == 200 and res.json()["status"] == "error"
    assert (await client.get(url, headers=anna_h)).status_code == 404
