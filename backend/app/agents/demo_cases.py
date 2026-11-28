"""Two worked demo cases for the error-analysis agent (offline fixtures and tests).

1. Kinematics (gear pair with slotted lever, after a TM-style exam figure): the student takes the
   contact speed of the small disk with the radius of the large disk, v_B = ω₁·2r, instead of ω₁·r.
2. Thermodynamics (rocket hydrogen turbine, Problem 4): the student expands the turbine gases
   isentropically and ignores η_s = 0.7, so the turbine outlet temperature T_H4 is too low.

Each case lists the calculation-sheet entries the agent would make (name, expression, unit, source),
the analysis text and the scene. The numbers shown to students come from the calculator, not from here.
"""

TM_TASK = {
    "title": "Gear pair with slotted lever (kinematics)",
    "text": (
        "Given: ω₁, a, r. Disk 1 (centre A, radius r) turns with ω₁ clockwise and rolls without slip on "
        "disk 2 (centre C, radius 2r) at B. Pin D on disk 2 (distance a from C) slides in the slot of lever 3, "
        "which is pinned at H (2a below C). The end E of lever 3 (2a right of C, 2a above C) slides in the "
        "vertical fork of block 4, which moves horizontally. Find ω₂, v_D, ω₃ and the speed of block 4."
    ),
    "student": (
        "1) v_B = ω₁ · 2r\n"
        "2) ω₂ = v_B / (2r) = ω₁\n"
        "3) v_D = ω₂ · a = ω₁ a\n"
        "4) ω₃ = v_D,⊥ / HD = ω₁ / 5\n"
        "5) v_4 = 0.8 ω₁ a"
    ),
    "subject": "kinematics",
}

TM_SHEET = [
    ("omega_1", "", "rad/s", "task"),
    ("a", "", "m", "task"),
    ("r", "", "m", "task"),
    # the student's line of thought
    ("v_B_student", "omega_1*2*r", "m/s", "student"),
    ("omega_2_student", "v_B_student/(2*r)", "rad/s", "student"),
    ("v_D_student", "omega_2_student*a", "m/s", "student"),
    # correct path 1: contact point on disk 1
    ("v_B", "omega_1*r", "m/s", "path 1"),
    ("omega_2", "v_B/(2*r)", "rad/s", "path 1"),
    ("v_D", "omega_2*a", "m/s", "path 1"),
    ("HD", "sqrt(a^2+(2*a)^2)", "m", "path 1"),
    ("v_D_perp", "v_D*(1/sqrt(5))", "m/s", "path 1"),
    ("omega_3", "v_D_perp/HD", "rad/s", "path 1"),
    ("v_4", "omega_3*4*a", "m/s", "path 1"),
    # correct path 2: rolling condition as gear ratio
    ("omega_2_ratio", "omega_1*r/(2*r)", "rad/s", "path 2"),
    ("v_D_ratio", "omega_2_ratio*a", "m/s", "path 2"),
]

TM_ANALYSIS = {
    "status": "error",
    "error_step": 1,
    "category": "misconception",
    "student_did": "You computed the speed of the contact point B as v_B = ω₁ · 2r.",
    "hidden_assumption": (
        "B lies on the big disk, so you took the big radius 2r. But ω₁ belongs to disk 1, and on disk 1 "
        "the point B is only r away from the centre A."
    ),
    "why_wrong": (
        "A speed v = ω · d only holds when ω and d belong to the same body. ω₁ · 2r mixes the angular "
        "velocity of disk 1 with a distance on disk 2, so v_B is twice too large and ω₂ = ω₁ follows."
    ),
    "why_right": (
        "Rolling without slip means both disks have the same speed at B. Seen from disk 1: v_B = ω₁ · r. "
        "Seen from disk 2: v_B = ω₂ · 2r. Together: ω₂ = ω₁ / 2, the big disk turns at half the speed."
    ),
    "correct_step": "v_B = ω₁ · r, so ω₂ = ω₁ / 2",
    "consequences": [2, 3, 4, 5],
    "values": ["v_B_student", "v_B", "omega_2_student", "omega_2", "v_D", "omega_3", "v_4"],
    "node_title": "Rolling without slip: equal contact-point speed",
    "node_parent_hint": "Kinematics of rigid bodies",
    "check_question": "Disk 1 (radius r, ω₁) rolls without slip on disk 2 (radius 2r). What is ω₂, and why?",
    "check_answer": "ω₂ = ω₁/2: both disks have the same speed at the contact point, ω₁·r = ω₂·2r.",
    "confidence": 0.9,
}

