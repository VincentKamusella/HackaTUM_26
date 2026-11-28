"""Error-analysis agent: finds the exact wrong step, explains it on the student's own example,
verifies its own reference solution, places the root cause on the concept map (growing it when needed)
and builds an animation of the example.

Pipeline (Claude mode)
1. read      the task and the student's solution are transcribed twice, independently; differences in
             numbers are returned as questions ("does it say 2a or 2r?") instead of being guessed.
2. analyse   a harnessed tool loop: the agent puts every given and every result on the calculation sheet
             (calc.py: units, no free-typed numbers), builds the scene (scene.py, mechanism simulated by
             mechanism.py) and runs checks (verify.py) until they pass.
3. blind     a second solver that never sees the student's solution or the analysis computes the key
             results again; they must match the sheet.
4. verify    all checks are evaluated by the backend; a correct value is "verified" only with an
             independent confirmation (second path, official solution, simulation or the blind solver).
5. place     the root cause goes to the deepest existing node, or a new proposed node is created
             (services/concept_growth.py). Unverified analyses never claim an atom-level gap.
Offline mode serves the two worked demo cases in demo_cases.py through the same steps 4 and 5.
"""

import asyncio
import base64
import logging
import re
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import analyst, harness
from app.agents.calc import CalcError, Calculator, numbers_in
from app.agents.demo_cases import CASES
from app.agents.domain_profiles import guess_subject, profile
from app.agents.harness import AgentSpec, Guardrail, GuardrailResult, RunContext, Tool
from app.agents.scene import Scene, SceneError, compile_scene
from app.agents.tools import SEARCH_EXAM_TASKS, SEARCH_LECTURE
from app.agents.verify import CheckSpec, run_check, verify
from app.models import Course, ExamTask
from app.models.analysis import ErrorAnalysis
from app.services import concept_growth, llm
from app.services import concept_map as cm

log = logging.getLogger(__name__)

MIN_CONFIDENCE = 0.6
SOURCES = ("task", "table", "student", "official", "path 1", "path 2", "path 3", "reference")
Category = Literal[
    "gap", "misconception", "slip", "follow_on", "wrong_assumption", "wrong_table_value", "units", "reading"
]


# --- tools -----------------------------------------------------------------------------------------------


class CalcIn(BaseModel):
    name: str = Field(description="Identifier, e.g. v_B, omega_2, T_H4s (letters, digits, _)")
    expression: str = Field(
        description="Empty for a symbolic given; a number for a numeric given (in `unit`); otherwise an "
        "expression over earlier names with + - * / ^ ( ) sqrt sin cos tan asin acos atan exp log pi"
    )
    unit: str = Field(description="e.g. m, m/s, rad/s, K, kPa, kJ/kg, kJ/(kg K), 1 for dimensionless")
    source: Literal["task", "table", "student", "official", "path 1", "path 2", "path 3", "reference"]
    meaning: str = Field("", description="For key results: what it is, with sign convention, e.g. "
                         "'net work done BY the system over one cycle (positive outward)'")


class CalcBatchIn(BaseModel):
    entries: list[CalcIn] = Field(min_length=1, max_length=30)


class NoIn(BaseModel):
    pass


class MapIn(BaseModel):
    query: str = Field("", description="Optional filter words; empty lists the whole map")


class ChecksIn(BaseModel):
    checks: list[CheckSpec] = Field(min_length=1, max_length=20)


def _calc(ctx: RunContext) -> Calculator:
    return ctx.data.setdefault("calc", Calculator())


async def _calculate(ctx: RunContext, args: CalcBatchIn) -> list[dict]:
    calc, out = _calc(ctx), []
    for e in args.entries:
        try:
            out.append({"ok": True, **calc.define(e.name, e.expression, e.unit, e.source).display()})
            if e.meaning.strip():
                ctx.data.setdefault("meanings", {})[e.name] = e.meaning.strip()[:200]
        except CalcError as exc:
            out.append({"ok": False, "name": e.name, "error": str(exc)})
    return out


