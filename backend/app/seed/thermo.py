"""Self-written Thermodynamics I demo course (no third-party copyright).

Lectures, an old exam with official solutions, the concept map (MapSpec format, see
services/concept_map.py) and sample student solutions for the three demo paths:
A correct, B knowledge gap, C calculation slip.

Sign convention throughout: W > 0 is work done ON the system, Q > 0 is heat added to the system.
"""

COURSE = {
    "code": "MW0001",
    "title": "Thermodynamics I",
    "description": "Energy, the first law, closed systems and cycles, open systems and balance equations.",
    "semester": "Winter 2026/27",
    "join_code": "THERMO26",
}

LECTURE_MATH = {
    "title": "Lecture 1: Mathematical tools",
    "lecture": 1,
    "slides": [
        (
            "Lecture 1: Mathematical tools",
            [
                "Thermodynamics I – Winter 2026/27",
                "Today: integrals, line integrals, closed integrals, exact and inexact differentials",
            ],
        ),
        (
            "Integrals in thermodynamics",
            [
                "Many process quantities are sums of small contributions along a process: ∫ ... from state 1 to 2",
                "Definite integral: ∫₁² f(x) dx = F(x₂) − F(x₁)",
                "Important antiderivative: ∫ dV/V = ln V, so ∫₁² dV/V = ln(V₂/V₁)",
                "Power rule ∫ xⁿ dx = xⁿ⁺¹/(n+1) does NOT hold for n = −1",
            ],
        ),
        (
            "Line integrals along a process path",
            [
                "A process is a path in the state diagram, e.g. in the p-V diagram",
                "A line integral sums a quantity along this path",
                "For process quantities (Q, W) the result depends on the path",
                "For state functions (U, H, p, V, T) the result depends only on start and end state",
            ],
        ),
        (
            "Closed integral of a state function",
            [
                "∮ denotes a line integral along a closed path: the end state equals the start state",
                "For every state function Z: ∮ dZ = Z_end − Z_start = 0",
                "In particular for a cycle: ∮ dU = 0, ∮ dH = 0",
                "For process quantities in general: ∮ δQ ≠ 0, ∮ δW ≠ 0",
            ],
        ),
        (
            "Exact and inexact differentials",
            [
                "dU is an exact differential: U is a state function",
                "δQ and δW are inexact differentials: Q and W are process quantities",
                "There is no 'Q of a state', so writing ΔQ or Q₂ − Q₁ is meaningless",
                "Write Q₁₂ and W₁₂ for the amount exchanged during process 1→2",
            ],
        ),
        (
            "Volume work and sign convention",
            [
                "Convention in this course: W > 0 means work is done ON the system",
                "Volume work: W₁₂ = −∫₁² p dV",
                "Compression (dV < 0): W₁₂ > 0; expansion (dV > 0): W₁₂ < 0",
                "Heat: Q > 0 means heat is added to the system",
            ],
        ),
    ],
}

LECTURE_CLOSED = {
    "title": "Lecture 2: Closed systems and cycles",
    "lecture": 2,
    "slides": [
        (
            "Lecture 2: Closed systems and cycles",
            [
                "Thermodynamics I – Winter 2026/27",
                "Today: first law for closed systems, processes, cycles, efficiency",
            ],
        ),
        (
            "First law for closed systems",
            [
                "ΔU = U₂ − U₁ = Q₁₂ + W₁₂ (W > 0: work done on the system)",
                "Energy can cross the boundary only as heat or work",
                "Per unit mass: Δu = q₁₂ + w₁₂",
            ],
        ),
        (
            "First law for cycles",
            [
                "A cycle returns to its start state after a sequence of processes",
                "U is a state function, so ∮ dU = 0",
                "Hence 0 = Q_net + W_net, i.e. W_net = −Q_net",
                "Q_net = sum of all heats exchanged over the cycle (with sign)",
                "Thermal efficiency of a power cycle: η = |W_net| / Q_in",
            ],
        ),
        (
            "Isothermal process of an ideal gas",
            [
                "T = const and pV = mRT, so pV = p₁V₁ = const",
                "W₁₂ = −∫ p dV = −p₁V₁ ∫ dV/V = −p₁V₁ ln(V₂/V₁)",
                "Ideal gas: U depends only on T, so ΔU = 0 and Q₁₂ = −W₁₂",
            ],
        ),
        (
            "Polytropic process",
            [
                "pVⁿ = const with polytropic exponent n",
                "n = 1: isothermal (ideal gas), n = κ: adiabatic reversible",
                "For n ≠ 1: W₁₂ = (p₂V₂ − p₁V₁) / (n − 1)",
                "For n = 1 use the logarithm, not this formula",
            ],
        ),
    ],
}

