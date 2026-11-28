"""Animation scenes: a validated, structured description of the student's own example.

The agent writes a `Scene` (what is drawn and which explanation steps show what). `compile_scene`
checks it and turns it into frames for `frontend/js/scene.js`:
- every reference resolves, every value is a name on the calculation sheet (no free-typed numbers),
- mechanism panels are simulated from their joints (see `mechanism.py`); correct velocity vectors come
  from that simulation, not from the agent,
- diagram lines are checked (an isentropic line has constant s).
Problems come back as a list of sentences the agent can repair once.
"""

import math
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, Field

from app.agents.calc import CELSIUS, DL, DT, CalcError, Calculator, parse_unit, split_dims
from app.agents.mechanism import Body, Joint, Mechanism

Variant = Literal["neutral", "student", "correct"]


class SampleValue(BaseModel):
    name: str = Field(description="A symbolic given on the calculation sheet, e.g. a, r, omega_1")
    value: float = Field(description="Value in the given's unit, only used to draw and simulate")


# --- mechanism ------------------------------------------------------------------------------------


class PointSpec(BaseModel):
    id: str
    x: str = Field(description="x coordinate at t=0 as an expression over sheet names, e.g. '2*a'")
    y: str
    label: str | None = Field(None, description="Shown name; default the id, '' hides the point")


class BodySpec(BaseModel):
    id: str
    label: str = ""
    shape: Literal["disk", "bar", "block", "ground"]
    ref: str = Field(description="Reference point id (the centre for a disk)")
    points: list[str] = Field(description="All point ids fixed on this body, including ref")
    radius: str | None = Field(None, description="Disk radius as an expression, e.g. '2*r'")


class JointSpec(BaseModel):
    type: Literal["pin", "slider", "prismatic", "rolling"]
    a: str = Field(description="pin/slider/rolling: the body carrying the point or rolling disk; prismatic: the guide")
    b: str = Field(description="pin: other body; slider: body with the guide; rolling: other disk or ground")
    point: str | None = None
    guide: list[str] = Field(default_factory=list, description="Two point ids on the guiding body (slider, "
                             "prismatic, rolling on a line)")


class VectorSpec(BaseModel):
    id: str
    point: str
    body: str = Field(description="Body whose point velocity is meant")
    source: Literal["simulation", "calc"] = Field(
        description="simulation: true velocity from the solver; calc: a magnitude from the sheet (e.g. the "
        "student's wrong value)"
    )
    calc: str | None = Field(None, description="Sheet name of the magnitude when source is calc")
    angle_deg: float | None = Field(None, description="Direction for a calc vector; default: simulated direction")
    variant: Variant = "neutral"
    label: str = ""


class MechanismPanel(BaseModel):
    kind: Literal["mechanism"]
    id: str
    driver: str = Field(description="Driven body id")
    omega: str = Field(description="Driver angular velocity expression in rad/s, counter-clockwise positive, "
                       "e.g. '-omega_1' for clockwise")
    points: list[PointSpec]
    bodies: list[BodySpec]
    joints: list[JointSpec]
    vectors: list[VectorSpec] = Field(default_factory=list)


# --- process ----------------------------------------------------------------------------------------


class ComponentSpec(BaseModel):
    id: str
    type: Literal[
        "tank", "pump", "turbine", "compressor", "combustor", "nozzle", "heat_exchanger", "valve", "mixer",
        "splitter", "generic",
    ]
    label: str
    x: float = Field(ge=0, le=100)
    y: float = Field(ge=0, le=100, description="0 is the top")


class StreamSpec(BaseModel):
    id: str
    source: str = Field(description="Component id")
    target: str = Field(description="Component id")
    label: str = ""
    state: str | None = Field(None, description="State id shown on this stream")
    variant: Variant = "neutral"


class StateSpec(BaseModel):
    id: str
    label: str = Field(description="e.g. 'H4'")
    values: list[str] = Field(description="Sheet names shown for this state")


class ProcessPanel(BaseModel):
    kind: Literal["process"]
    id: str
    components: list[ComponentSpec]
    streams: list[StreamSpec]
    states: list[StateSpec] = Field(default_factory=list)


# --- diagram ----------------------------------------------------------------------------------------