async def _sheet(ctx: RunContext, _: NoIn) -> list[dict]:
    return _calc(ctx).sheet()


async def _map_nodes(ctx: RunContext, args: MapIn) -> list[dict]:
    g = await cm.graph(ctx.db, ctx.course.id)
    words = [w for w in re.findall(r"\w+", args.query.lower()) if len(w) > 2]
    out = []
    for n in g.nodes.values():
        if n.status not in ("confirmed", "proposed"):
            continue
        text = f"{n.title} {n.description}".lower()
        if words and not any(w in text for w in words):
            continue
        out.append(
            {
                "key": n.key,
                "title": n.title,
                "kind": n.kind,
                "status": n.status,
                "parents": [g.nodes[p].key for p in g.parents[n.id]],
                "known_mistakes": [m.get("label", "") for m in n.misconceptions][:3],
            }
        )
    return out[:120]


async def _test_scene(ctx: RunContext, args: Scene) -> dict:
    try:
        compiled = compile_scene(args, _calc(ctx))
    except SceneError as exc:
        return {"ok": False, "problems": exc.problems}
    ctx.data["scene"], ctx.data["scene_compiled"] = args, compiled
    sim = next((p.get("t0") for p in compiled["panels"] if p.get("kind") == "mechanism"), None)
    return {"ok": True, "simulated_at_t0": sim, "sample": compiled["sample"]}


async def _run_checks(ctx: RunContext, args: ChecksIn) -> list[dict]:
    compiled = ctx.data.get("scene_compiled") or {}
    sim = next((p.get("t0") for p in compiled.get("panels", []) if p.get("kind") == "mechanism"), None)
    sample = compiled.get("sample", {})
    stored: list[CheckSpec] = ctx.data.setdefault("checks", [])
    results = []
    for c in args.checks:
        r = run_check(c, _calc(ctx), sample, sim)
        if r.get("invalid"):  # malformed check: report it so the agent can fix it, but do not keep it
            r["detail"] += " (check not recorded; fix it and run it again)"
            results.append(r)
            continue
        if not any(s.model_dump() == c.model_dump() for s in stored):
            stored.append(c)
        results.append(r)
    return results


CALCULATE = Tool(
    "calculate",
    "Put givens and results on the calculation sheet. Every number you show must be on it. Units are checked.",
    CalcBatchIn,
    _calculate,
)
SHEET = Tool("show_sheet", "Show the calculation sheet.", NoIn, _sheet)
MAP_NODES = Tool("map_nodes", "List concept-map nodes (key, title, kind, parents, known mistakes).", MapIn, _map_nodes)
TEST_SCENE = Tool(
    "test_scene",
    "Validate the animation scene. Mechanisms are simulated from their joints; returns problems or the simulated "
    "velocities in the drawn position.",
    Scene,
    _test_scene,
)
RUN_CHECKS = Tool(
    "run_checks",
    "Run verification checks on the sheet (paths_agree, official, simulation, sanity). They are kept and "
    "re-evaluated at the end.",
    ChecksIn,
    _run_checks,
)


# --- output and guardrails -----------------------------------------------------------------------------


class StepOut(BaseModel):
    n: int = Field(ge=1)
    text: str = Field(description="The student's step, transcribed")
    verdict: Literal["correct", "wrong", "follow_on", "unclear"]


class NewNode(BaseModel):
    title: str = Field(description="Atomic skill, e.g. 'Rolling without slip: equal contact-point speed'")
    description: str
    parent: str = Field(description="Key of the existing node that needs this skill")
    reason: str = Field(description="Why the parent needs it")
    typical_mistake: str
    check_question: str
    check_answer: str