LECTURE_OPEN = {
    "title": "Lecture 3: Open systems and balance equations",
    "lecture": 3,
    "slides": [
        (
            "Lecture 3: Open systems and balance equations",
            [
                "Thermodynamics I – Winter 2026/27",
                "Today: control volumes, mass balance, energy balance, nozzles and turbines",
            ],
        ),
        (
            "Balance equations",
            [
                "General form: change of storage = inflow − outflow (+ production)",
                "Steady state: nothing changes in time, so inflow = outflow",
                "We balance mass and energy over a control volume",
            ],
        ),
        (
            "Mass balance",
            [
                "Steady state: ṁ_in = ṁ_out",
                "Continuity: ṁ = ρ · c · A (density · velocity · cross-section)",
                "Unit check: kg/m³ · m/s · m² = kg/s",
            ],
        ),
        (
            "Energy balance for steady flow",
            [
                "0 = Q̇ + Ẇ_t + ṁ [(h₁ + c₁²/2 + g z₁) − (h₂ + c₂²/2 + g z₂)]",
                "Enthalpy h = u + p v contains the flow work",
                "Kinetic energy per unit mass: c²/2 (do not forget the factor 1/2)",
            ],
        ),
        (
            "Units: kJ/kg and m²/s²",
            [
                "1 J/kg = 1 m²/s², so 1 kJ/kg = 1000 m²/s²",
                "Enthalpies are given in kJ/kg, c²/2 comes out in m²/s²",
                "Convert before adding: h₁ − h₂ = 20 kJ/kg = 20 000 m²/s²",
            ],
        ),
        (
            "Nozzle, diffuser, turbine",
            [
                "Nozzle: adiabatic, no work, accelerates the flow: h₁ + c₁²/2 = h₂ + c₂²/2",
                "Diffuser: the reverse, slows the flow down and raises the pressure",
                "Turbine: Ẇ_t = ṁ (h₂ − h₁) < 0, kinetic energy often negligible",
            ],
        ),
    ],
}

LECTURES = [LECTURE_MATH, LECTURE_CLOSED, LECTURE_OPEN]

