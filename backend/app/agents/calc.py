"""Backend calculator for the error-analysis agent.

Every number a student sees comes from here, never from the model's text. The agent declares given
quantities (numeric or symbolic, with units) and derived quantities as expressions over earlier names.
The calculator
- parses expressions with a whitelist (names, numbers, + - * / ^ ( ) and a few functions), no eval of code,
- tracks physical dimensions (M, L, T, Θ) and rejects sums of unlike dimensions or a wrong declared unit,
- keeps symbolic givens symbolic (e.g. ω₁, a, r in a kinematics task) and compares results numerically.
"""

import math
import random
import re
from dataclasses import dataclass, field

import sympy as sp
from sympy.parsing.sympy_parser import convert_xor, parse_expr, standard_transformations

MAX_EXPR = 400
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ALLOWED_CHARS = re.compile(r"^[A-Za-z0-9_+\-*/^().,\s]*$")

# dimensions
DM, DL, DT, DK = sp.symbols("DIM_M DIM_L DIM_T DIM_K", positive=True)
DIMS = (DM, DL, DT, DK)

FUNCS = {
    "sqrt": sp.sqrt,
    "sin": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "asin": sp.asin,
    "acos": sp.acos,
    "atan": sp.atan,
    "atan2": sp.atan2,
    "exp": sp.exp,
    "log": sp.log,
    "ln": sp.log,
    "abs": sp.Abs,
}
CONSTS = {"pi": sp.pi}
SAFE_GLOBALS = {"Integer": sp.Integer, "Float": sp.Float, "Rational": sp.Rational}

_k = sp.Rational(1000)
UNITS: dict[str, sp.Expr] = {
    "1": sp.Integer(1),
    "rad": sp.Integer(1),
    "deg": sp.pi / 180,
    "m": DL,
    "cm": DL / 100,
    "mm": DL / 1000,
    "km": DL * 1000,
    "s": DT,
    "min": DT * 60,
    "h": DT * 3600,
    "kg": DM,
    "g": DM / 1000,
    "t": DM * 1000,
    "K": DK,
    "N": DM * DL / DT**2,
    "kN": _k * DM * DL / DT**2,
    "Pa": DM / DL / DT**2,
    "hPa": 100 * DM / DL / DT**2,
    "kPa": _k * DM / DL / DT**2,
    "MPa": _k**2 * DM / DL / DT**2,
    "bar": 100000 * DM / DL / DT**2,
    "J": DM * DL**2 / DT**2,
    "kJ": _k * DM * DL**2 / DT**2,
    "MJ": _k**2 * DM * DL**2 / DT**2,
    "W": DM * DL**2 / DT**3,
    "kW": _k * DM * DL**2 / DT**3,
    "MW": _k**2 * DM * DL**2 / DT**3,
    "L": DL**3 / 1000,
}
UNIT_ALIASES = {"°C": "K", "degC": "K", "C": "K", "Ohm": "1", "%": "1", "-": "1", "": "1"}
CELSIUS = {"°C", "degC", "C"}


class CalcError(ValueError):
    pass


def parse_unit(unit: str) -> sp.Expr:
    """'kJ/(kg K)', 'm^3/kg', 'rad/s', 'kg/s' → factor · dimension monomial (SI)."""
    raw = (unit or "").strip().replace("·", " ").replace("²", "^2").replace("³", "^3").replace("−", "-")
    if raw in UNIT_ALIASES:
        raw = UNIT_ALIASES[raw]
    if not re.fullmatch(r"[A-Za-z0-9_^/*().\s-]*", raw):
        raise CalcError(f"unit '{unit}' has unsupported characters")
    names = set(IDENT.findall(raw))
    unknown = names - UNITS.keys()
    if unknown:
        raise CalcError(f"unknown unit(s) {sorted(unknown)} in '{unit}'. Known: {', '.join(sorted(UNITS))}")
    # implicit multiplication between units separated by spaces: "kg K" → "kg*K"
    text = re.sub(r"(?<=[A-Za-z0-9)])\s+(?=[A-Za-z(])", "*", raw.strip())
    local = {n: UNITS[n] for n in names}
    try:
        expr = parse_expr(
            text, local_dict=local, global_dict=dict(SAFE_GLOBALS), transformations=(*standard_transformations, convert_xor)
        )
    except Exception as exc:  # noqa: BLE001 - sympy raises many types
        raise CalcError(f"cannot parse unit '{unit}'") from exc
    return sp.sympify(expr)