class AnalysisOut(BaseModel):
    status: Literal["error", "correct", "unclear"]
    steps: list[StepOut]
    error_step: int | None = None
    category: Category | None = None
    student_did: str = Field("", description="What the student did in that step, with their numbers")
    hidden_assumption: str = Field("", description="The thought behind it, as the student would think it")
    why_wrong: str = Field("", description="Why this thought fails, on the student's own example")
    why_right: str = Field("", description="Why the correct approach works, on the same example")
    correct_step: str = Field("", description="Only the corrected step, not the full solution")
    consequences: list[int] = Field(default_factory=list, description="Later steps that are only follow-on errors")
    values: list[str] = Field(default_factory=list, description="Sheet names shown next to the explanation")
    key_values: list[str] = Field(default_factory=list, description="Correct-path results that must be verified")
    node_key: str | None = Field(None, description="Deepest existing node that explains the root cause")
    new_node: NewNode | None = Field(None, description="Only if no existing node fits")
    confidence: float = Field(0.0, ge=0.0, le=1.0)


TEXT_FIELDS = ("student_did", "hidden_assumption", "why_wrong", "why_right", "correct_step")


async def _numbers_from_sheet(ctx: RunContext, out: AnalysisOut) -> GuardrailResult:
    """Every number in the explanation appears on the sheet or in the task/student text (no invented values)."""
    calc = _calc(ctx)
    allowed = [abs(v) for v in numbers_in(ctx.data.get("source_text", ""))]
    for q in calc.quantities.values():
        d = q.display()
        if d.get("value") is not None:
            allowed.append(abs(d["value"]))
        allowed += [abs(v) for v in numbers_in(d.get("symbolic") or "")]
        allowed += [abs(v) for v in numbers_in(q.expr)]

    def known(x: float) -> bool:
        if abs(x) <= 10 and float(x).is_integer():  # step numbers, factors like 2r, 70 % → 0.7 handled below
            return True
        return any(abs(abs(x) - a) <= 0.006 * max(abs(x), a, 1e-9) or abs(abs(x) / 100 - a) < 1e-6 for a in allowed)

    unknown = sorted({x for f in TEXT_FIELDS for x in numbers_in(getattr(out, f)) if not known(x)})
    ctx.data["unsupported_numbers"] = unknown
    if not unknown:
        return GuardrailResult(True, "every number comes from the sheet or the task")
    return GuardrailResult(False, f"numbers not on the sheet: {unknown}")


async def _valid_node(ctx: RunContext, out: AnalysisOut) -> GuardrailResult:
    g = await cm.graph(ctx.db, ctx.course.id)
    keys = {n.key for n in g.nodes.values() if n.status in ("confirmed", "proposed")}
    if out.node_key and out.node_key not in keys:
        return GuardrailResult(False, f"unknown node '{out.node_key}' dropped", out.model_copy(update={"node_key": None}))
    return GuardrailResult(True, "node key exists" if out.node_key else "no existing node chosen")


async def _values_on_sheet(ctx: RunContext, out: AnalysisOut) -> GuardrailResult:
    calc = _calc(ctx)
    missing = [v for v in [*out.values, *out.key_values] if v not in calc.quantities]
    if not missing:
        return GuardrailResult(True, "all shown values are on the sheet")
    keep = {"values": [v for v in out.values if v in calc.quantities],
            "key_values": [v for v in out.key_values if v in calc.quantities]}
    return GuardrailResult(False, f"dropped values not on the sheet: {missing}", out.model_copy(update=keep))


async def _step_scope(_: RunContext, out: AnalysisOut) -> GuardrailResult:
    if len(out.correct_step) <= 400:
        return GuardrailResult(True, "only the wrong step is corrected")
    return GuardrailResult(False, "correct step shortened", out.model_copy(update={"correct_step": out.correct_step[:400]}))


GUARDRAILS = [
    Guardrail("numbers_from_sheet", "Every number shown was computed on the sheet or stands in the task.",
              _numbers_from_sheet),
    Guardrail("values_on_sheet", "Shown values are sheet entries.", _values_on_sheet),
    Guardrail("valid_node", "The map node exists.", _valid_node),
    Guardrail("step_scope", "Only the wrong step is corrected, not the whole task.", _step_scope),
]