OLD_EXAM = {
    "title": "Old exam Winter 2025/26 with solutions",
    "pages": [
        (
            "Old exam Thermodynamics I – Winter 2025/26",
            [
                "Working time: 90 minutes. Permitted aids: non-programmable calculator, one A4 formula sheet.",
                "Sign convention: W > 0 is work done on the system, Q > 0 is heat added to the system.",
                "Task 1: Cycle process (20 points)",
                "Task 2: Work in closed systems (14 points)",
                "Task 3: Steady-flow nozzle (20 points)",
            ],
        ),
        (
            "Task 1: Cycle process (20 points)",
            [
                "A gas in a closed system runs through a cycle 1→2→3→1. Heat exchanged: Q₁₂ = +500 kJ, Q₂₃ = −200 kJ, Q₃₁ = −100 kJ.",
                "a) State the value of ∮ dU over the cycle and justify it. (6 points)",
                "b) Determine the net work W_net of the cycle. (8 points)",
                "c) Determine the thermal efficiency η = |W_net| / Q_in. (6 points)",
                "Solution a): ∮ dU = 0, because U is a state function and the gas returns to its start state.",
                "Solution b): Q_net = 500 − 200 − 100 = 200 kJ. From 0 = Q_net + W_net: W_net = −200 kJ, the cycle delivers 200 kJ of work.",
                "Solution c): η = 200 kJ / 500 kJ = 0.4.",
            ],
        ),
        (
            "Task 2: Work in closed systems (14 points)",
            [
                "An ideal gas is compressed isothermally from V₁ = 0.2 m³, p₁ = 100 kPa to V₂ = 0.05 m³.",
                "a) Determine the work W₁₂. (8 points)",
                "b) Determine the heat Q₁₂ and state its direction. (6 points)",
                "Solution a): W₁₂ = −∫ p dV = −p₁V₁ ln(V₂/V₁) = −20 kJ · ln(0.25) = 27.7 kJ, work is done on the gas.",
                "Solution b): Ideal gas, T = const, so ΔU = 0 and Q₁₂ = −W₁₂ = −27.7 kJ: heat is released.",
            ],
        ),
        (
            "Task 3: Steady-flow nozzle (20 points)",
            [
                "Air flows steadily through an adiabatic nozzle. Inlet: h₁ = 300 kJ/kg, c₁ = 20 m/s, ρ₁ = 1.2 kg/m³, A₁ = 0.05 m². Outlet: h₂ = 280 kJ/kg, ρ₂ = 1.0 kg/m³.",
                "a) Determine the mass flow rate ṁ. (6 points)",
                "b) Determine the outlet velocity c₂. (10 points)",
                "c) Determine the outlet cross-section A₂. (4 points)",
                "Solution a): ṁ = ρ₁ c₁ A₁ = 1.2 · 20 · 0.05 = 1.2 kg/s.",
                "Solution b): h₁ + c₁²/2 = h₂ + c₂²/2, c₂² = c₁² + 2 (h₁ − h₂) = 400 + 2 · 20 000 = 40 400 m²/s², c₂ = 201 m/s.",
                "Solution c): A₂ = ṁ / (ρ₂ c₂) = 1.2 / (1.0 · 201) = 0.00597 m².",
            ],
        ),
    ],
}