TM_SCENE = {
    "title": "Why v_B = ω₁·r and not ω₁·2r",
    "sample": [{"name": "a", "value": 1.0}, {"name": "r", "value": 0.7}, {"name": "omega_1", "value": 1.0}],
    "panels": [
        {
            "kind": "mechanism",
            "id": "gear",
            "driver": "d1",
            "omega": "-omega_1",
            "points": [
                {"id": "C", "x": "0", "y": "0", "label": "C"},
                {"id": "A", "x": "3*r*cos(-0.349)", "y": "3*r*sin(-0.349)", "label": "A"},
                {"id": "B", "x": "2*r*cos(-0.349)", "y": "2*r*sin(-0.349)", "label": "B"},
                {"id": "H", "x": "0", "y": "-2*a", "label": "H"},
                {"id": "D", "x": "a", "y": "0", "label": "D"},
                {"id": "E", "x": "2*a", "y": "2*a", "label": "E"},
                {"id": "F", "x": "2*a", "y": "2*a+0.5*a", "label": ""},
                {"id": "P4", "x": "2*a", "y": "2.6*a", "label": "4"},
                {"id": "G1", "x": "0", "y": "2.6*a", "label": ""},
                {"id": "G2", "x": "a", "y": "2.6*a", "label": ""},
            ],
            "bodies": [
                {"id": "g", "shape": "ground", "ref": "C", "points": ["C", "A", "H", "G1", "G2"]},
                {"id": "d1", "label": "1", "shape": "disk", "ref": "A", "points": ["A", "B"], "radius": "r"},
                {"id": "d2", "label": "2", "shape": "disk", "ref": "C", "points": ["C", "B", "D"], "radius": "2*r"},
                {"id": "l3", "label": "3", "shape": "bar", "ref": "H", "points": ["H", "E"]},
                {"id": "b4", "label": "4", "shape": "block", "ref": "P4", "points": ["P4", "E", "F"]},
            ],
            "joints": [
                {"type": "pin", "a": "d1", "b": "g", "point": "A"},
                {"type": "pin", "a": "d2", "b": "g", "point": "C"},
                {"type": "rolling", "a": "d1", "b": "d2"},
                {"type": "pin", "a": "l3", "b": "g", "point": "H"},
                {"type": "slider", "a": "d2", "b": "l3", "point": "D", "guide": ["H", "E"]},
                {"type": "slider", "a": "l3", "b": "b4", "point": "E", "guide": ["E", "F"]},
                {"type": "prismatic", "a": "g", "b": "b4", "guide": ["G1", "G2"]},
            ],
            "vectors": [
                {"id": "vB_student", "point": "B", "body": "d1", "source": "calc", "calc": "v_B_student",
                 "variant": "student", "label": "your v_B = ω₁·2r"},
                {"id": "vB", "point": "B", "body": "d1", "source": "simulation", "variant": "correct",
                 "label": "v_B = ω₁·r"},
                {"id": "vD", "point": "D", "body": "d2", "source": "simulation", "variant": "correct",
                 "label": "v_D"},
                {"id": "vE", "point": "E", "body": "l3", "source": "simulation", "variant": "correct",
                 "label": "v_E"},
            ],
        }
    ],
    "beats": [
        {"title": "The mechanism", "text": "Disk 1 drives disk 2 by rolling at B. Watch both disks turn.",
         "variant": "neutral"},
        {"title": "Your step 1", "text": "You used the big radius: v_B = ω₁·2r. The red arrow is twice too long.",
         "variant": "student", "show": ["vB_student"], "highlight": ["B", "d2"], "values": ["v_B_student"]},
        {"title": "Which body does ω₁ belong to?",
         "text": "ω₁ is the angular velocity of disk 1. On disk 1, B is r away from A, so v_B = ω₁·r.",
         "variant": "correct", "show": ["vB"], "highlight": ["d1", "A", "B"], "values": ["v_B"]},
        {"title": "Same speed at B",
         "text": "No slip: disk 2 has the same speed at B, but 2r from C. So ω₂ = ω₁/2, not ω₁.",
         "variant": "correct", "highlight": ["d2", "C"], "values": ["omega_2_student", "omega_2"]},
        {"title": "What follows",
         "text": "Everything downstream halves: v_D, ω₃ and the block speed.",
         "variant": "correct", "show": ["vD", "vE"], "values": ["v_D", "omega_3", "v_4"]},
    ],
}