SYSTEM = (
    "You are the error-analysis agent of a university course, a domain expert and an exact exam corrector. "
    "A student uploaded a worked solution. Your job:\n"
    "1. Transcribed steps are given. Find the FIRST step where the student's reasoning goes wrong. Later steps "
    "that are only wrong because of it are follow_on.\n"
    "2. Name precisely what the student did (with their numbers), the hidden assumption behind it (the thought "
    "they had), why that thought fails ON THEIR EXAMPLE, and why the correct approach works on the same example. "
    "Correct only that step, do not write out the rest of the solution.\n"
    "3. NEVER write a number you did not put on the sheet with `calculate`. Enter all givens (source task/table), "
    "the student's values (source student), the official values if given (source official) and your results "
    "(path 1). Give every key result a `meaning` with its sign convention, and use ONE sign convention "
    "throughout. Compute every key result a second time along an independent route (path 2) that does not reuse "
    "path-1 results.\n"
    "4. Build the animation scene of exactly this example and call test_scene until it passes. Then call "
    "run_checks: paths_agree for each key value, official only if an official solution was given, "
    "simulation for mechanisms, sanity "
    "rules, and an expect='fails' check that shows the student's value is really wrong. If the checks show the "
    "student is right, say status 'correct'. If you cannot verify, say status 'unclear'.\n"
    "5. Place the root cause on the concept map (map_nodes): the deepest node that explains it. If no node "
    "fits, propose new_node under the right existing parent.\n"
    "Use the lecture's notation (search_lecture). Answer in English, short sentences, address the student as 'you'."
)


def spec(subject: str) -> AgentSpec:
    return AgentSpec(
        name="error_analyst",
        title="Error-analysis agent",
        purpose="Finds the exact wrong step in an uploaded solution, explains it on the student's example, "
        "verifies its own solution, places the cause on the concept map and animates the example.",
        system=f"{SYSTEM}\n\n{profile(subject)}",
        tools=[CALCULATE, SHEET, MAP_NODES, TEST_SCENE, RUN_CHECKS, SEARCH_LECTURE, SEARCH_EXAM_TASKS],
        guardrails=GUARDRAILS,
        max_steps=14,
        effort="high",
    )


# --- reading twice ------------------------------------------------------------------------------------------


class Transcript(BaseModel):
    task: str = Field(description="The task text with all givens, tables and a description of the figure")
    steps: list[str] = Field(description="The student's solution as numbered steps, verbatim")


READ_SYSTEM = (
    "Transcribe exactly. Task: all text, every given with its unit, every table value, and a precise description "
    "of the figure (positions, distances, supports, joints). Student solution: one entry per step, verbatim, "
    "formulas in plain text (omega_1, ^, sqrt). Do not correct anything."
)


def _file_blocks(files: list[tuple[bytes, str]]) -> list[dict]:
    blocks = []
    for data, media_type in files:
        kind = "document" if media_type == "application/pdf" else "image"
        blocks.append({"type": kind, "source": {"type": "base64", "media_type": media_type,
                                                "data": base64.b64encode(data).decode()}})
    return blocks


def reading_differences(a: Transcript, b: Transcript) -> list[dict]:
    """Numbers that the two independent readings disagree on, per step and in the task."""
    diffs = []
    pairs = [("task", a.task, b.task)] + [
        (f"step {i}", x, y) for i, (x, y) in enumerate(zip(a.steps, b.steps, strict=False), 1)
    ]
    for where, x, y in pairs:
        nx, ny = sorted(numbers_in(x)), sorted(numbers_in(y))
        if nx != ny:
            diffs.append({"where": where, "reading_1": x[:300], "reading_2": y[:300]})
    if len(a.steps) != len(b.steps):
        diffs.append({"where": "steps", "reading_1": f"{len(a.steps)} steps", "reading_2": f"{len(b.steps)} steps"})
    return diffs