# Concept map in the MapSpec exchange format. Edges are [parent, child]: parent requires child.
# Foundations (integrals, state functions, units) are shared between topics.
CONCEPT_MAP = {
    "nodes": [
        # topics (exam level)
        {
            "key": "first_law_cycles",
            "title": "First law for cycles",
            "kind": "topic",
            "description": "Energy balance over a full cycle: 0 = Q_net + W_net, efficiency.",
            "refs": ["Lecture 2, slide 3"],
        },
        {
            "key": "work_closed_systems",
            "title": "Work in closed systems",
            "kind": "topic",
            "description": "Volume work of isothermal and polytropic processes, heat via the first law.",
            "refs": ["Lecture 2, slides 4-5"],
        },
        {
            "key": "balance_equations",
            "title": "Balance equations",
            "kind": "topic",
            "description": "Mass and energy balances for open systems in steady state (nozzle, turbine).",
            "refs": ["Lecture 3, slides 2-6"],
        },
        # concepts
        {
            "key": "first_law_closed",
            "title": "First law for closed systems",
            "kind": "concept",
            "description": "ΔU = Q₁₂ + W₁₂ with the course sign convention.",
            "refs": ["Lecture 2, slide 2"],
        },
        {
            "key": "integrals",
            "title": "Integrals",
            "kind": "concept",
            "description": "Definite, line and closed integrals as used for process and state quantities.",
            "refs": ["Lecture 1, slides 2-4"],
        },
        {
            "key": "state_functions",
            "title": "State functions and process quantities",
            "kind": "concept",
            "description": "U, H, p, V, T depend on the state only; Q and W depend on the path.",
            "refs": ["Lecture 1, slides 3-5"],
        },
        {
            "key": "volume_work",
            "title": "Volume work",
            "kind": "concept",
            "description": "W₁₂ = −∫ p dV along the process path.",
            "refs": ["Lecture 1, slide 6"],
        },
        {
            "key": "ideal_gas",
            "title": "Ideal gas",
            "kind": "concept",
            "description": "pV = mRT; U depends on T only.",
            "refs": ["Lecture 2, slide 4"],
        },
        {
            "key": "efficiency",
            "title": "Thermal efficiency",
            "kind": "concept",
            "description": "η = |W_net| / Q_in for a power cycle.",
            "refs": ["Lecture 2, slide 3"],
        },
        {
            "key": "mass_flow",
            "title": "Mass flow",
            "kind": "concept",
            "description": "Steady-state mass balance and the continuity equation.",
            "refs": ["Lecture 3, slide 3"],
        },
        {
            "key": "energy_balance_open",
            "title": "Energy balance for steady flow",
            "kind": "concept",
            "description": "Enthalpy, kinetic and potential energy, heat and technical work over a control volume.",
            "refs": ["Lecture 3, slide 4"],
        },
        {
            "key": "kinetic_energy",
            "title": "Kinetic energy",
            "kind": "concept",
            "description": "Specific kinetic energy c²/2 in the energy balance.",
            "refs": ["Lecture 3, slide 4"],
        },
        {
            "key": "units",
            "title": "Units and conversions",
            "kind": "concept",
            "description": "Consistent SI units before adding terms.",
            "refs": ["Lecture 3, slide 5"],
        },
        # atoms
        {
            "key": "closed_integral",
            "title": "Closed integral of a state function",
            "kind": "atom",
            "description": "Over a closed path the change of any state function is zero: ∮ dU = 0.",
            "refs": ["Lecture 1, slide 4", "Lecture 2, slide 3"],
            "misconceptions": [
                {
                    "id": "du_cycle_nonzero",
                    "label": "Treats ∮ dU over the cycle as non-zero (e.g. ΔU = Q_in). U is a state function, "
                    "so after a full cycle ΔU = 0.",
                    "type": "gap",
                    "signals": [
                        r"(Δ\s*U|∮\s*dU|delta\s*U)\b[^=\n]*=\s*(Q|[1-9])",
                        r"energy stays in the (gas|system)",
                    ],
                }
            ],
            "check": {
                "question": "A gas runs through a full cycle. What is ∮ dU, and why?",
                "answer": "∮ dU = 0, because U is a state function: start and end state are the same.",
                "accept": [
                    r"(=|is|equals)\s*(0|zero)\b.*state",
                    r"state function.*(0|zero)\b",
                    r"\b(0|zero)\b.*same state",
                ],
            },
        },
        {
            "key": "exact_inexact",
            "title": "Exact vs inexact differential",
            "kind": "atom",
            "description": "dU is exact; δQ and δW are inexact, so ΔQ or Q₂ − Q₁ is meaningless.",
            "refs": ["Lecture 1, slide 5"],
            "misconceptions": [
                {
                    "id": "delta_q",
                    "label": "Writes ΔQ or ΔW as if heat and work were state functions.",
                    "type": "misconception",
                    "signals": [r"Δ\s*Q\b", r"Δ\s*W\b", r"Q\s*2\s*[−-]\s*Q\s*1"],
                }
            ],
            "check": {
                "question": "Why is it wrong to write ΔQ for the heat of a process 1→2?",
                "answer": "Q is a process quantity (inexact differential δQ), not a state function; "
                "there is no Q of a state, so write Q₁₂.",
                "accept": [r"process (quantity|variable)", r"not a state (function|variable)", r"inexact", r"path"],
            },
        },
        {
            "key": "definite_integral",
            "title": "Definite integral between two states",
            "kind": "atom",
            "description": "∫₁² f dx = F(x₂) − F(x₁).",
            "refs": ["Lecture 1, slide 2"],
            "misconceptions": [
                {
                    "id": "limits_swapped",
                    "label": "Swaps the integration limits (F(x₁) − F(x₂)), which flips the sign.",
                    "type": "misconception",
                    "signals": [r"ln\s*\(\s*V\s*1\s*/\s*V\s*2\s*\)"],
                }
            ],
            "check": {
                "question": "Evaluate ∫ from x = 1 to x = 3 of 2x dx.",
                "answer": "x² from 1 to 3 = 9 − 1 = 8.",
                "accept": [r"\b8\b"],
            },
        },
        {
            "key": "integrate_1_over_v",
            "title": "Integrating 1/V (logarithm)",
            "kind": "atom",
            "description": "∫ dV/V = ln V, so ∫₁² dV/V = ln(V₂/V₁); the power rule fails for n = −1.",
            "refs": ["Lecture 1, slide 2", "Lecture 2, slide 4"],
            "misconceptions": [
                {
                    "id": "power_rule_minus_one",
                    "label": "Integrates 1/V with the power rule (−1/V or 1/V²) instead of the logarithm.",
                    "type": "gap",
                    "signals": [
                        r"∫\s*dV\s*/\s*V\s*=\s*[−-]?\s*1\s*/\s*V",
                        r"1\s*/\s*V\s*2\s*[−-]\s*1\s*/\s*V\s*1",
                        r"[−-]\s*1\s*/\s*V\s*2\s*\+\s*1\s*/\s*V\s*1",
                    ],
                }
            ],
            "check": {
                "question": "What is ∫ from V₁ to V₂ of dV/V?",
                "answer": "ln(V₂/V₁) = ln V₂ − ln V₁.",
                "accept": [r"ln\s*\(?\s*V\s*[2₂]\s*/\s*V\s*[1₁]", r"ln\s*V\s*[2₂]\s*[−-]\s*ln\s*V\s*[1₁]"],
            },
        },
        {
            "key": "sign_convention_work",
            "title": "Sign convention for work",
            "kind": "atom",
            "description": "W > 0 is work done on the system; W₁₂ = −∫ p dV, compression gives W > 0.",
            "refs": ["Lecture 1, slide 6"],
            "misconceptions": [
                {
                    "id": "work_plus_pdv",
                    "label": "Uses W = +∫ p dV, which is the opposite sign convention of this course.",
                    "type": "misconception",
                    "signals": [r"W\w*\s*=\s*\+?\s*∫\s*p\s*dV", r"W_?net\s*=\s*\+?\s*Q_?net"],
                }
            ],
            "check": {
                "question": "A gas is compressed. Is W₁₂ positive or negative in this course's convention?",
                "answer": "Positive: W > 0 means work is done on the system, and compression does work on the gas.",
                "accept": [r"positive", r">\s*0", r"\bplus\b"],
            },
        },
        {
            "key": "isothermal_du_zero",
            "title": "ΔU = 0 for an isothermal ideal gas",
            "kind": "atom",
            "description": "U of an ideal gas depends only on T, so T = const gives ΔU = 0 and Q₁₂ = −W₁₂.",
            "refs": ["Lecture 2, slide 4"],
            "misconceptions": [
                {
                    "id": "isothermal_q_zero",
                    "label": "Assumes Q₁₂ = 0 for an isothermal process (confuses isothermal with adiabatic).",
                    "type": "misconception",
                    "signals": [r"isothermal[^.\n]*Q\w*\s*=\s*0", r"Q\w*\s*=\s*0[^.\n]*isothermal"],
                }
            ],
            "check": {
                "question": "An ideal gas is compressed isothermally with W₁₂ = 10 kJ. What is Q₁₂?",
                "answer": "ΔU = 0, so Q₁₂ = −W₁₂ = −10 kJ (heat is released).",
                "accept": [r"[−-]\s*10\b"],
            },
        },
        {
            "key": "net_heat_sum",
            "title": "Net heat of a cycle with signs",
            "kind": "atom",
            "description": "Q_net is the signed sum of all heats exchanged over the cycle.",
            "refs": ["Lecture 2, slide 3"],
            "misconceptions": [
                {
                    "id": "abs_heat_sum",
                    "label": "Adds the absolute values of the heats instead of using their signs.",
                    "type": "misconception",
                    "signals": [r"500\s*\+\s*200\s*\+\s*100"],
                }
            ],
            "check": {
                "question": "A cycle exchanges Q₁₂ = +300 kJ and Q₂₃ = −120 kJ (and no other heat). What is Q_net?",
                "answer": "Q_net = 300 − 120 = 180 kJ.",
                "accept": [r"\b180\b"],
            },
        },
        {
            "key": "efficiency_definition",
            "title": "Efficiency uses heat input, not net heat",
            "kind": "atom",
            "description": "η = |W_net| / Q_in, where Q_in is only the heat added.",
            "refs": ["Lecture 2, slide 3"],
            "misconceptions": [
                {
                    "id": "eta_over_qnet",
                    "label": "Divides by Q_net instead of Q_in (giving η = 1).",
                    "type": "misconception",
                    "signals": [r"η\s*=\s*\|?\s*W\w*\s*\|?\s*/\s*Q_?net", r"η\s*=\s*200\s*/\s*200"],
                }
            ],
            "check": {
                "question": "A power cycle takes in 800 kJ of heat and delivers 200 kJ of work. What is η?",
                "answer": "η = 200 / 800 = 0.25.",
                "accept": [r"0[.,]25", r"25\s*%", r"1\s*/\s*4"],
            },
        },
        {
            "key": "steady_mass_balance",
            "title": "Steady-state mass balance",
            "kind": "atom",
            "description": "In steady state ṁ_in = ṁ_out; the same mass flow passes every cross-section.",
            "refs": ["Lecture 3, slide 3"],
            "misconceptions": [
                {
                    "id": "mass_flow_changes",
                    "label": "Assumes the mass flow changes between inlet and outlet in steady state.",
                    "type": "misconception",
                    "signals": [r"ṁ\s*2\s*=\s*ρ\s*2[^\n]*c\s*1", r"ṁ\s*_?out\s*[<>]\s*ṁ\s*_?in"],
                }
            ],
            "check": {
                "question": "In steady flow through a nozzle, ṁ_in = 2 kg/s. What is ṁ_out?",
                "answer": "2 kg/s: in steady state nothing accumulates, so ṁ_out = ṁ_in.",
                "accept": [r"\b2\b"],
            },
        },
        {
            "key": "continuity",
            "title": "Continuity ṁ = ρ c A",
            "kind": "atom",
            "description": "Mass flow = density · velocity · cross-section.",
            "refs": ["Lecture 3, slide 3"],
            "misconceptions": [
                {
                    "id": "volume_flow_as_mass_flow",
                    "label": "Forgets the density: uses c · A (a volume flow) as the mass flow.",
                    "type": "gap",
                    "signals": [r"ṁ\s*=\s*c\s*1?\s*[·*×]\s*A", r"ṁ\s*=\s*20\s*[·*×]\s*0[.,]05\s*="],
                }
            ],
            "check": {
                "question": "Water (ρ = 1000 kg/m³) flows at c = 2 m/s through A = 0.01 m². What is ṁ?",
                "answer": "ṁ = 1000 · 2 · 0.01 = 20 kg/s.",
                "accept": [r"\b20\b"],
            },
        },
        {
            "key": "kinetic_energy_half",
            "title": "Specific kinetic energy c²/2",
            "kind": "atom",
            "description": "The kinetic energy term per unit mass is c²/2, not c².",
            "refs": ["Lecture 3, slide 4"],
            "misconceptions": [
                {
                    "id": "missing_half",
                    "label": "Drops the factor 1/2 in the kinetic energy (uses c² instead of c²/2).",
                    "type": "gap",
                    "signals": [r"h\s*1\s*\+\s*c\s*1\s*²\s*=", r"c\s*2\s*²\s*=\s*c\s*1\s*²\s*\+\s*\(?\s*h\s*1"],
                }
            ],
            "check": {
                "question": "What is the specific kinetic energy of a flow with c = 10 m/s, in m²/s²?",
                "answer": "c²/2 = 100 / 2 = 50 m²/s².",
                "accept": [r"\b50\b"],
            },
        },
        {
            "key": "unit_conversion_kj",
            "title": "Unit conversion kJ/kg vs m²/s²",
            "kind": "atom",
            "description": "1 kJ/kg = 1000 m²/s²; convert enthalpy differences before adding them to c²/2.",
            "refs": ["Lecture 3, slide 5"],
            "misconceptions": [
                {
                    "id": "kj_not_converted",
                    "label": "Adds kJ/kg directly to m²/s² without converting (missing factor 1000).",
                    "type": "gap",
                    "signals": [r"\+\s*2\s*[·*×x]?\s*\(?\s*20\s*\)?\s*=\s*4\d\d\b", r"=\s*440\b"],
                }
            ],
            "check": {
                "question": "Convert an enthalpy difference of 15 kJ/kg into m²/s².",
                "answer": "15 kJ/kg = 15 000 J/kg = 15 000 m²/s².",
                "accept": [r"15\s*[ .,]?000", r"1[.,]5\s*[·*×x]?\s*10\s*\^?\s*4"],
            },
        },
        {
            "key": "enthalpy_flow_work",
            "title": "Enthalpy includes flow work",
            "kind": "atom",
            "description": "In open systems use h = u + p v, not u, in the energy balance.",
            "refs": ["Lecture 3, slide 4"],
            "misconceptions": [
                {
                    "id": "u_instead_of_h",
                    "label": "Uses internal energy u instead of enthalpy h for the flow terms.",
                    "type": "misconception",
                    "signals": [r"\bu\s*1\s*\+\s*c\s*1\s*²\s*/\s*2"],
                }
            ],
            "check": {
                "question": "Why does the steady-flow energy balance use h instead of u?",
                "answer": "h = u + p v also contains the flow work needed to push mass in and out of the control volume.",
                "accept": [r"flow work", r"p\s*·?\s*v", r"push"],
            },
        },
    ],
    "edges": [
        # First law for cycles -> Integrals -> Closed integral (the demo path)
        ["first_law_cycles", "integrals"],
        ["first_law_cycles", "first_law_closed"],
        ["first_law_cycles", "efficiency"],
        ["first_law_cycles", "net_heat_sum"],
        ["integrals", "closed_integral"],
        ["integrals", "definite_integral"],
        ["integrals", "integrate_1_over_v"],
        ["first_law_closed", "state_functions"],
        ["first_law_closed", "sign_convention_work"],
        ["state_functions", "closed_integral"],
        ["state_functions", "exact_inexact"],
        ["efficiency", "efficiency_definition"],
        # Work in closed systems
        ["work_closed_systems", "volume_work"],
        ["work_closed_systems", "ideal_gas"],
        ["work_closed_systems", "first_law_closed"],
        ["volume_work", "integrals"],
        ["volume_work", "sign_convention_work"],
        ["ideal_gas", "isothermal_du_zero"],
        # Balance equations
        ["balance_equations", "mass_flow"],
        ["balance_equations", "energy_balance_open"],
        ["balance_equations", "units"],
        ["mass_flow", "steady_mass_balance"],
        ["mass_flow", "continuity"],
        ["energy_balance_open", "kinetic_energy"],
        ["energy_balance_open", "enthalpy_flow_work"],
        ["energy_balance_open", "units"],
        ["kinetic_energy", "kinetic_energy_half"],
        ["units", "unit_conversion_kj"],
    ],
    "links": [
        {"task": 1, "part": "a", "nodes": ["first_law_cycles"]},
        {
            "task": 1,
            "part": "b",
            "nodes": ["first_law_cycles"],
            "slips": [r"500\s*[−-]\s*200\s*[−-]\s*100\s*=\s*(?!200\b)\d+"],
        },
        {"task": 1, "part": "c", "nodes": ["efficiency"], "slips": [r"η\s*=\s*200\s*/\s*500\s*=\s*(?!0[.,]4\b)\d"]},
        {
            "task": 2,
            "part": "a",
            "nodes": ["work_closed_systems", "volume_work"],
            "slips": [r"ln\s*\(\s*0[.,]25\s*\)\s*=\s*[−-]?\s*(?!1[.,]386?\b|1[.,]39\b)\d"],
        },
        {"task": 2, "part": "b", "nodes": ["work_closed_systems", "ideal_gas"]},
        {
            "task": 3,
            "part": "a",
            "nodes": ["mass_flow"],
            "slips": [r"1[.,]2\s*[·*×]\s*20\s*[·*×]\s*0[.,]05\s*=\s*(?!1[.,]2\b)\d"],
        },
        {
            "task": 3,
            "part": "b",
            "nodes": ["balance_equations", "energy_balance_open"],
            "slips": [r"√\s*40\s*400\s*=\s*(?!20[01]\b)\d", r"c\s*2\s*=\s*(?!20[01]\b|21\b)\d+\s*m/s"],
        },
        {"task": 3, "part": "c", "nodes": ["mass_flow"]},
    ],
}