class DiagramPoint(BaseModel):
    id: str
    label: str
    x: str = Field(description="Sheet name")
    y: str = Field(description="Sheet name")
    variant: Variant = "neutral"


class DiagramLine(BaseModel):
    id: str
    source: str = Field(description="Diagram point id")
    target: str
    kind: Literal["isentropic", "isobar", "isochor", "isotherm", "straight"]
    variant: Variant = "neutral"
    label: str = ""


class DiagramPanel(BaseModel):
    kind: Literal["diagram"]
    id: str
    x_label: str = Field(description="e.g. 's in kJ/(kg K)'")
    y_label: str
    points: list[DiagramPoint]
    lines: list[DiagramLine] = Field(default_factory=list)


Panel = Annotated[MechanismPanel | ProcessPanel | DiagramPanel, Field(discriminator="kind")]


class Beat(BaseModel):
    title: str
    text: str = Field(description="One or two sentences, on the student's own example")
    variant: Variant = "neutral"
    show: list[str] = Field(default_factory=list, description="Element ids that appear from this beat on")
    highlight: list[str] = Field(default_factory=list, description="Element ids emphasised in this beat")
    values: list[str] = Field(default_factory=list, description="Sheet names whose values are shown")


class Scene(BaseModel):
    title: str
    sample: list[SampleValue] = Field(default_factory=list)
    panels: list[Panel] = Field(min_length=1, max_length=2)
    beats: list[Beat] = Field(min_length=1, max_length=8)


# --- compilation --------------------------------------------------------------------------------------


class SceneError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def _num(calc: Calculator, expr: str, sample: dict[str, float], what: str, problems: list[str], dim=None) -> float:
    try:
        raw = calc._parse(expr)
        coeff, d = split_dims(raw)
        if dim is not None and d != dim and not (d == 1 and not raw.free_symbols):
            problems.append(f"{what}: '{expr}' has the wrong dimension")
        coeff = coeff.subs({calc.symbols[k]: v for k, v in sample.items() if k in calc.symbols})
        if coeff.free_symbols:
            problems.append(f"{what}: no sample value for {sorted(map(str, coeff.free_symbols))}")
            return 0.0
        return float(coeff)
    except (CalcError, TypeError) as exc:
        problems.append(f"{what}: {exc}")
        return 0.0


def _sheet_value(calc: Calculator, name: str, sample: dict[str, float]) -> float:
    """Value in the unit the sheet declares for it (°C stays °C), sample values filled in."""
    q = calc.quantities[name]
    si = calc.numeric(name, sample)
    if q.unit.strip() in CELSIUS:
        return si - 273.15
    return si / float(split_dims(parse_unit(q.unit))[0])