async def read_twice(task_text: str, student_text: str, files: list[tuple[bytes, str]]) -> tuple[Transcript, list]:
    if not files:
        steps = [s for s in (re.sub(r"^\s*\d+[.)]\s*", "", ln).strip() for ln in student_text.splitlines()) if s]
        return Transcript(task=task_text, steps=steps), []
    prompt = f"KNOWN TASK TEXT (may be empty):\n{task_text}\n\nTYPED NOTES OF THE STUDENT (may be empty):\n{student_text}"
    blocks = _file_blocks(files)
    first, second = await asyncio.gather(
        llm.structured(READ_SYSTEM, prompt, Transcript, role="analyst", effort="medium", images=blocks),
        llm.structured(READ_SYSTEM + " Read slowly, character by character.", prompt, Transcript, role="analyst",
                       effort="medium", images=blocks),
    )
    if first is None:
        raise RuntimeError("Reading the upload needs Claude.")
    return first, reading_differences(first, second) if second else []


# --- blind second solver ------------------------------------------------------------------------------------


class BlindOut(BaseModel):
    entries: list[CalcIn] = Field(description="Your own sheet: givens and results, ending with the asked names")


async def blind_check(task_text: str, calc: Calculator, key_values: list[str], subject: str,
                      meanings: dict[str, str] | None = None) -> list[dict]:
    """A solver that never saw the student's work or the analysis recomputes the key values.

    It gets each value's name, unit and meaning (incl. sign convention), never how it was computed."""
    if not key_values or not llm.enabled():
        return []
    meanings = meanings or {}
    wanted = "\n".join(
        f"- {k} in {calc.quantities[k].unit}" + (f": {meanings[k]}" if meanings.get(k) else "") for k in key_values
    )
    out = await llm.structured(
        "Solve the task yourself, carefully, as an expert. Return a calculation sheet: every given (source task or "
        "table, empty expression for symbolic givens), then results as expressions over earlier names (source "
        "'path 3'). End with exactly the requested result names.\n\n" + profile(subject),
        f"TASK:\n{task_text}\n\nCOMPUTE:\n{wanted}",
        BlindOut,
        role="analyst",
        effort="high",
    )
    if out is None:
        return []
    blind = Calculator()
    results = []
    for e in out.entries:
        try:
            blind.define(e.name, e.expression, e.unit, e.source)
        except CalcError:
            continue
    for k in key_values:
        ok = False
        if k in blind.quantities:
            a, b = calc.quantities[k], blind.quantities[k]
            ok = cm_equal(a, b, calc, blind)
        results.append({"kind": "blind_solver", "a": k, "passed": ok,
                        "detail": "independent solver agrees" if ok else "independent solver disagrees or missing"})
    return results


def cm_equal(a, b, ca: Calculator, cb: Calculator) -> bool:
    """Compare quantities from two sheets: symbols are matched by name."""
    from sympy import simplify

    from app.agents.calc import values_equal

    if simplify(a.dim - b.dim) != 0:
        return False
    vb = b.value.subs({cb.symbols[n]: ca.symbols[n] for n in cb.symbols if n in ca.symbols})
    return values_equal(a.value, vb, list(ca.symbols.values()), rel=2e-3)


# --- placing on the map ------------------------------------------------------------------------------------


async def place(db: AsyncSession, course: Course, user_id: int, out: dict, verified: bool, evidence: str) -> dict:
    """Root cause → node (existing or proposed) → student state, tracked problem. Returns node info and path."""
    if out["status"] != "error" or out.get("category") in ("slip", "reading") or not verified:
        return {"node_id": None, "path": [], "proposed": False, "outcome": "not placed"}
    if out.get("confidence", 0) < MIN_CONFIDENCE:
        return {"node_id": None, "path": [], "proposed": False, "outcome": "confidence too low"}
    g = await cm.graph(db, course.id)
    node = next((n for n in g.nodes.values() if n.key == out.get("node_key")), None)
    outcome = "existing"
    if node is None and out.get("new_node"):
        nn = out["new_node"]
        try:
            node, outcome = await concept_growth.propose(
                db,
                course,
                title=nn["title"],
                description=nn["description"],
                parent=nn["parent"],
                reason=nn["reason"],
                typical_mistake=nn["typical_mistake"],
                check={"question": nn["check_question"], "answer": nn["check_answer"], "accept": []},
            )
        except (LookupError, ValueError) as exc:
            return {"node_id": None, "path": [], "proposed": False, "outcome": str(exc)}
        g = await cm.graph(db, course.id)
    if node is None:
        return {"node_id": None, "path": [], "proposed": False, "outcome": "no node"}
    await cm.set_state(db, course.id, user_id, node.id, "gap", source="error analysis", text=evidence)
    await analyst.record(
        db,
        user_id=user_id,
        course_id=course.id,
        topic=node.title,
        kind="misconception" if out.get("category") == "misconception" else "gap",
        description=out.get("hidden_assumption") or out.get("why_wrong", ""),
        source="error analysis",
        evidence=evidence,
        refs=[],
        weight=0.2,
    )
    path = [{"id": i, "title": g.nodes[i].title, "kind": g.nodes[i].kind, "status": g.nodes[i].status}
            for i in g.path_to_root(node.id)]
    return {"node_id": node.id, "path": path, "proposed": node.status == "proposed", "outcome": outcome}


