"""Fences along a line: whole pieces of different lengths, broken ones between them, posts, openings and gates, a little uneven."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import objects as ob


@dataclass(frozen=True)
class Kit:
    """whole, broken: name -> (from, to), where the joints lie on the piece's own axis. The lengths come from the models and from how
    the pieces follow one another on the maps of PR."""
    title: str
    whole: dict
    broken: dict = field(default_factory=dict)
    axis: str = "x"
    first: str = ""                                     # a post before the first piece: the pieces have theirs at the far end
    last: str = ""                                      # a post after the last piece
    every: str = ""                                     # a post at every joint
    gates: tuple = ()                                   # (length, ((name, height above the ground, share), …)): posts and wings
    loose: bool = False                                 # separate blocks: each may stand a little askew
    mixed: bool = False                                 # the whole pieces are variants to mix, not only lengths


def _mid(length: float) -> tuple[float, float]:
    return -length / 2, length / 2


def _lengths(pattern: str, *lengths, unit: float = 1.0) -> dict:
    return {pattern.format(n): _mid(n * unit) for n in lengths}


WOOD = "wooden_fence_gate_"
KITS = (
    Kit("Wooden fence", {f"wooden_fence_{n:03}m": _mid(n) for n in (4, 8, 20)},
        {"wooden_fence_008m_break01": _mid(8), "wooden_fence_008m_break02": _mid(8), "wooden_fence_016m_broken": _mid(16)}, first="wooden_fence_post",
        gates=(4.2, ((WOOD + "posts_4m",), (WOOD + "wood_4m", WOOD + "metal_4m")))),
    Kit("Wooden fence, two beams", {"fence_wood_nondestroyable": _mid(6)}),
    Kit("Wooden fence, two beams (can be destroyed)", {"fence_wood_destroyable": _mid(6)}),
    Kit("Tall plank fence", {"fencenew": _mid(6)}, {"fence_wide": _mid(6)}),
    Kit("Corrugated fence, brown (can be destroyed)", {"fence_corr_destroyable": _mid(6)}),
    Kit("Wire fence (can be destroyed)", {"fence_wire_destroyable": _mid(6)}),
    Kit("Concrete wall with pillars", {"conc_wall_dest_8m": _mid(8.2), "conc_wall_dest_6m": _mid(6.2)},
        {"conc_wall_wreck_8m": _mid(8.2), "conc_wall_wreck_6m": _mid(6.2)}, every="conc_wall_pillar"),
    Kit("Mud wall", {"wall_v3_nondestroyable": (0, 4)}),
    Kit("Jersey barriers", {"jersey_barrier_plain": _mid(3.1), "jersey_barrier_striped": _mid(3.1)}, loose=True, mixed=True),
    Kit("Jersey barriers, plain", {"jersey_barrier_1": _mid(3.1)}, loose=True),
    Kit("Concrete barriers", {"conc_barrier_v2": _mid(4.02), "conc_barrier_v1": _mid(2.08)}, {"conc_barrier_dest": _mid(4.02)}, loose=True),
    Kit("Tall concrete barriers", {"conc_barrier_high": (-1, 0)}),
    Kit("Hesco with wire", _lengths("hesco_l_{:02}m", 5, 10, 20, unit=.985)),
    Kit("Hesco without wire", _lengths("hesco_l_nowire_{:02}m", 5, 10, 20, unit=.985)),
    Kit("Low hesco", {"hesco_low_nowire_10m": _mid(10.1)}),
    Kit("Green hesco, low", _lengths("hesco2_mil1_low_{:02}m", 2, 4, 8, 16)),
    Kit("Green hesco, high", _lengths("hesco2_mil1_high_{:02}m", 2, 4, 8, 16)),
    Kit("Green hesco, wide", _lengths("hesco2_mil7_{:02}m", 2, 4, 8, 16)),
    Kit("Village fence", {"bg_villagefence_merged": _mid(3.94)}, {"bg_villagefence_damaged_merged": _mid(3.94)}, first="bg_villagefence_post"),
    Kit("Pasture fence", {"bg_eufence": _mid(15.74)}, {"bg_eufence_damaged": _mid(15.74)}, first="bg_eufence_post"),
    Kit("Ranch fence", {"w_fence_8ft": (-2.44, 0), "w_fence_16ft": (-4.88, 0), "w_fence_32ft": (-9.75, 0)}, {"w_fence_32ft_dest": (-9.75, 0)}, "z",
        first="w_fence_post"),
    Kit("Picket fence", {"w_fence_picket": _mid(4.18)}, axis="z"),
    Kit("Wire mesh fence", _lengths("wirefence_{}m", 3, 6, 12, 24), {"wirefence_24m_hole": _mid(24)}, first="wirefence_end"),
    Kit("Corrugated fence, 3 m", _lengths("fence_corrugated_3x{}m", 12, 24),
        {"fence_corrugated_3x12m_broken": _mid(12), "fence_corrugated_3x24m_broken": _mid(24)}, last="fence_corrugated_pole_3m"),
    Kit("Corrugated fence, 6 m", {"fence_corrugated_6x12m": _mid(12)}, last="fence_corrugated_pole_6m"),
    Kit("Wire on a low wall, Ukraine", {f"a_wirefence_{n}m": (0, n) for n in (2, 6, 10)}, {"a_wirefence_2m_broken": (0, 2)}, "z", last="a_wirefence_pole"),
    Kit("Concrete fence, Ukraine", {f"concrete_fence_ukraine_{n}m": (0, n * 1.05) for n in (2, 6, 10)}, axis="z", last="concrete_fence_ukraine_pole"),
    Kit("Metal fence, Ukraine", {f"metal_fence_ukraine_{n}m": (0, n) for n in (2, 6, 10)}, {"metal_fence_ukraine_2m_broken": (0, 2)}, "z",
        last="metal_fence_ukraine_pole"),
    Kit("Brick and plank fence, Ukraine", {"ukraine_brickplank_fence_2m": (0, 2.34), "ukraine_brickplank_fence_10m": (0, 11.74)},
        {"ukraine_brickplank_fence_2m_broken": (0, 2.34), "ukraine_brickplank_fence_10m_broken": (0, 11.74)}, "z", last="ukraine_brickplank_fence_pillar"),
    Kit("Industrial wall, Ukraine", {"ukraine_ind_wall_2m": (0, 2.3), "ukraine_ind_wall_10m": (0, 11.5)},
        {"ukraine_ind_wall_10m_hole": (0, 11.5), "ukraine_ind_wall_2m_broken": (0, 2.3)}, "z", last="ukraine_ind_wall_pillar"),
    Kit("Dry stone wall", {f"stonefence_{n}m": _mid(n * .97) for n in (5, 10, 20)}, axis="z"),
    Kit("Rounded stone wall", {"stonewall_10m": (0, 9.9), "stonewall_20m": (0, 19.8)}),
    Kit("Brick wall with pillars", {"b_wall_15ft": _mid(4.86), "b_wall_30ft": _mid(9.44)}, {"b_wall_15ft_dest": _mid(4.86)}, every="b_wall_end"),
    Kit("Block wall", {"blockwall_v1": (-5.05, 0)}),
    Kit("Log barrier", {"log_barr_30ft": _mid(9.34)}),
    Kit("Railway sleepers", {"sleeper_wall_6m": _mid(5.95)}),
)


@dataclass
class Style:
    broken: float = 0.1                                 # share of the length with broken pieces
    missing: float = 0.0                                # share of the length left empty
    uneven: float = 0.3                                 # 0 straight as a ruler, 1 crooked
    lift: float = 0.0
    slope: bool = True
    flip: bool = False
    longest: float = 24.0


@dataclass
class Plan:
    objs: list = field(default_factory=list)
    joints: list = field(default_factory=list)          # places in the world
    length: float = 0.0
    broken: int = 0
    gates: int = 0


def available(lib) -> list[Kit]:
    """Kits whose pieces are in the mod, without the pieces that are not."""
    from dataclasses import replace
    out = []
    has = lambda n: n in lib.templates and lib.bounds(n) is not None
    for k in KITS:
        whole = {n: v for n, v in k.whole.items() if has(n)}
        if not whole:
            continue
        post = {q: getattr(k, q) if has(getattr(k, q)) else "" for q in ("first", "last", "every")}
        g = k.gates and (k.gates[0], tuple(tuple(n for n in part if has(n)) for part in k.gates[1]))
        out.append(replace(k, whole=whole, broken={n: v for n, v in k.broken.items() if has(n)}, gates=g if g and all(g[1]) else (), **post))
    return out


def _turned(d: np.ndarray, axis: str, lean: float) -> np.ndarray:
    """Rotation with the piece's own axis along d, leaning to the side by some radians."""
    d = d / np.linalg.norm(d)
    side = np.cross(d, [0, 1, 0]) if axis == "x" else np.cross([0, 1, 0], d)
    side /= np.linalg.norm(side)
    up = np.cross(side, d) if axis == "x" else np.cross(d, side)
    up, side = up * math.cos(lean) + side * math.sin(lean), side * math.cos(lean) - up * math.sin(lean)
    return np.stack([d, up, side] if axis == "x" else [side, up, d], 1)


