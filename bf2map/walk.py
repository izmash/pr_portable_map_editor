"""Chodzenie po mapie jako żołnierz: teren, ściany, podłogi, sufity i skok.

Wysokości oczu: poseCameraPosition z objects/soldiers/common (0.47, -0.05, -0.63) plus 1 m, co zgadza się z najwyższą osłoną,
nad którą żołnierz jeszcze strzela (1.47, 0.95, 0.37 m). Prędkości podał deweloper PR na forum (p=1971051).
Prześwity i skok: „Static/Mapping Size Guides” na forum PR (t=75853).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import colmesh, objects as ob

STAND, CROUCH, PRONE = 0, 1, 2
EYE = (1.47, 0.95, 0.37)
TALL = (1.7, 1.4, 0.52)
SPEED = (3.9, 2.0, 0.8)
SPRINT, SWIM = 7.0, 2.1
RADIUS, STEP, GRAVITY = 0.25, 0.3, 14.73
JUMP = 1.37, 1.45, 1.62                         # najwyższa przeszkoda z miejsca, w marszu i w sprincie
STEEP = np.tan(np.radians(46))                  # stromszego zbocza terenu nie da się podejść
FLOOR = np.cos(np.radians(60))                  # bardziej stroma ściana modelu nie jest podłogą


def pick_col(m: colmesh.ColMesh) -> colmesh.Col | None:
    """Siatka, o którą opierają się żołnierze."""
    if not m.geoms or not m.geoms[0] or not m.geoms[0][0]:
        return None
    c = m.geoms[0][0]
    if c[0].kind is None:
        return c[2] if len(c) > 2 else c[-1]
    return next((q for q in c if q.kind == 2), None) or next((q for q in c if q.kind == 1), None)


def closest(p: np.ndarray, T: np.ndarray) -> np.ndarray:
    """Najbliższy punkt każdego trójkąta (n, 3, 3) do p (n, 3)."""
    a, b, c = T[:, 0], T[:, 1], T[:, 2]
    ab, ac, ap = b - a, c - a, p - a
    dot = lambda u, v: np.einsum("ij,ij->i", u, v)
    n = np.cross(ab, ac)
    nn = np.maximum(dot(n, n), 1e-12)
    w = dot(np.cross(ab, ap), n) / nn
    v = dot(np.cross(ap, ac), n) / nn
    inside = (v >= 0) & (w >= 0) & (v + w <= 1)
    out = a + ab * v[:, None] + ac * w[:, None]
    best = np.where(inside, 0.0, np.inf)
    for s, e in ((a, ab), (a, ac), (b, c - b)):
        t = np.clip(dot(p - s, e) / np.maximum(dot(e, e), 1e-12), 0, 1)
        q = s + e * t[:, None]
        d = dot(p - q, p - q)
        k = d < best
        out[k], best[k] = q[k], d[k]
    return out


class World:
    """Trójkąty kolizji wokół gracza."""

    def __init__(self, height, sea: float = -1e9, half: float = 1e9):
        self.height, self.sea, self.half = height, sea, half
        self.files: dict[str, np.ndarray] = {}
        self.models: dict[str, np.ndarray] = {}
        self.groups: list = []                  # (pozycje (n, 3), macierze (n, 3, 3), numery nazw, nazwy, nazwa -> trójkąty)
        self.at = None
        self._set(np.zeros((0, 3, 3)))

    def _set(self, T: np.ndarray) -> None:
        n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        l = np.linalg.norm(n, axis=1)
        ok = l > 1e-9
        self.T, self.N = T[ok], n[ok] / l[ok, None]
        self.lo, self.hi = (self.T.min(1), self.T.max(1)) if len(self.T) else (np.zeros((0, 3)),) * 2

    def file(self, f: Path) -> np.ndarray:
        """Trójkąty z .collisionmesh leżącego obok siatki f."""
        f = Path(f).with_suffix(".collisionmesh")
        k = str(f)
        if k not in self.files:
            T = np.zeros((0, 3, 3))
            try:
                c = pick_col(colmesh.load(f))
                if c is not None:
                    T = c.verts[c.faces[:, :3].astype(int)].astype(float)
            except (OSError, ValueError, IndexError):
                pass
            self.files[k] = T
        return self.files[k]

    def of_object(self, lib: ob.Library, name: str) -> np.ndarray:
        if name not in self.models:
            out = []
            for f, m in lib.parts(name):
                T = self.file(Path(f))
                out.append(T @ m[:3, :3].T + m[:3, 3])
            self.models[name] = np.concatenate(out) if out else np.zeros((0, 3, 3))
        return self.models[name]

    def add(self, pos: np.ndarray, rot: np.ndarray, kind: np.ndarray, names: list[str], load) -> None:
        if len(pos):
            self.groups.append((np.asarray(pos, float), rot, np.asarray(kind, int), names, load))
        self.at = None

    def gather(self, p: np.ndarray, reach: float = 9.0) -> None:
        """Zbiera trójkąty w promieniu reach, gdy gracz odszedł od poprzedniego miejsca."""
        if self.at is not None and np.abs(self.at - p).max() < reach - 4:
            return
        self.at, out = p.copy(), []
        for pos, rot, kind, names, load in self.groups:
            for i in np.flatnonzero(np.hypot(pos[:, 0] - p[0], pos[:, 2] - p[2]) < 150):
                T = load(names[kind[i]])
                if len(T):
                    q = T @ rot[i].T + pos[i]
                    k = ((q.min(1) < p + reach) & (q.max(1) > p - reach)).all(1)
                    if k.any():
                        out.append(q[k])
        self._set(np.concatenate(out) if out else np.zeros((0, 3, 3)))

    def _over(self, x: float, z: float) -> tuple[np.ndarray, np.ndarray]:
        """Wysokości i normalne poziomych ścian modeli nad i pod punktem."""
        if not len(self.T):
            return np.zeros(0), np.zeros(0)
        k = np.flatnonzero((self.lo[:, 0] <= x) & (self.hi[:, 0] >= x) & (self.lo[:, 2] <= z) & (self.hi[:, 2] >= z)
                           & (np.abs(self.N[:, 1]) > 0.05))
        T = self.T[k]
        a, b, c = T[:, 0], T[:, 1], T[:, 2]
        d = (b[:, 2] - c[:, 2]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 2] - c[:, 2])
        d = np.where(np.abs(d) < 1e-12, 1e-12, d)
        u = ((b[:, 2] - c[:, 2]) * (x - c[:, 0]) + (c[:, 0] - b[:, 0]) * (z - c[:, 2])) / d
        v = ((c[:, 2] - a[:, 2]) * (x - c[:, 0]) + (a[:, 0] - c[:, 0]) * (z - c[:, 2])) / d
        ok = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6)
        return (u * a[:, 1] + v * b[:, 1] + (1 - u - v) * c[:, 1])[ok], np.abs(self.N[k, 1])[ok]

    def floor(self, x: float, z: float, top: float) -> float:
        """Najwyższa podłoga nie wyżej niż top."""
        g = float(self.height(x, z))
        y, n = self._over(x, z)
        y = y[(y <= top) & (n > FLOOR)]
        best = float(y.max()) if len(y) else -np.inf
        return max(best, g) if g <= top or not len(y) else best

    def ceiling(self, x: float, z: float, above: float) -> float:
        y, _ = self._over(x, z)
        y = y[y > above]
        return float(y.min()) if len(y) else np.inf

    def push(self, p: np.ndarray, tall: float) -> tuple[np.ndarray, bool]:
        """Odsuwa gracza od ścian. Zwraca pozycję i to, czy się zmieścił."""
        low = min(STEP, tall * 0.4) if tall > 1 else 0.12
        ys = np.linspace(low + RADIUS, max(tall - RADIUS, low + RADIUS), 4 if tall > 1 else 1)
        k = ((self.lo[:, 0] < p[0] + 0.6) & (self.hi[:, 0] > p[0] - 0.6) & (self.lo[:, 2] < p[2] + 0.6) & (self.hi[:, 2] > p[2] - 0.6)
             & (self.lo[:, 1] < p[1] + tall) & (self.hi[:, 1] > p[1] + low) & (np.abs(self.N[:, 1]) <= FLOOR))
        if not k.any():
            return p, True
        T, N, p = self.T[k], self.N[k], p.copy()
        deep = 0.0
        for _ in range(6):
            deep, move = 0.0, None
            for y in ys:
                c = p + (0, y, 0)
                q = closest(np.broadcast_to(c, (len(T), 3)), T)
                d = c - q
                l = np.linalg.norm(d, axis=1)
                i = int(np.argmin(l))
                if RADIUS - l[i] > deep:
                    h = np.array([d[i, 0], 0.0, d[i, 2]])
                    m = np.linalg.norm(h)
                    if m < 1e-4:
                        h = np.array([N[i, 0], 0.0, N[i, 2]])
                        m = max(np.linalg.norm(h), 1e-6)
                    need = np.sqrt(max(RADIUS ** 2 - d[i, 1] ** 2, 0)) - np.hypot(d[i, 0], d[i, 2])
                    deep, move = RADIUS - l[i], h / m * max(need, 0)
            if move is None or deep < 1e-3:
                return p, True
            p += move * 1.001
        return p, deep < 0.04


@dataclass
class Soldier:
    world: World
    pos: np.ndarray                             # stopy
    pose: int = STAND
    vy: float = 0.0
    ground: bool = True
    swim: bool = False
    head: float = EYE[STAND]                    # płynna wysokość oczu
    lift: float = field(default=0.0)            # wygładzenie progów i schodów

    def place(self, x: float, z: float, top: float | None = None) -> None:
        self.pos = np.array([x, 0.0, z], float)
        self.pos[1] = float(self.world.height(x, z)) if top is None else top
        self.world.at = None
        self.world.gather(self.pos)
        self.pos[1] = self.world.floor(x, z, self.pos[1] + STEP)
        self.pos, _ = self.world.push(self.pos, TALL[self.pose])
        self.pos[1], self.vy, self.ground, self.lift = self.world.floor(self.pos[0], self.pos[2], self.pos[1] + STEP), 0.0, True, 0.0

    @property
    def eye(self) -> np.ndarray:
        return self.pos + (0, self.head + self.lift, 0)

    @property
    def calm(self) -> bool:
        return self.ground and abs(self.head - EYE[self.pose]) < 1e-3 and abs(self.lift) < 1e-3

    def set_pose(self, pose: int) -> bool:
        """Wstać można tylko wtedy, gdy jest miejsce nad głową."""
        if TALL[pose] > TALL[self.pose]:
            if self.world.ceiling(self.pos[0], self.pos[2], self.pos[1] + 0.3) < self.pos[1] + TALL[pose]:
                return False
            p, ok = self.world.push(self.pos, TALL[pose])
            if not ok:
                return False
            self.pos[[0, 2]] = p[[0, 2]]
        self.pose = pose
        return True

    def jump(self, speed: float) -> None:
        if self.ground and self.pose == STAND and not self.swim:
            h = JUMP[0 if speed < 0.1 else 2 if speed > 5 else 1] - STEP
            self.vy, self.ground = float(np.sqrt(2 * GRAVITY * h)), False

    def speed(self, sprint: bool) -> float:
        return SWIM if self.swim else SPRINT if sprint and self.pose == STAND else SPEED[self.pose]

    def step(self, dt: float, way, sprint: bool = False) -> None:
        """way: kierunek (x, z) w poziomie, długość do 1."""
        W, tall = self.world, TALL[self.pose]
        W.gather(self.pos)
        d = np.array(way, float) * self.speed(sprint) * dt
        n = max(int(np.ceil(max(np.hypot(*d), abs(self.vy) * dt) / 0.1)), 1)
        for _ in range(n):
            for m in ((d[0], d[1]), (d[0], 0.0), (0.0, d[1])) if d.any() else ():
                if (m[0] or m[1]) and self._shift(m[0] / n, m[1] / n, tall):
                    break
            self._fall(dt / n, tall)
        k = 1 - np.exp(-dt * 12)
        self.head += (EYE[self.pose] - self.head) * k
        self.lift *= 1 - k
        if abs(self.head - EYE[self.pose]) < 1e-3:
            self.head = EYE[self.pose]
        if abs(self.lift) < 1e-3:
            self.lift = 0.0

    def _shift(self, dx: float, dz: float, tall: float) -> bool:
        W, p = self.world, self.pos
        q = p + (dx, 0, dz)
        if max(abs(q[0]), abs(q[2])) > W.half - 0.5:
            return False
        q, ok = W.push(q, tall)
        if not ok:
            return False
        a, b = float(W.height(p[0], p[2])), float(W.height(q[0], q[2]))
        far = np.hypot(q[0] - p[0], q[2] - p[2])
        if a <= p[1] + STEP and b > p[1] + 0.02 and b - a > STEEP * far + 1e-4 and W.floor(q[0], q[2], p[1] + STEP) <= b:
            return False                         # za strome zbocze
        if W.ceiling(q[0], q[2], p[1] + 0.5 * tall) < max(p[1], W.floor(q[0], q[2], p[1] + STEP)) + tall:
            return False                         # za niski strop
        self.pos = np.array([q[0], p[1], q[2]])
        return True

    def _support(self) -> float:
        x, y, z = self.pos
        f = self.world.floor(x, z, y + STEP)
        if f < y - STEP:                         # stoję na krawędzi albo nad szparą
            e = RADIUS * 0.6
            f = max(self.world.floor(x + a, z + b, y + 0.05) for a, b in ((e, 0), (-e, 0), (0, e), (0, -e)))
        return f

    def _fall(self, dt: float, tall: float) -> None:
        f, y = self._support(), self.pos[1]
        deep = self.world.sea - 1.3
        self.swim = f < deep and y <= deep + 0.05
        if self.swim:
            self.pos[1], self.vy, self.ground = min(max(y, deep - 0.0), deep), 0.0, True
            return
        if self.ground and f >= y - STEP - 0.05 or self.vy <= 0 and f >= y:
            self.lift = float(np.clip(self.lift + y - f, -0.4, 0.4)) if self.ground else 0.0
            self.pos[1], self.vy, self.ground = f, 0.0, True
            return
        self.ground = False
        self.vy = max(self.vy - GRAVITY * dt, -50.0)
        y += self.vy * dt
        if self.vy > 0:
            c = self.world.ceiling(self.pos[0], self.pos[2], self.pos[1] + 0.5 * tall)
            if y + tall > c:
                y, self.vy = c - tall, 0.0
        elif y <= f:
            y, self.vy, self.ground = f, 0.0, True
        self.pos[1] = y
