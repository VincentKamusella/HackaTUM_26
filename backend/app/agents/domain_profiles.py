"""Working rules per subject: how an expert in this field checks a solution.

They are added to the error-analysis agent's system prompt. They do not replace the lecture material;
they tell the agent which independent routes and plausibility checks exist in the field, so it can
verify its own reference solution instead of trusting one line of reasoning.
"""

PROFILES: dict[str, str] = {
    "kinematics": (
        "KINEMATICS OF RIGID BODIES\n"
        "- v = ω·d only when ω and d belong to the SAME body; name the body for every ω.\n"
        "- Rolling without slip: both bodies have the same velocity at the contact point.\n"
        "- Euler: v_P = v_A + ω × r_AP. Instantaneous centre: v ⟂ line to the centre, |v| = |ω|·distance.\n"
        "- A pin sliding in a slot only transmits the velocity component perpendicular to the slot.\n"
        "- Independent routes: (1) Euler from a known point, (2) instantaneous centre, (3) gear ratio.\n"
        "- Always describe the mechanism as a mechanism scene (points at t=0 from the figure, bodies, joints, "
        "driver) and run test_scene: the solver simulates it from the constraints alone. Add a 'simulation' "
        "check for every velocity and angular velocity you show, and an expect='fails' simulation check for "
        "the student's wrong value."
    ),
    "thermodynamics": (
        "ENGINEERING THERMODYNAMICS\n"
        "- Draw the control volume first: mass and energy balance (steady: in = out).\n"
        "- Isentropic efficiency of a turbine: η_s = w_real / w_isentropic; of a compressor or pump the inverse.\n"
        "- Ideal gas: T2s = T1 (p2/p1)^((γ-1)/γ), R = cp (γ-1)/γ, Δs = cp ln(T2/T1) - R ln(p2/p1).\n"
        "- Incompressible liquid: w = v Δp. Use table values exactly as printed in the task (no interpolation "
        "when the task says so) and enter them with source 'table'.\n"
        "- Sanity: T > 0 K, p > 0, 0 < η ≤ 1, an adiabatic real process has s_out ≥ s_in, balances close.\n"
        "- Independent routes: energy balance vs. efficiency definition, enthalpy vs. cp·ΔT, two state relations.\n"
        "- Show the process as a process scene (components and streams) and, when states change, a T-s diagram "
        "scene; an isentropic line must have equal s at both ends."
    ),
    "general": (
        "GENERAL ENGINEERING SCIENCE\n"
        "- Write every given with its unit; check dimensions of every result.\n"
        "- Compute every key result along two independent routes, or compare with the official solution.\n"
        "- Prefer the lecture's notation and method."
    ),
}


def profile(subject: str) -> str:
    return PROFILES.get(subject, PROFILES["general"])


def guess_subject(text: str) -> str:
    t = text.lower()
    thermo = ("entropy", "enthalp", "turbine", "isentrop", "pressure", "kpa", "mpa", "nozzle", "temperature", "kj/kg")
    kin = ("ω", "omega", "angular velocity", "rolls", "rolling", "disk", "lever", "slider", "winkelgeschwind", "rollen")
    score_t = sum(k in t for k in thermo)
    score_k = sum(k in t for k in kin)
    if max(score_t, score_k) == 0:
        return "general"
    return "thermodynamics" if score_t >= score_k else "kinematics"