class _Builder:
    def __init__(self, lv, lib, kit: Kit, st: Style, rng, blocked):
        self.lv, self.lib, self.kit, self.st, self.rng, self.blocked = lv, lib, kit, st, rng, blocked
        self.out, self.open, self.lean = Plan(), False, 0.0
        n = lambda d: [(k, b - a) for k, (a, b) in d.items()]
        self.whole = sorted((q for q in n(kit.whole) if q[1] <= max(st.longest, min(v for _, v in n(kit.whole)))), key=lambda q: q[1])
        self.bad = sorted((q for q in n(kit.broken) if q[1] <= max(st.longest, self.whole[0][1])), key=lambda q: q[1])
        self.small = self.whole[0][1]

    def ground(self, x, z):
        return float(self.lv.height_at(x, z))

    def joint(self, p, exact=False) -> np.ndarray:
        """A joint on the ground, a few centimetres off. The pieces reach from one to the next, so no gaps open."""
        u = 0 if exact or self.kit.loose else self.st.uneven
        x, z = np.asarray(p, float) + self.rng.normal(0, .06 * u, 2)
        return np.array([x, self.ground(x, z) + self.st.lift - abs(self.rng.normal(0, .05 * u)), z])

    def put(self, name: str, a: np.ndarray, d: np.ndarray, start: float, axis: str, lean: float = 0.0, up: float | None = None):
        """name with the point start of its axis at a, along d. up: its own height, instead of standing on the ground."""
        if not self.st.slope:
            d = d * (1, 0, 1)
        R = _turned(d, axis, lean)
        base = self.lib.base(name) if up is None else -up
        q = a - R @ (np.array([start, base, 0.0]) if axis == "x" else np.array([0.0, base, start]))
        y, p, r = ob.angles(R)
        t = self.lib.templates.get(name.lower())
        self.out.objs.append(ob.Obj(t.name if t else name, 0, 0, 0).moved(x=q[0], y=q[1], z=q[2], yaw=y, pitch=p, roll=r))

    def post(self, name: str, a: np.ndarray, d: np.ndarray):
        if name:
            self.put(name, a, d * (1, 0, 1), 0.0, self.kit.axis, self.lean + self.rng.normal(0, .02) * self.st.uneven)

    def fits(self, p, u, length) -> bool:
        """Long pieces only where the ground is straight, so that they neither float nor sink."""
        s = np.linspace(0, length, max(int(length), 2) + 1)
        h = np.asarray(self.lv.height_at(p[0] + u[0] * s, p[1] + u[1] * s), float)
        return bool(np.abs(h - np.interp(s, [0, length], [h[0], h[-1]])).max() < .25)

    def pick(self, p, u, left):
        """(name or None for a gap, length) of the next piece."""
        r, st = self.rng, self.st
        ok = [q for q in self.whole if q[1] <= left + self.small / 2 and (q[1] == self.small or self.fits(p, u, q[1]))] or self.whole[:1]
        same = [q for q in ok if q[1] > ok[-1][1] - .01] if self.kit.mixed else ok[-1:]
        good = same[int(r.integers(len(same)))]
        bad = [q for q in self.bad if q[1] <= left + self.small / 2 and self.fits(p, u, q[1])]
        bad = bad[int(r.integers(len(bad)))] if bad else None
        # shares of the length, not of the pieces
        w = [max(1 - st.broken * bool(bad) - st.missing, 0) / good[1], st.broken / bad[1] if bad else 0, st.missing / self.small]
        k = r.choice(3, p=np.array(w) / sum(w)) if sum(w) else 0
        return good if k == 0 else bad if k == 1 else (None, self.small)

    def close(self, a, d):
        """The end of a stretch: before a gap, a gate, a road, or at the very end."""
        if self.open:
            self.post(self.kit.last or self.kit.every, a, d)
        self.open = False

    def piece(self, name, a, b):
        d = b - a
        if not self.open:
            self.post(self.kit.first or self.kit.every, a, d)
        elif self.kit.every:
            self.post(self.kit.every, a, d)
        self.open = True
        src = self.kit.whole if name in self.kit.whole else self.kit.broken
        start, end = src[name]
        self.out.broken += name in self.kit.broken
        self.lean = .7 * self.lean + float(self.rng.normal(0, .025)) * self.st.uneven          # neighbours lean alike
        if self.kit.loose:
            t = self.rng.normal(0, .035) * self.st.uneven
            m, d = (a + b) / 2 + np.array([*self.rng.normal(0, .05, 1), 0, *self.rng.normal(0, .05, 1)]) * self.st.uneven, ob.rotation(math.degrees(t), 0, 0) @ d
            a = m - d / 2
        # a jittered stretch is a little shorter or longer than the piece: the difference goes to both ends
        n = np.linalg.norm(d)
        a = a + d / n * (n - (end - start)) / 2
        if not self.st.slope:
            a = a * (1, 0, 1) + np.array([0, (self.ground(a[0], a[2]) + self.ground(b[0], b[2])) / 2 + self.st.lift, 0])
        self.put(name, a, d, start, self.kit.axis, 0.0 if self.kit.loose else self.lean)

    def run(self, p, a, v):
        """From the joint a at p towards v. Returns the last joint, which is at most half a piece from v."""
        v = np.asarray(v, float)
        u = v - p
        if not u.any():
            return p, a
        u = u / np.hypot(*u)
        while True:
            left = float((v - p) @ u)                   # negative after a piece that reaches beyond v: never back again
            if left <= self.small / 2 + 1e-6:
                return p, a
            name, length = self.pick(p, u, left)
            if self.blocked is not None and any(self.blocked(*(p + u * t)) for t in np.arange(0, length + .1, 1.0)):
                name, length = next(((n, k) for n, k in self.whole[::-1] if k < length and not any(
                    self.blocked(*(p + u * t)) for t in np.arange(0, k + .1, 1.0))), (None, 1.0))
            q = p + u * length
            b = self.joint(q)
            if name is None:
                self.close(a, b - a)
            else:
                self.piece(name, a, b)
                self.out.length += length
            self.out.joints.append(b)
            p, a = q, b

    def gate(self, p, a, u):
        """An opening from p along u, with posts and a wing if the kit has them."""
        n = self.kit.gates[0] if self.kit.gates else 4.0
        q = p + u * n
        b = self.joint(q, exact=True)
        d = b - a
        self.close(a, d)
        if self.kit.gates:
            m, names = (a + b) / 2, [g[int(self.rng.integers(len(g)))] for g in self.kit.gates[1]]
            for name in names:
                self.put(name, m, d * (1, 0, 1), 0.0, "x")
        self.out.gates += 1
        self.out.joints.append(b)
        return q, b


def plan(lv, lib, kit: Kit, pts, st: Style, seed: int = 0, blocked=None) -> Plan:
    """pts: (x, z) or (x, z, True) for an opening there. blocked(x, z): places without a fence, e.g. roads."""
    pts = [(p[0], p[1], len(p) > 2 and bool(p[2])) for p in (pts[::-1] if st.flip else pts)]
    B = _Builder(lv, lib, kit, st, np.random.default_rng(seed), blocked)
    if len(pts) < 2:
        return B.out
    n = kit.gates[0] if kit.gates else 4.0
    p = np.array(pts[0][:2], float)
    way = np.array(pts[1][:2], float) - p
    way /= max(np.hypot(*way), 1e-9)
    a = B.joint(p, exact=True)
    B.out.joints.append(a)
    if pts[0][2]:
        p, a = B.gate(p, a, way)
    for x, z, gate in pts[1:]:
        v = np.array([x, z], float)
        e = v - p
        if np.hypot(*e) > 1e-6:
            way = e / np.hypot(*e)
        p, a = B.run(p, a, v - way * n / 2 if gate else v)
        if gate:
            p, a = B.gate(p, a, way)
    if B.open:
        B.close(a, np.array([way[0], 0, way[1]]))
    return B.out