# --- entry points --------------------------------------------------------------------------------------------


def _persist(db: AsyncSession, **kw) -> ErrorAnalysis:
    row = ErrorAnalysis(**kw)
    db.add(row)
    return row


def result_json(row: ErrorAnalysis) -> dict:
    return {
        "id": row.id,
        "engine": row.engine,
        "status": row.status,
        "subject": row.subject,
        "task": row.task_text,
        "steps": row.steps,
        "reading": row.reading,
        "analysis": row.analysis,
        "sheet": row.sheet,
        "checks": row.checks,
        "verified": row.verified,
        "scene": row.scene,
        "scene_problems": row.scene_problems,
        "node_id": row.node_id,
        "path": row.path,
        "node_proposed": row.node_proposed,
    }


async def analyse_demo(db: AsyncSession, course: Course, user_id: int, case: str) -> dict:
    """Offline: one of the worked demo cases, through the same verification and map placement."""
    if case not in CASES:
        raise LookupError(f"unknown demo case '{case}'")
    task, sheet, analysis, scene, checks = CASES[case]
    calc = Calculator()
    for name, expr, unit, source in sheet:
        calc.define(name, expr, unit, source)
    problems: list[str] = []
    try:
        compiled = compile_scene(Scene.model_validate(scene), calc)
    except SceneError as exc:
        compiled, problems = {}, exc.problems
    sim = next((p.get("t0") for p in compiled.get("panels", []) if p.get("kind") == "mechanism"), None)
    report = verify([CheckSpec(**c) for c in checks], calc, compiled.get("sample", {}), sim, analysis["key_values"])
    out = {**analysis, "values": [calc.quantities[v].display() for v in analysis["values"]]}
    out["new_node"] = {
        "title": analysis["node_title"],
        "description": analysis["why_right"],
        "parent": analysis["node_parent_hint"],
        "reason": analysis["hidden_assumption"],
        "typical_mistake": analysis["hidden_assumption"],
        "check_question": analysis["check_question"],
        "check_answer": analysis["check_answer"],
    }
    g = await cm.graph(db, course.id)
    match, score = concept_growth.best_match(g, analysis["node_title"], analysis["why_right"])
    if match and score >= concept_growth.DUPLICATE:
        out["node_key"] = match.key
    steps = [{"n": i, "text": s, "verdict": "wrong" if i == analysis["error_step"] else
              ("follow_on" if i in analysis["consequences"] else "correct")}
             for i, s in enumerate((ln[3:] for ln in task["student"].splitlines()), 1)]
    evidence = f"{task['title']}: {analysis['student_did']}"
    placed = await place(db, course, user_id, out, report["verified"], evidence)
    row = _persist(
        db, user_id=user_id, course_id=course.id, engine="offline", status=analysis["status"], subject=task["subject"],
        task_text=task["text"], steps=steps, reading=[], analysis=out, sheet=calc.sheet(), checks=report,
        verified=report["verified"], scene=compiled, scene_problems=problems, node_id=placed["node_id"],
        path=placed["path"], node_proposed=placed["proposed"],
    )
    await db.commit()
    return {**result_json(row), "placement": placed["outcome"]}