ROCKET_TASK = {
    "title": "Problem 4 Rocket: hydrogen-pump turbine",
    "text": (
        "Hot gas from the gas generator (T3 = 850 K, p = 10 MPa, ideal gas, γ = 1.3, cp = 2 kJ/(kg K)) "
        "expands in the turbine TH to p_H4 = 600 kPa with isentropic efficiency η_s = 0.7. Find T_H4."
    ),
    "student": (
        "1) T_H4 = T3 · (p_H4/p_c)^((γ−1)/γ) = 444 K\n"
        "2) w_t = cp (T3 − T_H4) = 812 kJ/kg"
    ),
    "subject": "thermodynamics",
}

ROCKET_SHEET = [
    ("T3", "850", "K", "task"),
    ("p_c", "10", "MPa", "task"),
    ("p_H4", "600", "kPa", "task"),
    ("gamma", "1.3", "1", "task"),
    ("cp", "2", "kJ/(kg K)", "task"),
    ("eta_s", "0.7", "1", "task"),
    ("R", "cp*(gamma-1)/gamma", "kJ/(kg K)", "path 1"),
    ("T_H4s", "T3*(p_H4/p_c)^((gamma-1)/gamma)", "K", "path 1"),
    ("w_s", "cp*(T3-T_H4s)", "kJ/kg", "path 1"),
    ("w_t", "eta_s*w_s", "kJ/kg", "path 1"),
    ("T_H4", "T3-w_t/cp", "K", "path 1"),
    ("T_H4_alt", "T3-eta_s*(T3-T_H4s)", "K", "path 2"),
    ("w_t_alt", "cp*(T3-T_H4_alt)", "kJ/kg", "path 2"),
    ("T_H4_student", "T_H4s", "K", "student"),
    ("w_t_student", "cp*(T3-T_H4_student)", "kJ/kg", "student"),
    ("s3", "0", "kJ/(kg K)", "reference"),
    ("s_H4s", "s3", "kJ/(kg K)", "path 1"),
    ("s_H4", "s3+cp*log(T_H4/T3)-R*log(p_H4/p_c)", "kJ/(kg K)", "path 1"),
]

ROCKET_ANALYSIS = {
    "status": "error",
    "error_step": 1,
    "category": "wrong_assumption",
    "student_did": "You computed T_H4 with the isentropic relation and got 444 K.",
    "hidden_assumption": (
        "You treated the turbine as reversible. The task says it has an isentropic efficiency of η_s = 0.7, "
        "so 444 K is only the ideal outlet temperature T_H4,s."
    ),
    "why_wrong": (
        "A real turbine extracts less work than the ideal one. With 444 K you assume all of the ideal "
        "work 812 kJ/kg is delivered, so your turbine work and every later step are too high."
    ),
    "why_right": (
        "Use the isentropic state only as a reference: w_s = cp (T3 − T_H4,s). The real work is "
        "w_t = η_s · w_s, and the real outlet temperature follows from w_t = cp (T3 − T_H4)."
    ),
    "correct_step": "T_H4 = T3 − η_s (T3 − T_H4,s)",
    "consequences": [2],
    "values": ["T_H4_student", "T_H4", "w_t_student", "w_t"],
    "node_title": "Isentropic efficiency of a turbine",
    "node_parent_hint": "Balance equations",
    "check_question": "A turbine has η_s = 0.8 and an isentropic work of 500 kJ/kg. What work does it really deliver, and is "
    "its outlet hotter or colder than the isentropic outlet?",
    "check_answer": "400 kJ/kg (η_s · w_s); the outlet is hotter, because less enthalpy is taken out.",
    "confidence": 0.9,
}

