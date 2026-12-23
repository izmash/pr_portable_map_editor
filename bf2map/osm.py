"""Drogi z OpenStreetMap: pobranie, łączenie odcinków i zamiana na drogi BF2."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import requests

from .i18n import _t
from . import edit, roads
from .geo import HEADERS, Frame, GeoError, Progress
from .level import Level

SERVERS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
           "https://overpass.kumi.systems/api/interpreter")
ATTRIBUTION = _t("Drogi: © autorzy OpenStreetMap, licencja ODbL")
PREFIX = "osm_"


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    template: str       # domyślny rodzaj drogi z Project Reality
    prio: int           # na skrzyżowaniu wyższy leży na wierzchu
    on: bool = True


KINDS = [
    Kind("main", _t("Główne"), "paved1lane", 6),
    Kind("local", _t("Lokalne"), "city_temp_road_6m", 5),
    Kind("street", _t("Ulice i dojazdy"), "RR_Suburbs_XP2", 4),
    Kind("cobble", _t("Brukowane"), "stoneroad_qinling", 3),
    Kind("gravel", _t("Szutrowe"), "gravel_road_xpack", 2),
    Kind("dirt", _t("Gruntowe i polne"), "dirtroad", 1),
    Kind("drive", _t("Podjazdy i alejki parkingów"), "RR_Suburbs_XP2", 0, False),
    Kind("path", _t("Ścieżki i chodniki"), "dirt_path_xpack", 0, False),
]
BY_KEY = {k.key: k for k in KINDS}

_MAIN = {"motorway", "trunk", "primary", "secondary"}
_LOCAL = {"tertiary", "unclassified", "road"}
_STREET = {"residential", "living_street", "service", "pedestrian"}
_PATH = {"footway", "path", "cycleway", "bridleway"}
_COBBLE = {"sett", "cobblestone", "unhewn_cobblestone"}
_GRAVEL = {"gravel", "fine_gravel", "compacted", "pebblestone", "chipseal"}
_DIRT = {"unpaved", "dirt", "earth", "ground", "grass", "mud", "sand", "clay", "woodchips"}


def classify(tags: dict) -> str | None:
    """Rodzaj drogi albo None, gdy na mapie nie ma jej czego szukać."""
    h = tags.get("highway", "").removesuffix("_link")
    if tags.get("area") == "yes" or tags.get("tunnel", "no") != "no" or tags.get("indoor") == "yes":
        return None
    s = tags.get("surface", "").split(";")[0].split(":")[0]
    if h in _PATH:
        return "path"
    if h == "track":
        if s in _COBBLE:
            return "cobble"
        if s in _DIRT:
            return "dirt"
        return "gravel" if s in _GRAVEL or tags.get("tracktype") in ("grade1", "grade2") or s else "dirt"
    if h == "service" and tags.get("service") in ("driveway", "parking_aisle", "drive-through", "emergency_access"):
        return "drive"
    if h not in _MAIN | _LOCAL | _STREET:
        return None
    if s in _COBBLE:
        return "cobble"
    if s in _GRAVEL:
        return "gravel"
    if s in _DIRT:
        return "dirt"
    return "main" if h in _MAIN else "local" if h in _LOCAL else "street"


# ---------------------------------------------------------------- pobieranie
def fetch(fr: Frame, half: float, progress: Progress = lambda s: None, what: str = "highway") -> list[dict]:
    """Drogi (highway) albo budynki (building) w kwadracie mapy jako lista way z geometrią."""
    e = half * 1.02
    q = np.linspace(-e, e, 5)
    x = np.r_[q, q, np.full(5, -e), np.full(5, e)]
    z = np.r_[np.full(5, -e), np.full(5, e), q, q]
    lon, lat = fr.lonlat(x, z)
    box = f"{lat.min():.6f},{lon.min():.6f},{lat.max():.6f},{lon.max():.6f}"
    query = f'[out:json][timeout:40];way["{what}"]({box});out tags geom;'
    err = _t("brak odpowiedzi")
    for i, url in enumerate((SERVERS[0], *SERVERS)):
        progress(_t("Pobieram z OpenStreetMap ({0})").format(url.split('/')[2]))
        try:
            r = requests.post(url, data={"data": query}, headers=HEADERS, timeout=(10, 60))
            if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
                d = r.json()
                if d.get("elements") or "error" not in d.get("remark", ""):
                    return [w for w in d["elements"] if len(w.get("geometry", ())) > 1]
                err = d["remark"]
            else:
                err = _t("serwer zajęty ({0})").format(r.status_code)
        except (requests.RequestException, ValueError) as ex:
            err = type(ex).__name__
        if i == 0:
            time.sleep(3)
    raise GeoError(_t("Nie udało się pobrać danych z OpenStreetMap: {0}. Spróbuj za kilka minut.").format(err))


def outlines(ways: list[dict], fr: Frame, half: float) -> list[np.ndarray]:
    """Obrysy budynków w metrach mapy, bez ruin, wiat i tego, co leży za krawędzią."""
    out = []
    for w in ways:
        t, g = w.get("tags", {}), w["geometry"]
        if len(g) < 4 or t.get("building") in ("no", "roof", "ruins", "collapsed") or t.get("location") == "underground":
            continue
        e, n = fr.tm.fwd(np.array([p["lat"] for p in g]), np.array([p["lon"] for p in g]))
        x, z = e - fr.e0, n - fr.n0
        P = np.stack([x, z], 1)[:-1]
        if np.abs(P).max() < half - 3:
            out.append(P)
    return out


# ---------------------------------------------------------------- geometria
@dataclass
class Line:
    kind: str
    pts: np.ndarray                 # (n, 2) metry na mapie
    open_start: bool = True         # czy to prawdziwy koniec drogi (a nie podział albo krawędź mapy)
    open_end: bool = True
    closed: bool = False

    @property
    def length(self) -> float:
        return float(np.hypot(*np.diff(self.pts, axis=0).T).sum())


@dataclass
class Network:
    lines: list[Line] = field(default_factory=list)
    bridges: list[tuple[float, float]] = field(default_factory=list)     # środki pominiętych mostów

    def summary(self) -> dict[str, tuple[int, float]]:
        out = {}
        for l in self.lines:
            n, d = out.get(l.kind, (0, 0.0))
            out[l.kind] = n + 1, d + l.length
        return out


def _clip(P: np.ndarray, half: float) -> list[tuple[np.ndarray, bool, bool]]:
    """Części łamanej wewnątrz kwadratu mapy i informacja, które końce są ucięte."""
    out, cur, cut0 = [], [], False
    for a, b in zip(P[:-1], P[1:]):
        d, t0, t1 = b - a, 0.0, 1.0
        for k in (0, 1):
            for s in (-1, 1):
                den, num = s * d[k], half - s * a[k]
                if abs(den) < 1e-12:
                    if num < 0:
                        t0, t1 = 1.0, 0.0
                elif den > 0:
                    t1 = min(t1, num / den)
                else:
                    t0 = max(t0, num / den)
        if t0 >= t1:
            continue
        if t0 > 0 or not cur:
            cur, cut0 = [a + t0 * d], t0 > 0
        cur.append(a + t1 * d)
        if t1 < 1:
            out.append((np.array(cur), cut0, True))
            cur = []
    if len(cur) > 1:
        out.append((np.array(cur), cut0, False))
    return out


def _join(ways: list[tuple[str, list, np.ndarray]]) -> list[tuple[str, np.ndarray]]:
    """Łączy odcinki tego samego rodzaju, które przechodzą w siebie prosto przez wspólny punkt."""
    ends: dict[tuple, list[tuple[int, int]]] = {}
    for i, (kind, ids, _) in enumerate(ways):
        if ids[0] != ids[-1]:
            ends.setdefault((kind, ids[0]), []).append((i, 0))
            ends.setdefault((kind, ids[-1]), []).append((i, 1))

    def out_dir(i, e):
        P = ways[i][2] if e == 0 else ways[i][2][::-1]
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        q = np.array([np.interp(min(8.0, s[-1]), s, P[:, k]) for k in (0, 1)]) - P[0]
        return q / max(np.hypot(*q), 1e-9)

    link: dict[tuple[int, int], tuple[int, int]] = {}
    for group in ends.values():
        pairs = []
        for a in range(len(group)):
            for b in range(a + 1, len(group)):
                if group[a][0] != group[b][0]:
                    pairs.append((float(out_dir(*group[a]) @ out_dir(*group[b])), a, b))
        used = set()
        limit = 0.0 if len(group) == 2 else -0.64      # zwykłe przedłużenie może skręcać do 90°, na rozwidleniu do 50°
        for c, a, b in sorted(pairs):
            if c <= limit + 1e-9 and a not in used and b not in used:
                used |= {a, b}
                link[group[a]], link[group[b]] = group[b], group[a]
    seen, out = set(), []
    order = sorted(range(len(ways)), key=lambda i: ((i, 0) in link) + ((i, 1) in link))   # najpierw od wolnych końców
    for i in order:
        if i in seen:
            continue
        e = 0 if (i, 0) not in link else 1             # wejście od strony wolnego końca
        parts, cur = [], (i, e)
        while cur and cur[0] not in seen:
            seen.add(cur[0])
            P = ways[cur[0]][2]
            parts.append((P if cur[1] == 0 else P[::-1])[1 if parts else 0:])
            cur = link.get((cur[0], 1 - cur[1]))
        out.append((ways[i][0], np.concatenate(parts)))
    return out


def build(ways: list[dict], fr: Frame, half: float, max_len: float = 1500.0, bridge: float = 12.0) -> Network:
    """Zamienia dane OSM na łamane w metrach mapy, przycięte do jej granic."""
    net, seg = Network(), []
    for w in ways:
        kind = classify(w.get("tags", {}))
        if kind is None:
            continue
        g = w["geometry"]
        P = np.column_stack(fr.tm.fwd(np.array([p["lat"] for p in g]), np.array([p["lon"] for p in g])))
        P -= (fr.e0, fr.n0)
        keep = np.r_[True, np.hypot(*np.diff(P, axis=0).T) > 0.05]
        P, ids = P[keep], [(round(p["lat"], 7), round(p["lon"], 7)) for p, k in zip(g, keep) if k]
        if len(P) < 2:
            continue
        if w["tags"].get("bridge", "no") != "no" and kind != "path":
            d = float(np.hypot(*np.diff(P, axis=0).T).sum())
            if d > bridge:                              # teren pod mostem to rzeka: tu potrzebny jest obiekt mostu
                m = P[len(P) // 2] if len(P) > 2 else P.mean(0)
                if np.abs(m).max() <= half:
                    net.bridges.append((float(m[0]), float(m[1])))
                continue
        seg.append((kind, ids, P))
    for kind, P in _join(seg):
        closed = bool(np.hypot(*(P[0] - P[-1])) < 0.05)
        for Q, c0, c1 in _clip(P, half):
            whole = closed and not (c0 or c1) and len(Q) == len(P)
            L = Line(kind, Q, not c0, not c1, whole)
            if L.length < 6:
                continue
            k = int(np.ceil(L.length / max_len))
            if k == 1:
                net.lines.append(L)
                continue
            s = np.r_[0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))]
            cuts = np.linspace(0, s[-1], k + 1)
            for j in range(k):
                a, b = cuts[j], cuts[j + 1]
                at = lambda v: [np.interp(v, s, Q[:, 0]), np.interp(v, s, Q[:, 1])]
                R = np.array([at(a), *Q[(s > a + 0.5) & (s < b - 0.5)], at(b)])
                net.lines.append(Line(kind, R, L.open_start and j == 0 and not whole,
                                      L.open_end and j == k - 1 and not whole))
    return net


def _simplify(P: np.ndarray, tol: float) -> np.ndarray:
    """Douglas-Peucker bez rekurencji."""
    keep, todo = np.zeros(len(P), bool), [(0, len(P) - 1)]
    keep[[0, -1]] = True
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        d = P[b] - P[a]
        q = P[a + 1:b] - P[a]
        t = np.clip(q @ d / max(d @ d, 1e-9), 0, 1)
        e = np.hypot(*(q - t[:, None] * d).T)
        i = int(e.argmax())
        if e[i] > tol:
            keep[a + 1 + i] = True
            todo += [(a, a + 1 + i), (a + 1 + i, b)]
    return P[keep]


def _round(P: np.ndarray, radius: float) -> np.ndarray:
    """Zaokrągla narożniki, żeby brzeg drogi się nie zawijał."""
    out = [P[:1]]
    for a, b, c in zip(P[:-2], P[1:-1], P[2:]):
        u, v = a - b, c - b
        lu, lv = np.hypot(*u), np.hypot(*v)
        u, v = u / lu, v / lv
        turn = np.pi - np.arccos(np.clip(u @ v, -1, 1))
        if turn < 0.05:
            out.append(b[None])
            continue
        # łagodne załamania rozciągamy na dłuższy łuk, ale najwyżej 0,5 m od pierwotnej linii
        cut = min(max(radius * np.tan(min(turn, 2.8) / 2), 1 / np.sin(turn / 2)), 0.48 * lu, 0.48 * lv)
        t = np.linspace(0, 1, max(int(turn / 0.12), 2) + 1)[:, None]
        out.append((1 - t) ** 2 * (b + u * cut) + 2 * t * (1 - t) * b + t * t * (b + v * cut))
    return np.concatenate(out + [P[-1:]])


def control_points(L: Line, width: float, tol: float = 0.4) -> tuple[tuple[float, float], ...]:
    """Możliwie mało punktów kontrolnych, których krzywa trzyma się drogi z OSM."""
    P = _simplify(L.pts, 0.4)
    if L.closed and len(P) > 3:                         # szew zamkniętej pętli też jest zakrętem
        P = np.concatenate([[(P[0] + P[1]) / 2], P[1:], [(P[0] + P[1]) / 2]])
    P = _round(P, max(width * 0.9, 5.0))
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
    keep = np.r_[True, np.diff(s) > 1e-6]
    P, s = P[keep], s[keep]
    at = lambda v: np.column_stack([np.interp(v, s, P[:, 0]), np.interp(v, s, P[:, 1])])
    k = np.linspace(0, s[-1], max(int(np.ceil(s[-1] / 60)), 3 if L.closed else 1) + 1)

    def full(k):
        Q = at(k)
        if L.closed:
            return np.concatenate([Q[-2:-1], Q, Q[1:2]])
        e = min(2.0, s[-1] / 4)
        return np.concatenate([2 * Q[:1] - at([e]), Q, 2 * Q[-1:] - at([s[-1] - e])])

    for _ in range(12):
        C = full(k)
        t = np.linspace(0, 1, 9)[1:-1, None]
        a, b, c, d = (C[i:len(C) - 3 + i, None] for i in range(4))
        S = 0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3)
        bad = []
        for i in range(len(k) - 1):                     # odległość krzywej od właściwego kawałka drogi
            T = at(np.linspace(k[i], k[i + 1], 33))
            A, D = T[:-1], np.diff(T, axis=0)
            q = S[i][:, None] - A[None]
            u = np.clip((q * D).sum(-1) / np.maximum((D * D).sum(-1), 1e-12), 0, 1)
            e = np.hypot(*(q - u[..., None] * D).transpose(2, 0, 1)).min(1).max()
            bad.append(e > tol and k[i + 1] - k[i] > 3)
        if not any(bad):
            break
        k = np.sort(np.r_[k, [(k[i] + k[i + 1]) / 2 for i in np.flatnonzero(bad)]])
    return tuple((round(float(x), 3), round(float(z), 3)) for x, z in full(k))


# ---------------------------------------------------------------- drogi BF2
def to_roads(net: Network, choice: dict[str, str], templates: dict[str, roads.Template],
             taken: set[str] = frozenset()) -> list[roads.Road]:
    """choice: rodzaj OSM -> nazwa szablonu. Zwraca drogi od najważniejszych."""
    out, i, used = [], 0, {n.lower() for n in taken}
    for L in sorted(net.lines, key=lambda l: (-BY_KEY[l.kind].prio, -l.length)):
        t = templates.get(choice.get(L.kind, "").lower())
        if t is None:
            continue
        i += 1
        while f"{PREFIX}{i}" in used:
            i += 1
        f = min(3.0, L.length / 3)
        fade = (f if L.open_start and not L.closed else 0.0, f if L.open_end and not L.closed else 0.0)
        out.append(roads.Road(f"{PREFIX}{i}", t.name, control_points(L, t.width), BY_KEY[L.kind].prio, fade))
    return out


def shape(st: edit.Stroke, new: list[roads.Road], templates: dict[str, roads.Template], terrain: bool = True,
          shoulder: float = 4.0, smooth: float = 12.0, layers: dict[str, int] | None = None, band: float = 0.7,
          progress: Progress = lambda s: None) -> None:
    """Dopasowuje teren i detal pod siecią dróg. Ważniejsza droga ustala poziom skrzyżowania."""
    lock = np.zeros_like(st.lv.height, bool) if terrain else None
    for i, r in enumerate(new):
        if i % 10 == 0:
            progress(_t("Układam drogi: {0}/{1}").format(i, len(new)))
        t = templates[r.template.lower()]
        if terrain:
            roads.conform(st, r, t, shoulder, smooth, lock)
        if layers and t.name.lower() in layers:
            roads.paint_under(st, r, t, layers[t.name.lower()], None, t.width / 2 * (band - 1))