# Sample student solutions per task for the three demo paths. Typed steps, one per line.
SAMPLES = {
    1: [
        {
            "label": "A · correct",
            "path": "correct",
            "text": "1. U is a state function, so over the full cycle ∮ dU = 0\n"
            "2. Q_net = 500 − 200 − 100 = 200 kJ\n"
            "3. First law for the cycle: 0 = Q_net + W_net\n"
            "4. W_net = −200 kJ, the cycle delivers 200 kJ of work\n"
            "5. Efficiency η = |W_net| / Q_in = 200 / 500 = 0.4",
        },
        {
            "label": "B · knowledge gap",
            "path": "gap",
            "text": "1. Q_net = 500 − 200 − 100 = 200 kJ\n"
            "2. ΔU over the cycle = Q_in = 500 kJ, the energy stays in the gas\n"
            "3. W_net = ΔU − Q_net = 500 − 200 = 300 kJ\n"
            "4. Efficiency η = 300 / 500 = 0.6",
        },
        {
            "label": "C · calculation slip",
            "path": "slip",
            "text": "1. U is a state function, so ∮ dU = 0 over the cycle\n"
            "2. Q_net = 500 − 200 − 100 = 300 kJ\n"
            "3. From 0 = Q_net + W_net: W_net = −300 kJ\n"
            "4. Efficiency η = 300 / 500 = 0.6",
        },
    ],
    2: [
        {
            "label": "A · correct",
            "path": "correct",
            "text": "1. Isothermal ideal gas: pV = p₁V₁ = 100 kPa · 0.2 m³ = 20 kJ\n"
            "2. W₁₂ = −∫ p dV = −p₁V₁ · ln(V₂/V₁)\n"
            "3. W₁₂ = −20 kJ · ln(0.05 / 0.2) = −20 · (−1.386) = 27.7 kJ\n"
            "4. Ideal gas and T = const, so ΔU = 0 and Q₁₂ = −W₁₂ = −27.7 kJ, heat is released",
        },
        {
            "label": "B · knowledge gap",
            "path": "gap",
            "text": "1. Isothermal ideal gas: pV = p₁V₁ = 20 kJ\n"
            "2. W₁₂ = −∫ p dV = −p₁V₁ · ∫ dV/V\n"
            "3. ∫ dV/V = −1/V, so W₁₂ = −20 kJ · (−1/V2 + 1/V1)\n"
            "4. W₁₂ = −20 · (−20 + 5) = 300 kJ\n"
            "5. Q₁₂ = −300 kJ",
        },
    ],
    3: [
        {
            "label": "A · correct",
            "path": "correct",
            "text": "1. Mass balance, steady state: ṁ = ρ₁ · c₁ · A₁ = 1.2 · 20 · 0.05 = 1.2 kg/s\n"
            "2. Energy balance, adiabatic nozzle without work: h1 + c1²/2 = h2 + c2²/2\n"
            "3. h1 − h2 = 20 kJ/kg = 20 000 J/kg = 20 000 m²/s²\n"
            "4. c2² = 400 + 2 · 20 000 = 40 400 m²/s², so c2 = 201 m/s\n"
            "5. A₂ = ṁ / (ρ₂ · c₂) = 1.2 / (1.0 · 201) = 0.00597 m²",
        },
        {
            "label": "B · knowledge gap",
            "path": "gap",
            "text": "1. Mass balance: ṁ = ρ₁ · c₁ · A₁ = 1.2 · 20 · 0.05 = 1.2 kg/s\n"
            "2. Energy balance: h1 + c1²/2 = h2 + c2²/2\n"
            "3. c2² = c1² + 2 (h1 − h2) = 400 + 2 · 20 = 440\n"
            "4. c2 = 21 m/s\n"
            "5. A₂ = 1.2 / (1.0 · 21) = 0.057 m²",
        },
        {
            "label": "C · calculation slip",
            "path": "slip",
            "text": "1. Mass balance: ṁ = ρ₁ · c₁ · A₁ = 1.2 · 20 · 0.05 = 12 kg/s\n"
            "2. Energy balance: h1 + c1²/2 = h2 + c2²/2\n"
            "3. h1 − h2 = 20 kJ/kg = 20 000 m²/s²\n"
            "4. c2² = 400 + 2 · 20 000 = 40 400 m²/s², so c2 = 201 m/s\n"
            "5. A₂ = 12 / (1.0 · 201) = 0.0597 m²",
        },
    ],
}

# Expected root-cause node per sample, used by tests and the demo guide.
EXPECTED = {
    (1, "gap"): "closed_integral",
    (2, "gap"): "integrate_1_over_v",
    (3, "gap"): "unit_conversion_kj",
}