async def analyse(
    db: AsyncSession,
    course: Course,
    user_id: int,
    *,
    task: ExamTask | None = None,
    task_text: str = "",
    student_text: str = "",
    files: list[tuple[bytes, str]] | None = None,
) -> dict:
    """Claude mode: read twice, analyse with tools, blind re-solve, verify, place, animate."""
    if not llm.enabled():
        raise RuntimeError("The error-analysis agent needs Claude. Offline, try the demo cases.")
    files = files or []
    official = ""
    if task is not None:
        task_text = f"Task {task.number}: {task.title}\n{task.preamble}\n" + "\n".join(
            f"{p['label']}) {p['text']}" for p in task.parts
        )
        official = "\n".join(f"{p['label']}) {p.get('solution', '')}" for p in task.parts)
    transcript, reading = await read_twice(task_text, student_text, files)
    subject = guess_subject(transcript.task)
    ctx = RunContext(db=db, course=course, user_id=user_id)
    ctx.data["source_text"] = transcript.task + "\n" + "\n".join(transcript.steps)
    prompt = (
        f"TASK:\n{transcript.task}\n\n"
        + (f"OFFICIAL SOLUTION (enter its values with source 'official'):\n{official}\n\n" if official else "")
        + "STUDENT SOLUTION:\n" + "\n".join(f"{i}) {s}" for i, s in enumerate(transcript.steps, 1))
    )
    content = [*_file_blocks(files), {"type": "text", "text": prompt}] if files else prompt

    async def no_offline(_: RunContext) -> AnalysisOut:
        return AnalysisOut(status="unclear", steps=[StepOut(n=i, text=s, verdict="unclear")
                                                    for i, s in enumerate(transcript.steps, 1)])

    result = await harness.run(
        spec(subject), ctx, task="analyse_solution", prompt=content, output=AnalysisOut, offline=no_offline,
        summary=transcript.task[:200],
    )
    out: AnalysisOut = result.output
    calc = _calc(ctx)
    compiled = ctx.data.get("scene_compiled") or {}
    sim = next((p.get("t0") for p in compiled.get("panels", []) if p.get("kind") == "mechanism"), None)
    report = verify(ctx.data.get("checks", []), calc, compiled.get("sample", {}), sim, out.key_values)
    blind = await blind_check(transcript.task, calc, out.key_values, subject, ctx.data.get("meanings"))
    report["checks"] += blind
    # the blind solver is an independent route too: values it reproduces count as confirmed
    blind_ok = {b["a"] for b in blind if b["passed"]}
    report["unverified_values"] = [v for v in report["unverified_values"] if v not in blind_ok]
    report["verified"] = not report["failed"] and not report["unverified_values"] and bool(out.key_values)
    if any(not b["passed"] for b in blind):
        report["failed"] += [f"blind_solver {b['a']}: {b['detail']}" for b in blind if not b["passed"]]
        report["verified"] = False
    if ctx.data.get("unsupported_numbers"):
        report["failed"].append(f"numbers not on the sheet: {ctx.data['unsupported_numbers']}")
        report["verified"] = False
    if reading:
        report["verified"] = False  # ask the student first
    status = out.status if report["verified"] or out.status != "error" else "unclear"
    data = out.model_dump()
    data["values"] = [calc.quantities[v].display() for v in out.values if v in calc.quantities]
    data["guardrails"] = result.guardrails
    evidence = f"{transcript.task[:80]}: {out.student_did}"
    placed = await place(db, course, user_id, {**data, "status": out.status}, report["verified"], evidence)
    row = _persist(
        db, user_id=user_id, course_id=course.id, task_id=task.id if task else None, engine=result.engine,
        status=status, subject=subject, task_text=transcript.task, steps=[s.model_dump() for s in out.steps],
        reading=reading, analysis=data, sheet=calc.sheet(), checks=report, verified=report["verified"],
        scene=compiled, scene_problems=[] if compiled else ["no scene passed the checks"],
        node_id=placed["node_id"], path=placed["path"], node_proposed=placed["proposed"],
    )
    await db.commit()
    return {**result_json(row), "placement": placed["outcome"], "run_id": result.run_id}