def split_dims(expr: sp.Expr) -> tuple[sp.Expr, sp.Expr]:
    """(coefficient free of dimensions, dimension monomial). Raises if the dimension is not a monomial."""
    if sp.simplify(expr) == 0:
        return sp.Integer(0), sp.Integer(1)
    expr = sp.factor(sp.powsimp(sp.expand_power_base(sp.simplify(expr), force=True), force=True))
    coeff, dim = expr.as_independent(*DIMS, as_Add=False)
    if coeff.free_symbols & set(DIMS):
        raise CalcError("inconsistent dimensions (adding or comparing unlike quantities)")
    if dim != 1:
        base = sp.Mul.make_args(dim)
        for b in base:
            root = b.as_base_exp()[0]
            if root not in DIMS:
                raise CalcError("inconsistent dimensions (adding unlike quantities or a function of a dimensional value)")
    return coeff, dim


def dim_text(dim: sp.Expr) -> str:
    if dim == 1:
        return "dimensionless"
    names = {DM: "kg", DL: "m", DT: "s", DK: "K"}
    return str(dim.subs({d: sp.Symbol(n) for d, n in names.items()})).replace("**", "^")


@dataclass
class Quantity:
    name: str
    expr: str  # as written by the agent
    unit: str
    source: str
    value: sp.Expr  # SI value, possibly symbolic in the given symbols
    dim: sp.Expr
    symbolic: bool
    deps: frozenset[str] = frozenset()  # sheet names this quantity was computed from (transitively)

    def display(self) -> dict:
        unit_scale = split_dims(parse_unit(self.unit))[0]
        shown = sp.nsimplify(self.value / unit_scale) if self.symbolic else self.value / unit_scale
        if self.unit in CELSIUS and not self.symbolic:
            shown = self.value - sp.Float(273.15)
        out = {"name": self.name, "unit": self.unit, "source": self.source, "expr": self.expr}
        if self.symbolic:
            out["symbolic"] = _pretty(sp.simplify(shown))
            out["value"] = None
        else:
            out["value"] = float(sp.N(shown))
            out["text"] = fmt(out["value"])
        return out


def fmt(x: float) -> str:
    if x == 0 or not math.isfinite(x):
        return str(x)
    digits = 4
    mag = math.floor(math.log10(abs(x)))
    if -3 <= mag < 6:
        decimals = max(0, digits - 1 - mag)
        s = f"{x:.{decimals}f}"
        return s.rstrip("0").rstrip(".") if "." in s else s
    return f"{x:.{digits - 1}e}"


def _pretty(expr: sp.Expr) -> str:
    return str(expr).replace("**", "^")