def _mechanism(p: MechanismPanel, calc: Calculator, sample: dict[str, float], problems: list[str]) -> dict:
    pts = {pt.id: (_num(calc, pt.x, sample, f"point {pt.id}", problems, DL),
                   _num(calc, pt.y, sample, f"point {pt.id}", problems, DL)) for pt in p.points}
    bodies: dict[str, Body] = {}
    for b in p.bodies:
        missing = [x for x in [b.ref, *b.points] if x not in pts]
        if missing:
            problems.append(f"body {b.id}: unknown points {missing}")
            continue
        radius = _num(calc, b.radius, sample, f"body {b.id} radius", problems, DL) if b.radius else None
        bodies[b.id] = Body(b.id, b.ref, list(dict.fromkeys([b.ref, *b.points])), radius, b.shape == "ground")
    if not any(b.ground for b in bodies.values()):
        problems.append("mechanism needs one body with shape 'ground'")
    joints = []
    for j in p.joints:
        if j.a not in bodies or j.b not in bodies:
            problems.append(f"{j.type} joint {j.a}–{j.b}: unknown body")
            continue
        if j.type in ("pin", "slider") and (not j.point or j.point not in bodies[j.a].points):
            problems.append(f"{j.type} joint {j.a}–{j.b}: point must be on body {j.a}")
            continue
        if j.type == "pin" and j.point not in bodies[j.b].points:
            problems.append(f"pin joint {j.a}–{j.b}: point {j.point} must also be listed on body {j.b}")
            continue
        guide_body = j.a if j.type == "prismatic" else j.b
        needs_guide = j.type in ("slider", "prismatic") or (j.type == "rolling" and not bodies[j.b].radius)
        if needs_guide and (len(j.guide) != 2 or any(g not in bodies[guide_body].points for g in j.guide)):
            problems.append(f"{j.type} joint {j.a}–{j.b}: guide needs two points of body {guide_body}")
            continue
        if j.type == "rolling" and not bodies[j.a].radius:
            problems.append(f"rolling joint {j.a}–{j.b}: body {j.a} needs a radius")
            continue
        joints.append(Joint(j.type, j.a, j.b, j.point, tuple(j.guide) if j.guide else None))
    if p.driver not in bodies:
        problems.append(f"driver {p.driver} is not a body")
    omega = _num(calc, p.omega, sample, "driver omega", problems, 1 / DT)
    if problems:
        return {}
    m = Mechanism(pts, bodies, joints, p.driver, omega or 1.0)
    problems += m.initial_error()
    if problems:
        return {}
    dof = m.dof()
    if dof != 1:
        problems.append(f"the mechanism has {dof} degrees of freedom; with one driver it needs exactly 1")
        return {}
    qs, ts = m.simulate()
    if len(qs) < 10:
        problems.append("the mechanism locks almost immediately; check the joints")
        return {}

    owners = {pid: m.owner(pid) for pid in pts}
    frames = [
        {"t": t, "points": {pid: [round(float(v), 5) for v in m.world(q, owners[pid], pid)] for pid in pts},
         "angles": {b.id: round(float(m.pose(q, b.id)[1]), 6) for b in m.moving}}
        for q, t in zip(qs, ts, strict=True)
    ]
    vectors = []
    sim_cache: dict[tuple[str, str], list[np.ndarray]] = {}
    for v in p.vectors:
        if v.point not in pts or v.body not in bodies or v.point not in bodies[v.body].points:
            problems.append(f"vector {v.id}: point {v.point} is not on body {v.body}")
            continue
        key = (v.body, v.point)
        if key not in sim_cache:
            sim_cache[key] = [m.velocity(t, q, v.body, v.point) for q, t in zip(qs, ts, strict=True)]
        sims = sim_cache[key]
        if v.source == "calc":
            if v.calc not in calc.quantities:
                problems.append(f"vector {v.id}: '{v.calc}' is not on the calculation sheet")
                continue
            mag = abs(calc.numeric(v.calc, sample))
            vecs = []
            for s in sims:
                ang = math.radians(v.angle_deg) if v.angle_deg is not None else math.atan2(s[1], s[0])
                vecs.append(np.array([mag * math.cos(ang), mag * math.sin(ang)]))
        else:
            vecs = sims
        vectors.append({"id": v.id, "point": v.point, "variant": v.variant, "label": v.label,
                        "frames": [[round(float(x), 5) for x in vec] for vec in vecs]})
    q0 = qs[0]
    t0 = {
        "omega": {b.id: float(m.angular_velocity(0.0, q0, b.id)) for b in m.moving},
        "speed": {pid: float(np.linalg.norm(m.velocity(0.0, q0, owners[pid], pid))) for pid in pts},
    }
    xs = [xy[0] for f in frames for xy in f["points"].values()]
    ys = [xy[1] for f in frames for xy in f["points"].values()]
    rmax = max([b.radius or 0 for b in bodies.values()] + [0])
    return {
        "kind": "mechanism",
        "id": p.id,
        "bounds": [min(xs) - rmax, min(ys) - rmax, max(xs) + rmax, max(ys) + rmax],
        "labels": {pt.id: pt.id if pt.label is None else pt.label for pt in p.points},
        "bodies": [{"id": b.id, "label": b.label, "shape": b.shape, "ref": b.ref, "points": b.points,
                    "radius": bodies[b.id].radius} for b in p.bodies if b.id in bodies],
        "joints": [j.model_dump() for j in p.joints],
        "frames": frames,
        "vectors": vectors,
        "omega": omega,
        "dof": dof,
        "t0": t0,  # simulated velocities in the drawn position, used by verify.py
    }


