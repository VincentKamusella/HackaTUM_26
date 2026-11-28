"""Planar rigid-body kinematics solver.

The agent only describes the mechanism as drawn: point coordinates at t = 0, bodies, joints and the
driving body. The motion is computed here from the constraints alone (Newton per frame), so velocities
taken from this simulation are an independent check of the agent's analytic solution: the solver knows
no physics shortcuts, only "this pin stays on that slot".

Supported joints
- pin       point belongs to body a and body b (ground included)
- slider    point of body a stays on the line through two guide points of body b
- prismatic body b translates along the line through two points of body a, without rotating
- rolling   disk a rolls on disk b (external contact) or on a straight line of body b, without slip
"""

import math
from dataclasses import dataclass, field

import numpy as np

TOL = 1e-9
MAX_NEWTON = 30


@dataclass
class Body:
    id: str
    ref: str  # reference point (centre for disks)
    points: list[str]
    radius: float | None = None
    ground: bool = False


@dataclass
class Joint:
    type: str  # pin | slider | prismatic | rolling
    a: str
    b: str
    point: str | None = None
    guide: tuple[str, str] | None = None


@dataclass
class Mechanism:
    points: dict[str, tuple[float, float]]  # coordinates at t = 0
    bodies: dict[str, Body]
    joints: list[Joint]
    driver: str
    omega: float  # rad/s, counter-clockwise positive
    local: dict[str, dict[str, np.ndarray]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for b in self.bodies.values():
            ref = np.array(self.points[b.ref])
            self.local[b.id] = {p: np.array(self.points[p]) - ref for p in b.points}
        self.moving = [b for b in self.bodies.values() if not b.ground]
        self.index = {b.id: i for i, b in enumerate(self.moving)}

    # --- state helpers -----------------------------------------------------------------------

    def q0(self) -> np.ndarray:
        q = []
        for b in self.moving:
            x, y = self.points[b.ref]
            q += [x, y, 0.0]
        return np.array(q, dtype=float)

    def pose(self, q: np.ndarray, body: str) -> tuple[np.ndarray, float]:
        b = self.bodies[body]
        if b.ground:
            return np.array(self.points[b.ref], dtype=float), 0.0
        i = self.index[body] * 3
        return q[i : i + 2], q[i + 2]

    def world(self, q: np.ndarray, body: str, point: str) -> np.ndarray:
        pos, th = self.pose(q, body)
        c, s = math.cos(th), math.sin(th)
        lx, ly = self.local[body][point]
        return pos + np.array([c * lx - s * ly, s * lx + c * ly])

    # --- constraints ---------------------------------------------------------------------------

    def residual(self, q: np.ndarray, t: float) -> np.ndarray:
        r: list[float] = []
        for j in self.joints:
            if j.type == "pin":
                r += list(self.world(q, j.a, j.point) - self.world(q, j.b, j.point))
            elif j.type == "slider":
                p = self.world(q, j.a, j.point)
                g1, g2 = self.world(q, j.b, j.guide[0]), self.world(q, j.b, j.guide[1])
                d = g2 - g1
                n = np.array([-d[1], d[0]]) / (np.linalg.norm(d) or 1.0)
                r.append(float(np.dot(p - g1, n)))
            elif j.type == "prismatic":
                g1, g2 = self.world(q, j.a, j.guide[0]), self.world(q, j.a, j.guide[1])
                _, th_a = self.pose(q, j.a)
                pos_b, th_b = self.pose(q, j.b)
                d = g2 - g1
                n = np.array([-d[1], d[0]]) / (np.linalg.norm(d) or 1.0)
                start = np.array(self.points[self.bodies[j.b].ref])
                r += [th_b - th_a, float(np.dot(pos_b - start, n))]
            elif j.type == "rolling":
                r += self._rolling(q, j)
        drv = self.bodies[self.driver]
        _, th = self.pose(q, drv.id)
        r.append(th - self.omega * t)
        return np.array(r, dtype=float)

    def _rolling(self, q: np.ndarray, j: Joint) -> list[float]:
        a, b = self.bodies[j.a], self.bodies[j.b]
        ca, tha = self.pose(q, a.id)
        if b.radius:  # disk on disk, external contact
            cb, thb = self.pose(q, b.id)
            d = cb - ca
            ca0, cb0 = np.array(self.points[a.ref]), np.array(self.points[b.ref])
            d0 = cb0 - ca0
            phi = math.atan2(d[1], d[0]) - math.atan2(d0[1], d0[0])
            return [
                float(np.linalg.norm(d) - (a.radius + b.radius)),
                a.radius * tha + b.radius * thb - (a.radius + b.radius) * phi,
            ]
        # disk on a straight line of body b
        g1, g2 = self.world(q, b.id, j.guide[0]), self.world(q, b.id, j.guide[1])
        u = (g2 - g1) / (np.linalg.norm(g2 - g1) or 1.0)
        n = np.array([-u[1], u[0]])
        c0 = np.array(self.points[a.ref])
        side = math.copysign(1.0, float(np.dot(c0 - g1, n)))
        return [
            float(np.dot(ca - g1, n)) - side * a.radius,
            float(np.dot(ca - c0, u)) + side * a.radius * tha,
        ]

    # --- solving ---------------------------------------------------------------------------------

    def solve(self, t: float, guess: np.ndarray) -> np.ndarray:
        q = guess.copy()
        scale = max(1.0, *(abs(v) for xy in self.points.values() for v in xy))
        for _ in range(MAX_NEWTON):
            f = self.residual(q, t)
            if np.max(np.abs(f)) < TOL * scale:
                return q
            jac = np.zeros((len(f), len(q)))
            h = 1e-7 * scale
            for k in range(len(q)):
                dq = np.zeros(len(q))
                dq[k] = h
                jac[:, k] = (self.residual(q + dq, t) - self.residual(q - dq, t)) / (2 * h)
            step, *_ = np.linalg.lstsq(jac, -f, rcond=None)
            q = q + step
        f = self.residual(q, t)
        if np.max(np.abs(f)) < 1e-6 * scale:
            return q
        raise ValueError(f"constraints cannot be satisfied at t={t:.3g} (residual {np.max(np.abs(f)):.2e})")

    def initial_error(self) -> list[str]:
        """Joints that do not hold in the drawn position (wrong coordinates from the figure)."""
        q = self.q0()
        problems = []
        scale = max(1.0, *(abs(v) for xy in self.points.values() for v in xy))
        for j in self.joints:
            single = Mechanism(self.points, self.bodies, [j], self.driver, 0.0)
            err = np.max(np.abs(single.residual(q, 0.0)[:-1])) if single.residual(q, 0.0).size > 1 else 0.0
            if err > 1e-6 * scale:
                what = j.point or "contact"
                problems.append(f"{j.type} joint {j.a}–{j.b} ({what}) does not hold in the drawn position")
            if j.type == "rolling":  # a contact point drawn on both disks must lie on both rims
                a, b = self.bodies[j.a], self.bodies[j.b]
                for p in set(a.points) & set(b.points) - {a.ref, b.ref}:
                    xy = np.array(self.points[p])
                    for body in (a, b):
                        if body.radius and abs(np.linalg.norm(xy - np.array(self.points[body.ref])) - body.radius) > (
                            1e-3 * scale
                        ):
                            problems.append(f"contact point {p} is not on the rim of body {body.id}")
        return problems

    def dof(self) -> int:
        q = self.q0()
        jac = np.zeros((len(self.residual(q, 0.0)) - 1, len(q)))
        h = 1e-7
        for k in range(len(q)):
            dq = np.zeros(len(q))
            dq[k] = h
            jac[:, k] = (self.residual(q + dq, 0.0)[:-1] - self.residual(q - dq, 0.0)[:-1]) / (2 * h)
        return len(q) - int(np.linalg.matrix_rank(jac, tol=1e-6))

    def velocity(self, t: float, q: np.ndarray, body: str, point: str) -> np.ndarray:
        h = 1e-5 / max(abs(self.omega), 1e-9)
        qp, qm = self.solve(t + h, q), self.solve(t - h, q)
        return (self.world(qp, body, point) - self.world(qm, body, point)) / (2 * h)

    def angular_velocity(self, t: float, q: np.ndarray, body: str) -> float:
        h = 1e-5 / max(abs(self.omega), 1e-9)
        qp, qm = self.solve(t + h, q), self.solve(t - h, q)
        return (self.pose(qp, body)[1] - self.pose(qm, body)[1]) / (2 * h)

    def owner(self, point: str) -> str:
        """A moving body that carries the point (ground if none)."""
        for b in self.moving:
            if point in b.points:
                return b.id
        return next(b.id for b in self.bodies.values() if point in b.points)

    def simulate(self, angle: float = math.pi / 3, frames: int = 90) -> tuple[list[np.ndarray], list[float]]:
        """Frames until the driver turned by `angle` or the mechanism locks (returned shorter)."""
        total = angle / max(abs(self.omega), 1e-9)
        qs, ts = [], []
        q = self.q0()
        prev = q
        for k in range(frames + 1):
            t = total * k / frames
            guess = q + (q - prev) if k > 1 else q
            try:
                q_new = self.solve(t, guess)
            except ValueError:
                break
            prev, q = q, q_new
            qs.append(q)
            ts.append(t)
        return qs, ts