@dataclass
class Calculator:
    """One calculation sheet per agent run (shared by tools, guardrails and scene compilation)."""

    quantities: dict[str, Quantity] = field(default_factory=dict)
    symbols: dict[str, sp.Symbol] = field(default_factory=dict)  # symbolic givens

    def _parse(self, expression: str) -> sp.Expr:
        if len(expression) > MAX_EXPR:
            raise CalcError("expression too long")
        if not ALLOWED_CHARS.match(expression) or "__" in expression:
            raise CalcError("only names, numbers, + - * / ^ ( ) and the functions " + ", ".join(FUNCS) + " are allowed")
        local: dict[str, object] = {}
        for name in set(IDENT.findall(expression)):
            if name in FUNCS:
                local[name] = FUNCS[name]
            elif name in CONSTS:
                local[name] = CONSTS[name]
            elif name in self.quantities:
                q = self.quantities[name]
                local[name] = q.value * q.dim
            elif re.fullmatch(r"\d*[eE]\d*", name):
                continue
            else:
                raise CalcError(f"unknown name '{name}'. Define it first (known: {', '.join(self.quantities) or 'none'})")
        try:
            return sp.sympify(
                parse_expr(
                    expression,
                    local_dict=local,
                    global_dict=dict(SAFE_GLOBALS),
                    transformations=(*standard_transformations, convert_xor),
                )
            )
        except CalcError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise CalcError(f"cannot parse '{expression}': {exc.__class__.__name__}") from exc

    def define(self, name: str, expression: str, unit: str, source: str = "derived") -> Quantity:
        """Given (number or symbol) or derived (expression over known names), checked against `unit`."""
        if not IDENT.fullmatch(name) or name in FUNCS or name in CONSTS:
            raise CalcError(f"'{name}' is not a valid name")
        if name in self.quantities:
            raise CalcError(f"'{name}' is already defined; use a new name")
        target = parse_unit(unit)
        t_coeff, t_dim = split_dims(target)
        expression = expression.strip()
        if expression in ("", "symbol", "?"):
            sym = sp.Symbol(name, positive=True)
            self.symbols[name] = sym
            q = Quantity(name, "symbol", unit, source, sym * t_coeff, t_dim, True)
            self.quantities[name] = q
            return q
        raw = self._parse(expression)
        if not (raw.free_symbols - set(DIMS)) and not (raw.free_symbols & set(DIMS)):
            # a plain number: a given in the declared unit
            value = sp.Float(sp.N(raw)) * t_coeff
            if unit.strip() in CELSIUS:
                value = sp.Float(sp.N(raw)) + sp.Float(273.15)
            q = Quantity(name, expression, unit, source, value, t_dim, False)
        else:
            coeff, dim = split_dims(raw)
            if sp.simplify(dim - t_dim) != 0:
                raise CalcError(f"'{name}' has dimension {dim_text(dim)}, but the unit {unit} means {dim_text(t_dim)}")
            symbolic = bool(coeff.free_symbols)
            value = sp.simplify(coeff) if symbolic else sp.Float(sp.N(coeff))
            if symbolic is False and not sp.N(value).is_real:
                raise CalcError(f"'{name}' is not a real number")
            used = {n for n in IDENT.findall(expression) if n in self.quantities}
            deps = frozenset(used.union(*(self.quantities[n].deps for n in used)))
            q = Quantity(name, expression, unit, source, value, dim, symbolic, deps)
        self.quantities[name] = q
        return q

    def numeric(self, name: str, sample: dict[str, float] | None = None) -> float:
        q = self.quantities[name]
        val = q.value
        if q.symbolic:
            sample = sample or {}
            val = val.subs({self.symbols[k]: v for k, v in sample.items() if k in self.symbols})
            if val.free_symbols:
                raise CalcError(f"'{name}' still depends on {sorted(map(str, val.free_symbols))}")
        return float(sp.N(val))

    def equal(self, a: str, b: str, rel: float = 1e-3) -> bool:
        """Same dimension and the same value (symbolic results: at random positive sample points)."""
        qa, qb = self.quantities[a], self.quantities[b]
        if sp.simplify(qa.dim - qb.dim) != 0:
            return False
        return values_equal(qa.value, qb.value, list(self.symbols.values()), rel)

    def sheet(self) -> list[dict]:
        return [q.display() for q in self.quantities.values()]


def values_equal(x: sp.Expr, y: sp.Expr, syms: list[sp.Symbol], rel: float = 1e-3, trials: int = 5) -> bool:
    rng = random.Random(7)
    for _ in range(trials if (x.free_symbols or y.free_symbols) else 1):
        sub = {s: rng.uniform(0.5, 3.0) for s in syms}
        vx, vy = complex(sp.N(x.subs(sub))), complex(sp.N(y.subs(sub)))
        if abs(vx - vy) > rel * max(abs(vx), abs(vy), 1e-12):
            return False
    return True


def numbers_in(text: str) -> list[float]:
    """Decimal numbers in a text (for the guardrail that every shown number was computed)."""
    out = []
    for m in re.finditer(r"(?<![A-Za-z_\d])-?\d+(?:[.,]\d+)?(?:[eE]-?\d+)?", text):
        try:
            out.append(float(m.group().replace(",", ".")))
        except ValueError:
            continue
    return out