def _process(p: ProcessPanel, calc: Calculator, problems: list[str]) -> dict:
    comp = {c.id for c in p.components}
    states = {s.id for s in p.states}
    for s in p.streams:
        if s.source not in comp or s.target not in comp:
            problems.append(f"stream {s.id}: unknown component")
        if s.state and s.state not in states:
            problems.append(f"stream {s.id}: unknown state {s.state}")
    for st in p.states:
        for name in st.values:
            if name not in calc.quantities:
                problems.append(f"state {st.id}: '{name}' is not on the calculation sheet")
    return {
        "kind": "process",
        "id": p.id,
        "components": [c.model_dump() for c in p.components],
        "streams": [s.model_dump() for s in p.streams],
        "states": [
            {"id": st.id, "label": st.label,
             "values": [calc.quantities[n].display() for n in st.values if n in calc.quantities]}
            for st in p.states
        ],
    }


def _diagram(p: DiagramPanel, calc: Calculator, sample: dict[str, float], problems: list[str]) -> dict:
    pts: dict[str, tuple[float, float]] = {}
    for pt in p.points:
        if pt.x not in calc.quantities or pt.y not in calc.quantities:
            problems.append(f"diagram point {pt.id}: x and y must be names on the calculation sheet")
            continue
        try:
            pts[pt.id] = (_sheet_value(calc, pt.x, sample), _sheet_value(calc, pt.y, sample))
        except CalcError as exc:
            problems.append(f"diagram point {pt.id}: {exc}")
    lines = []
    for ln in p.lines:
        if ln.source not in pts or ln.target not in pts:
            problems.append(f"line {ln.id}: unknown point")
            continue
        (x1, y1), (x2, y2) = pts[ln.source], pts[ln.target]
        if ln.kind == "isentropic" and ln.variant != "student" and abs(x1 - x2) > 1e-3 * max(abs(x1), abs(x2), 1e-9):
            problems.append(f"line {ln.id} is marked isentropic, but s differs ({x1:.4g} vs {x2:.4g})")
        path = [[x1, y1], [x2, y2]]
        if ln.kind in ("isobar", "isochor") and y1 > 0 and y2 > 0 and abs(x2 - x1) > 1e-9 and abs(y2 - y1) > 1e-9:
            c = (x2 - x1) / math.log(y2 / y1)  # T = T1 exp((s - s1) / c) through both points
            path = [[x1 + (x2 - x1) * k / 24, y1 * math.exp((x2 - x1) * k / 24 / c)] for k in range(25)]
        lines.append({**ln.model_dump(), "path": [[round(a, 6), round(b, 6)] for a, b in path]})
    return {
        "kind": "diagram",
        "id": p.id,
        "x_label": p.x_label,
        "y_label": p.y_label,
        "points": [{**pt.model_dump(), "xy": pts[pt.id]} for pt in p.points if pt.id in pts],
        "lines": lines,
    }


def _ids(panel) -> set[str]:
    out = {panel.id}
    for attr in ("points", "bodies", "vectors", "components", "streams", "states", "lines"):
        out |= {x.id for x in getattr(panel, attr, [])}
    return out


def compile_scene(scene: Scene, calc: Calculator) -> dict:
    problems: list[str] = []
    sample = {s.name: s.value for s in scene.sample}
    for name in sample:
        if name not in calc.symbols:
            problems.append(f"sample '{name}' is not a symbolic given on the sheet")
    ids: set[str] = set()
    for panel in scene.panels:
        dup = ids & _ids(panel)
        if dup:
            problems.append(f"ids used twice: {sorted(dup)}")
        ids |= _ids(panel)
    panels = []
    for panel in scene.panels:
        if isinstance(panel, MechanismPanel):
            panels.append(_mechanism(panel, calc, sample, problems))
        elif isinstance(panel, ProcessPanel):
            panels.append(_process(panel, calc, problems))
        else:
            panels.append(_diagram(panel, calc, sample, problems))
    beats = []
    for i, beat in enumerate(scene.beats, 1):
        unknown = [x for x in [*beat.show, *beat.highlight] if x not in ids]
        if unknown:
            problems.append(f"beat {i}: unknown element ids {unknown}")
        missing = [v for v in beat.values if v not in calc.quantities]
        if missing:
            problems.append(f"beat {i}: {missing} not on the calculation sheet")
        beats.append({**beat.model_dump(), "values": [calc.quantities[v].display() for v in beat.values
                                                       if v in calc.quantities]})
    if problems:
        raise SceneError(problems)
    return {"title": scene.title, "sample": sample, "panels": panels, "beats": beats}