ROCKET_SCENE = {
    "title": "Real turbine vs. isentropic turbine",
    "sample": [],
    "panels": [
        {
            "kind": "process",
            "id": "plant",
            "components": [
                {"id": "tank", "type": "tank", "label": "hydrogen tank", "x": 12, "y": 12},
                {"id": "ph", "type": "pump", "label": "PH", "x": 12, "y": 48},
                {"id": "gg", "type": "combustor", "label": "gas generator", "x": 50, "y": 70},
                {"id": "th", "type": "turbine", "label": "TH", "x": 38, "y": 40},
                {"id": "cc", "type": "combustor", "label": "combustion chamber", "x": 50, "y": 92},
                {"id": "out", "type": "generic", "label": "exhaust", "x": 86, "y": 18},
            ],
            "streams": [
                {"id": "s_h1", "source": "tank", "target": "ph", "label": "H1"},
                {"id": "s_h2", "source": "ph", "target": "gg", "label": "H2"},
                {"id": "s_3", "source": "gg", "target": "th", "label": "3", "state": "st3"},
                {"id": "s_h4", "source": "th", "target": "out", "label": "H4", "state": "sth4"},
                {"id": "s_cc", "source": "ph", "target": "cc", "label": ""},
            ],
            "states": [
                {"id": "st3", "label": "3", "values": ["T3", "p_c"]},
                {"id": "sth4", "label": "H4", "values": ["T_H4", "p_H4"]},
            ],
        },
        {
            "kind": "diagram",
            "id": "ts",
            "x_label": "s − s₃ in kJ/(kg K)",
            "y_label": "T in K",
            "points": [
                {"id": "p3", "label": "3", "x": "s3", "y": "T3"},
                {"id": "p4s", "label": "H4,s (yours)", "x": "s_H4s", "y": "T_H4s", "variant": "student"},
                {"id": "p4", "label": "H4 (real)", "x": "s_H4", "y": "T_H4", "variant": "correct"},
            ],
            "lines": [
                {"id": "l_s", "source": "p3", "target": "p4s", "kind": "isentropic", "variant": "student",
                 "label": "isentropic"},
                {"id": "l_real", "source": "p3", "target": "p4", "kind": "straight", "variant": "correct",
                 "label": "real expansion"},
            ],
        },
    ],
    "beats": [
        {"title": "Where we are", "text": "Hot gas from the gas generator drives the turbine TH from state 3 to H4.",
         "highlight": ["th", "s_3", "s_h4"], "values": ["T3", "p_c", "p_H4"]},
        {"title": "Your step 1",
         "text": "You expanded straight down in the T-s diagram: reversible, s stays constant. That gives 444 K.",
         "variant": "student", "show": ["p4s", "l_s"], "highlight": ["p4s"], "values": ["T_H4_student"]},
        {"title": "The turbine is not ideal",
         "text": "η_s = 0.7: the real turbine only delivers 70 % of the ideal work.",
         "variant": "correct", "highlight": ["th"], "values": ["eta_s", "w_s", "w_t"]},
        {"title": "Real outlet state",
         "text": "Less work taken out means a hotter outlet, and entropy grows: H4 lies to the right of H4,s.",
         "variant": "correct", "show": ["p4", "l_real"], "highlight": ["p4"], "values": ["T_H4", "s_H4"]},
    ],
}

TM_CHECKS = [
    {"kind": "paths_agree", "a": "omega_2", "b": "omega_2_ratio"},
    {"kind": "paths_agree", "a": "v_D", "b": "v_D_ratio"},
    {"kind": "simulation", "a": "v_B", "element": "B", "measure": "speed"},
    {"kind": "simulation", "a": "omega_2", "element": "d2", "measure": "omega_abs"},
    {"kind": "simulation", "a": "v_D", "element": "D", "measure": "speed"},
    {"kind": "simulation", "a": "omega_3", "element": "l3", "measure": "omega_abs"},
    {"kind": "simulation", "a": "v_4", "element": "P4", "measure": "speed"},
    {"kind": "simulation", "a": "v_B_student", "element": "B", "measure": "speed", "expect": "fails"},
]
TM_ANALYSIS["key_values"] = ["v_B", "omega_2", "v_D", "omega_3", "v_4"]

ROCKET_CHECKS = [
    {"kind": "paths_agree", "a": "T_H4", "b": "T_H4_alt"},
    {"kind": "paths_agree", "a": "w_t", "b": "w_t_alt"},
    {"kind": "sanity", "a": "T_H4", "rule": "positive"},
    {"kind": "sanity", "a": "eta_s", "rule": "range", "low": 0, "high": 1},
    {"kind": "sanity", "a": "s_H4s", "rule": "entropy_not_decreasing", "names": ["s_H4"]},
    {"kind": "sanity", "a": "w_t", "rule": "at_most", "names": ["w_s"]},
    {"kind": "paths_agree", "a": "T_H4_student", "b": "T_H4_alt", "expect": "fails"},
]
ROCKET_ANALYSIS["key_values"] = ["T_H4", "w_t"]

CASES = {
    "kinematics": (TM_TASK, TM_SHEET, TM_ANALYSIS, TM_SCENE, TM_CHECKS),
    "thermodynamics": (ROCKET_TASK, ROCKET_SHEET, ROCKET_ANALYSIS, ROCKET_SCENE, ROCKET_CHECKS),
}
