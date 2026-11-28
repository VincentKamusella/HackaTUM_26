"""Checks that do not trust the model's reasoning.

The agent proposes checks; the backend evaluates them on the calculation sheet and the simulation:
- paths_agree  two results computed along independent paths (neither depends on the other) are equal
- official     the agent's result equals the lecturer's official value (entered from the solution)
- simulation   a kinematic result equals the velocity from the constraint solver (mechanism.py)
- sanity       physical plausibility: positive, at_most, range, entropy_not_decreasing, balance
The correct value the student is shown counts as verified only if at least one independent check
(paths_agree, official or simulation) passed for it and no check failed.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.agents.calc import CalcError, Calculator

Independent = ("paths_agree", "official", "simulation")


class CheckSpec(BaseModel):
    kind: Literal["paths_agree", "official", "simulation", "sanity"]
    a: str = Field(description="Sheet name of the result being checked")
    b: str | None = Field(None, description="paths_agree/official: the other sheet name")
    rule: Literal["positive", "at_most", "range", "entropy_not_decreasing", "balance"] | None = None
    names: list[str] = Field(default_factory=list, description="sanity: further sheet names (limit, s_out, …)")
    low: float | None = None
    high: float | None = None
    element: str | None = Field(None, description="simulation: point id (speed) or body id (omega)")
    measure: Literal["speed", "omega", "omega_abs"] | None = None
    expect: Literal["holds", "fails"] = Field(
        "holds", description="'fails' for the student's value: the check must show that it is wrong"
    )


def _rel_ok(x: float, y: float, rel: float = 1e-3) -> bool:
    return abs(x - y) <= rel * max(abs(x), abs(y), 1e-12)


def run_check(check: CheckSpec, calc: Calculator, sample: dict[str, float], sim: dict | None) -> dict:
    q = calc.quantities
    out = {**check.model_dump(exclude_none=True), "passed": False, "detail": ""}
    try:
        if check.a not in q:
            raise CalcError(f"'{check.a}' is not on the sheet")
        if check.kind in ("paths_agree", "official"):
            if not check.b or check.b not in q:
                raise CalcError(f"'{check.b}' is not on the sheet")
            if check.kind == "paths_agree" and (check.b in q[check.a].deps or check.a in q[check.b].deps):
                raise CalcError("not independent: one result is computed from the other")
            if check.kind == "official" and q[check.b].source != "official":
                raise CalcError(f"'{check.b}' must be entered with source 'official'")
            out["passed"] = calc.equal(check.a, check.b)
            out["detail"] = "equal" if out["passed"] else "values differ"
        elif check.kind == "simulation":
            if not sim:
                raise CalcError("no simulated mechanism in this scene")
            table = sim["omega"] if check.measure in ("omega", "omega_abs") else sim["speed"]
            if check.element not in table:
                raise CalcError(f"'{check.element}' is not a simulated {'body' if 'omega' in (check.measure or '') else 'point'}")
            simulated = table[check.element]
            value = calc.numeric(check.a, sample)
            if check.measure in ("speed", "omega_abs"):
                simulated, value = abs(simulated), abs(value)
            out["passed"] = _rel_ok(value, simulated)
            out["detail"] = f"sheet {value:.4g} vs simulation {simulated:.4g}"
        else:
            value = calc.numeric(check.a, sample)
            rule = check.rule
            if rule == "positive":
                out["passed"] = value > 0
            elif rule == "at_most":
                limit = calc.numeric(check.names[0], sample) if check.names else check.high
                out["passed"] = limit is not None and value <= limit * (1 + 1e-9)
            elif rule == "range":
                out["passed"] = (check.low is None or value >= check.low) and (check.high is None or value <= check.high)
            elif rule == "entropy_not_decreasing":  # adiabatic: s_out >= s_in
                out["passed"] = bool(check.names) and calc.numeric(check.names[0], sample) >= value - 1e-9
            elif rule == "balance":  # a = sum(names)
                total = sum(calc.numeric(n, sample) for n in check.names)
                out["passed"] = _rel_ok(value, total)
            else:
                raise CalcError("sanity check needs a rule")
            out["detail"] = "holds" if out["passed"] else "violated"
    except (CalcError, IndexError, KeyError) as exc:
        out["detail"] = str(exc)
        out["invalid"] = True  # the check itself is malformed, not a result
        return out
    if check.expect == "fails":
        out["passed"] = not out["passed"]
        out["detail"] = f"refutes the value ({out['detail']})" if out["passed"] else f"does not refute ({out['detail']})"
    return out


def verify(checks: list[CheckSpec], calc: Calculator, sample: dict[str, float], sim: dict | None,
           key_values: list[str]) -> dict:
    """Run all checks; `key_values` are the correct-path results the student is shown."""
    results = [run_check(c, calc, sample, sim) for c in checks]
    failed = [r for r in results if not r["passed"]]
    holds = [r for r in results if r["passed"] and r.get("expect", "holds") == "holds"]
    covered = {r["a"] for r in holds if r["kind"] in Independent}
    covered |= {r.get("b") for r in holds if r["kind"] == "paths_agree"}
    refuted = sorted({r["a"] for r in results if r["passed"] and r.get("expect") == "fails"})
    uncovered = [v for v in key_values if v not in covered]
    return {
        "checks": results,
        "verified": not failed and not uncovered and bool(key_values),
        "failed": [f"{r['kind']} {r['a']}: {r['detail']}" for r in failed],
        "unverified_values": uncovered,
        "student_refuted": refuted,
    }
