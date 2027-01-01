"""Bakes the shadows of a map into the files the game reads: Lightmaps/tx##x##.dds and Lightmaps/Objects/LightmapAtlas*.

What the channels mean was read from the game's shaders and measured on maps baked by BF2Editor:
  green  the sun. Terrain: the cosine of the angle to the sun, 0 in the shadow. Objects: 0-1 how much of the sun is seen
  blue   the light of the sky: how much of it is seen from there, never darker than the ambient light
  red    terrain and objects of water: depth of the water, full at 3 m by default. Other objects: lamps (lamps.py)

The way: from many directions the graphics card draws pictures of depth of a piece of the map, and every point of every lightmap asks each of
them if anything stands in the way. The sun is a few directions close together, the sky about a hundred spread over the hemisphere.
The guide by Rhino from the PR forum (Advanced 3DsMax Lightmapping) says the same about the channels; two pixels of terrain a metre, full padding and
small files for tiles of plain water come from there. Names and lists of the atlases follow the BF2 tools for Blender by Marek Zajac (MIT, github.com/marekzajac97/bf2-blender)."""
from __future__ import annotations

import copy
import math
import pickle
import queue
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import dds, objects as ob, staticmesh as sm
from .level import SEC_COLOR_ORDER

ATLAS, REGION, CELL, PAGE = 2048, 256.0, 128.0, 2048
AROUND = 512                                            # pixels of one tile of the surroundings
AREAS = ((2056, 1024), (1024, 512), (256, 256), (32, 128), (16, 64), (8, 32), (4, 16), (0, 8))        # m² of the surface -> size without .samples


@dataclass
class Options:
    terrain: bool = True
    objects: bool = True
    size: int = 0                                       # pixels of one terrain tile, 0: two for every metre
    shrink: int = 1                                     # objects: 1 as in their files, 2 half, 4 a quarter, 0 by the size of a pixel:
    fine: float = 0.1                                   # metres
    ambient: float = 0.4                                # blue where no sky is seen
    softness: float = 2.0                               # width of the sun in degrees
    strength: float = 1.0                               # of the sun: 1 as BF2Editor, up to 2 for a glaring day
    clear: float = 3.0                                  # metres of water after which the bottom is not seen
    lamps: bool = True
    lamp_power: float = 1.0
    lamp_ground: bool = False                           # lamps light the ground too, in the channel of the sky
    around: bool = True                                 # the surroundings of the map
    trees: bool = True                                  # overgrowth throws shadows
    sun_rays: int = 16
    sky_rays: int = 96


# ---------------------------------------------------------------- models
@dataclass
class Lod:
    solid: tuple | None                                 # (positions (n, 3), indices)
    cut: list                                           # [(positions, uv, indices, texture, limit of alpha)]
    face: tuple | None = None                           # (positions, normals, lightmap uv, indices)
    size: tuple[int, int] = (0, 0)
    area: float = 0.0                                   # m² of the surface
    water: tuple = ()                                   # [(first, end)] of the indices that are a water surface

    def small(self, o: "Options", k: int) -> tuple[int, int]:
        """The size after the savings the options ask for; k: which version for further away."""
        (w, h), n = self.size, max(o.shrink, 1)
        if not o.shrink:                                # by the surface: what has pixels to spare gives them away, large and detailed things keep them
            while min(w, h) // n > 8 and self.area * (2 * n) ** 2 <= w * h * (o.fine * 2 ** k) ** 2:
                n *= 2
        return max(w // n, min(w, 8)), max(h // n, min(h, 8))


def samples(f: Path, lod: int) -> tuple[int, int] | None:
    """Size of the lightmap in the file BF2Editor keeps next to a model."""
    try:
        with open(f.with_suffix(f".samp_{lod:02d}" if lod else ".samples"), "rb") as h:
            b = h.read(12)
        return struct.unpack_from("<II", b, 4) if b[:4] == b"SMP2" and all(0 < v <= ATLAS and v & (v - 1) == 0 for v in struct.unpack_from("<II", b, 4)) else None
    except (OSError, struct.error):
        return None


def wants_light(f: Path) -> bool:
    for e in (".tweak", ".con"):
        try:
            m = re.search(rb"(?i)GeometryTemplate\.doNotGenerateLightmaps\s+(\d)", (f.parent.parent / (f.stem + e)).read_bytes())
        except OSError:
            continue
        if m:
            return m[1] == b"0"
    return True


def _area(p: np.ndarray, i: np.ndarray) -> float:
    t = p[i.reshape(-1, 3)]
    return float(np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum() / 2)


def light_uv(m: sm.StaticMesh) -> int | None:
    """Offset of the coordinates of the lightmap: the last set, when there are more of them than the materials use."""
    sets = [a.offset // 4 for a in m.attribs if a.flag != sm.FLAG_UNUSED and a.usage % 256 == 5]
    used = 1
    for t in (t for g in m.geoms for l in g for t in l.materials):
        q = t.technique.decode("latin-1").lower().replace("ndetail", "").replace("ncrack", "")
        used = max(used, 1 + sum(k in q for k in ("detail", "dirt", "crack")))
    return sets[-1] if len(sets) > used else None


class Model:
    """A mesh file. lods[geom][lod]; only those with lightmap coordinates have a face."""

    def __init__(self, f: Path, models: ob.Models):
        m = sm.load(f)
        self.name = f.stem.lower()
        self.uv = light_uv(m) if m.writable and "/vegitation/" not in f.as_posix().lower() else None      # the shaders of plants take no lightmap
        lit = self.uv is not None and wants_light(f)
        self.geoms = [[self._lod(m, l, f, models, lit, self.uv) for l in g] for g in (m.geoms if m.writable else [ob.outside(m)])]
        self.lit = lit and any(l.face for g in self.geoms for l in g)
        for g, G in enumerate(self.geoms):
            for k, l in enumerate(G):
                if l.face:
                    a = l.area = _area(l.face[0], l.face[3])
                    first = G[0].size if k and G[0].size[0] else None
                    l.size = (not g and samples(f, k)) or (tuple(max(v >> k, 8) for v in first) if first else (next(s for q, s in AREAS if a >= q),) * 2)
        P = [q for l in self.geoms[0][:1] for q in ([l.solid[0]] if l.solid else []) + [c[0] for c in l.cut]]
        P = np.concatenate(P) if P else np.zeros((1, 3))
        self.mid = (P.min(0) + P.max(0)) / 2
        self.radius = float(np.linalg.norm(P - self.mid, axis=1).max())

    @staticmethod
    def _lod(m, lod, f, models, lit, q) -> Lod:
        p, n, u = m.offset(0), m.offset(3), [m.offset(5 + 256 * k) for k in range(2)]
        solid, cut, face, water, at, af, ai = [], [], [], [], 0, 0, 0
        for t in lod.materials:
            idx = m.indices[t.istart:t.istart + t.inum].astype(np.uint32)
            v = np.nan_to_num(m.vertices[t.vstart:t.vstart + t.vnum], posinf=0.0, neginf=0.0)
            if not len(idx) or idx.max() >= len(v):
                continue
            tech, maps = t.technique.decode("latin-1").lower(), [x.decode("latin-1") for x in t.maps]
            leaf = tech == "base" and "/vegitation/" in f.as_posix().lower()
            detail = "detail" in tech.replace("ndetail", "") and len(maps) > 1
            P = v[:, p:p + 3]
            wet = bool(maps) and "watertemp" in maps[0].lower()          # the game draws it with the shader of water
            if wet:
                water.append((ai, ai + len(idx)))
            elif (leaf or t.alphamode) and maps:
                k = 1 if detail and not leaf and u[1] is not None else 0
                img = models.image(maps[k])
                if img is not None and img.shape[2] == 4 and img[..., 3].min() < 200:
                    cut.append((P, v[:, u[k]:u[k] + 2], idx, maps[k].lower(), .25 if leaf else .5))
                    if not lit:
                        continue
                else:
                    solid.append((P, idx + at))
                    at += len(P)
            else:
                solid.append((P, idx + at))
                at += len(P)
            if lit and n is not None:
                face.append((P, v[:, n:n + 3], v[:, q:q + 2], idx + af))
                af, ai = af + len(P), ai + len(idx)
        J = lambda L, k: np.concatenate([q[k] for q in L])
        return Lod((J(solid, 0), J(solid, 1)) if solid else None, cut, tuple(J(face, k) for k in range(4)) if face else None, water=tuple(water) if face else ())


@dataclass
class Thing:
    """One mesh standing on the map."""
    model: Model
    M: np.ndarray                                       # (3, 4)
    only: str = ""                                      # stands only in this mode, "" in all

    def key(self, geom: int, lod: int) -> str:
        return "=".join([self.model.name, f"{geom}{lod}", *(str(int(v)) for v in self.M[:, 3])])


def things(objs, lib: ob.Library, models: ob.Models, say=lambda s: None, stop=lambda: False) -> list[Thing]:
    out, known = [], {}
    for i, o in enumerate(objs):
        if i % 500 == 0:
            say(f"Reading models ({i} of {len(objs)} objects)")
            if stop():
                raise InterruptedError
        W = ob.matrix(*o.pos, o.yaw, o.pitch, o.roll)
        for f, M in lib.parts(o.name.lower()):
            if f not in known:
                try:
                    known[f] = Model(Path(f), models)
                except (OSError, ValueError, IndexError):
                    known[f] = None
            if known[f]:
                out.append(Thing(known[f], (W @ M)[:3].astype(np.float32), getattr(o, "where", None) or ""))
    return out


# ---------------------------------------------------------------- atlases
def pack(sizes: list[tuple[int, int]]) -> tuple[list[tuple[int, int, int]], int]:
    """Where each picture lies: (atlas, x, y), and the number of atlases. Sizes are powers of two, so rows of equal height leave no holes."""
    out, n, row, x, y, sheet = [(0, 0, 0)] * len(sizes), 0, 0, 0, 0, 0
    for i in sorted(range(len(sizes)), key=lambda i: (-sizes[i][1], -sizes[i][0])):
        w, h = sizes[i]
        if h != row or x + w > ATLAS:
            y, x, row = y + row, 0, h
            if y + h > ATLAS:
                sheet, y = sheet + 1, 0
        out[i] = sheet, x, y
        x, n = x + w, sheet + 1
    return out, n


def listing(name: str, keys, at, sizes) -> str:
    """LightmapAtlas.tai in the words of BF2Editor."""
    d = f"levels/{name.lower()}/lightmaps/objects/"
    t = [f"# {d}LightmapAtlas.tai", "# ", "# ", "# <filename>\t\t<atlas filename>, <atlas idx>, <woffset>, <hoffset>, <width>, <height>", "# ",
         "# Texture <filename> can be found in texture atlas <atlas filename>, i.e.,", "# <group><idx>.dds with texture coordinates boundary given by:",
         "#   A = ( <woffset>, <hoffset> )", "#   B = ( <woffset> + <width>, <hoffset> + <height> )", "# ",
         "# where coordinates (0,0) and (1,1) of the original texture map correspond", "# to coordinates A and B, respectively, in the texture atlas.", "", ""]
    for i in sorted(range(len(keys)), key=lambda i: at[i]):
        (s, x, y), (w, h) = at[i], sizes[i]
        t.append(f"{d}{keys[i]}.dds\t\t{d}LightmapAtlas{s}.dds, {s}, " + ", ".join(f"{v / ATLAS:g}" for v in (x, y, w, h)))
    return "\r\n".join(t) + "\r\n"


# ---------------------------------------------------------------- light
_VS = """#version 330
uniform mat4 m; in vec3 pos; void main(){ gl_Position = m * vec4(pos, 1); }"""
_CVS = """#version 330
uniform mat4 m; in vec3 pos; in vec4 uv; out vec4 t; void main(){ t = uv; gl_Position = m * vec4(pos, 1); }"""
_CFS = """#version 330
uniform sampler2DArray tex; in vec4 t; void main(){ if (texture(tex, t.xyz).r < t.w) discard; }"""
_IVS = """#version 330
uniform mat4 m; in vec3 pos; in vec4 uv; in vec4 r0, r1, r2; out vec4 t;
void main(){ vec4 p = vec4(pos, 1); t = uv; gl_Position = m * vec4(dot(r0, p), dot(r1, p), dot(r2, p), 1); }"""
_NOFS = "#version 330\nvoid main(){}"
_GVS = """#version 330
uniform vec2 shift; in vec3 pos, nrm; in vec2 at; out vec3 p, n; void main(){ p = pos; n = nrm; gl_Position = vec4(at * 2.0 - 1.0 + shift, 0, 1); }"""
_GFS = """#version 330
in vec3 p, n; layout(location = 0) out vec4 P; layout(location = 1) out vec4 N; void main(){ P = vec4(p, 1); N = vec4(normalize(n + vec3(0, 1e-6, 0)), 1); }"""
_TFS = """#version 330
uniform sampler2D hmap; uniform vec2 corner; uniform float pixel, half_size, scale, sea, clear;
layout(location = 0) out vec4 P; layout(location = 1) out vec4 N;
float H(vec2 w){
  int n = textureSize(hmap, 0).x; vec2 g = clamp((w + half_size) / scale, 0.0, float(n - 1)); ivec2 i = min(ivec2(g), ivec2(n - 2)); vec2 f = g - vec2(i);
  return mix(mix(texelFetch(hmap, i, 0).r, texelFetch(hmap, i + ivec2(1, 0), 0).r, f.x), mix(texelFetch(hmap, i + ivec2(0, 1), 0).r, texelFetch(hmap, i + ivec2(1, 1), 0).r, f.x), f.y);
}
float T(vec2 w){                                        // on the two triangles of a cell, which throw the shadows. H lies under them in twisted cells
  int n = textureSize(hmap, 0).x; vec2 g = clamp((w + half_size) / scale, 0.0, float(n - 1)); ivec2 i = min(ivec2(g), ivec2(n - 2)); vec2 f = g - vec2(i);
  float b = texelFetch(hmap, i + ivec2(1, 0), 0).r, c = texelFetch(hmap, i + ivec2(0, 1), 0).r;
  if (f.x + f.y < 1.0){ float a = texelFetch(hmap, i, 0).r; return a + f.x * (b - a) + f.y * (c - a); }
  float d = texelFetch(hmap, i + ivec2(1, 1), 0).r; return d + (1.0 - f.x) * (c - d) + (1.0 - f.y) * (b - d);
}
void main(){
  vec2 w = corner + gl_FragCoord.xy * pixel; float h = T(w), s = scale * 0.5; bool wet = h < sea;
  N = vec4(wet ? vec3(0, 1, 0) : normalize(vec3(H(w - vec2(s, 0)) - H(w + vec2(s, 0)), 2.0 * s, H(w - vec2(0, s)) - H(w + vec2(0, s)))), wet ? min((sea - h) / clear, 1.0) : 0.0);
  P = vec4(w.x, max(h, sea) + 0.03, w.y, 1);
}"""
_WFS = """#version 330
uniform sampler2D hmap; uniform float half_size, scale, clear; in vec3 p; out vec4 f;
void main(){
  int n = textureSize(hmap, 0).x; vec2 g = clamp((p.xz + half_size) / scale, 0.0, float(n - 1)); ivec2 i = min(ivec2(g), ivec2(n - 2)); vec2 k = g - vec2(i);
  float h = mix(mix(texelFetch(hmap, i, 0).r, texelFetch(hmap, i + ivec2(1, 0), 0).r, k.x), mix(texelFetch(hmap, i + ivec2(0, 1), 0).r, texelFetch(hmap, i + ivec2(1, 1), 0).r, k.x), k.y);
  f = vec4(clamp((p.y - h) / clear, 0.0, 1.0), 1, 0, 1);
}"""
_KFS = """#version 330
uniform sampler2D P, N; uniform sampler2DShadow D; uniform mat4 m; uniform vec3 at, way; uniform vec2 reach; uniform vec3 cone; uniform float px, power, part; out vec4 f;
void main(){
  ivec2 i = ivec2(gl_FragCoord.xy); vec4 p = texelFetch(P, i, 0); if (p.w == 0.0) discard;
  vec3 v = at - p.xyz; float d = length(v); if (d >= reach.y || d < 1e-3) discard; v /= d;
  vec3 n = texelFetch(N, i, 0).xyz; float k = dot(n, v); if (k <= 0.0) discard;
  vec4 c = m * p; if (c.w <= 0.0 || abs(c.x) > c.w || abs(c.y) > c.w) discard;
  float s = px * d, t = min(sqrt(1.0 - k * k) / max(k, 0.05), 4.0);
  vec4 q = m * vec4(p.xyz + n * (0.02 + s) + v * (0.02 + s * t), 1);
  float w = d / reach.y, a = min(reach.x * reach.x * power / (d * d), 1.0) * (1.0 - w * w * w * w) * (1.0 - w * w * w * w);
  if (cone.z > 0.5) a *= smoothstep(cone.y, cone.x, dot(-v, way));
  f = vec4(texture(D, vec3((q.xy / q.w * 0.5 + 0.5) * part, q.z / q.w * 0.5 + 0.5)) * k * a, 0, 0, 0);
}"""
_FVS = "#version 330\nvoid main(){ gl_Position = vec4(gl_VertexID == 1 ? 3 : -1, gl_VertexID == 2 ? 3 : -1, 0, 1); }"
_LFS = """#version 330
uniform sampler2D P, N; uniform sampler2DShadow D; uniform mat4 m; uniform vec3 dir; uniform vec4 own; uniform float px, power; uniform int sky, soft; out vec4 f;
void main(){
  ivec2 i = ivec2(gl_FragCoord.xy); vec4 p = texelFetch(P, i, 0); if (p.w == 0.0 || p.x < own.x || p.z < own.y || p.x >= own.z || p.z >= own.w) discard;
  vec3 n = texelFetch(N, i, 0).xyz; float k = dot(n, dir); if (k <= 0.0) discard;
  float tan_ = min(sqrt(1.0 - k * k) / max(k, 0.05), 4.0);
  vec4 q = m * vec4(p.xyz + n * (0.02 + px) + dir * (0.02 + px * tan_), 1);
  float v = texture(D, q.xyz * 0.5 + 0.5);
  f = sky == 1 ? vec4(0, v * k, 0, 0) : vec4(soft == 1 ? v * min(k * 2.0 * power, 1.0) : v, 0, 0, 0);     // walls almost along the light fade out, as BF2Editor does it
}"""


def pad(a: np.ndarray, on: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Fills empty pixels from full ones nearby, up to 8 away, or the smaller versions of the picture would mix in the emptiness."""
    A, W = [a * on[..., None]], [on.astype(np.float32)]
    for _ in range(3):
        q = [m.reshape(m.shape[0] // 2, 2, m.shape[1] // 2, 2, *m.shape[2:]).sum((1, 3)) for m in (A[-1], W[-1])]
        k = np.maximum(q[1], 1e-6)
        A.append(q[0] / k[..., None]), W.append(np.minimum(q[1], 1))
        A[-1] *= (W[-1] > 0)[..., None]
    for i in (2, 1, 0):
        up, w = A[i + 1].repeat(2, 0).repeat(2, 1), W[i + 1].repeat(2, 0).repeat(2, 1)
        k = (W[i] <= 0) & (w > 0)
        A[i][k], W[i][k] = up[k], 1
    return A[0], W[0] > 0


def unbury(a: np.ndarray, ambient: float) -> None:
    """Ground inside walls sees next to no sky. The game blends neighbouring pixels, so it would show as a dark line beside thin walls:
    such pixels take the light of the ones next to them, two deep. a: (height, width, 3). Ground at the foot of a wall sees about half of the sky."""
    dark, near = (255 * (ambient + q * (1 - ambient)) for q in (.3, .4))
    for _ in range(2):
        r, c = np.nonzero(a[..., 2] < dark)
        if not len(r) or len(r) == a.shape[0] * a.shape[1]:
            return
        total, count = np.zeros((len(r), 2), np.float32), np.zeros(len(r), np.float32)
        for y in (-1, 0, 1):
            for x in (-1, 0, 1):
                q = a[np.clip(r + y, 0, a.shape[0] - 1), np.clip(c + x, 0, a.shape[1] - 1), 1:]
                lit = q[:, 1] >= near
                total += q * lit[:, None]
                count += lit
        k = count > 0
        a[r[k], c[k], 1:] = np.rint(total[k] / count[k, None])


def cone(d: np.ndarray, degrees: float, n: int) -> np.ndarray:
    """Directions spread evenly over a disc around d."""
    r = np.cross([0, 1.0, 0], d) if abs(d[1]) < .999 else np.array([1.0, 0, 0])
    r /= np.linalg.norm(r)
    u, i = np.cross(d, r), np.arange(n) + .5
    a, k = i * 2.399963, np.tan(np.radians(degrees / 2)) * np.sqrt(i / n)
    v = d + (k * np.cos(a))[:, None] * r + (k * np.sin(a))[:, None] * u
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def dome(n: int) -> np.ndarray:
    """Directions spread evenly over the sky."""
    i = np.arange(n) + .5
    y, a = i / n, i * 2.399963
    s = np.sqrt(1 - y * y)
    return np.stack([s * np.cos(a), y, s * np.sin(a)], 1)


class Scene:
    """Everything that throws shadows, for one LOD: sorted by squares of the map, so that a picture of depth draws only what may matter."""

    def __init__(self, b: "Baker", lod: int, stuff: list[Thing], trees):
        self.b, c = b, b.ctx
        solid, cut, many, by = defaultdict(list), defaultdict(list), [], defaultdict(list)
        for t in stuff:
            by[id(t.model)].append(t)
        for T in by.values():
            m = T[0].model
            G = m.geoms[0]
            l = G[min(lod, len(G) - 1)] if m.lit else G[0]
            M = np.stack([t.M for t in T])
            tris = sum(len(q) for q in ([l.solid[1]] if l.solid else []) + [k[2] for k in l.cut]) // 3
            if tris * len(T) > 200_000 and len(T) > 20:
                V = [(l.solid[0], np.zeros((len(l.solid[0]), 4), np.float32), l.solid[1])] if l.solid else []
                V += [(p, self._uv(uv, tex, ref), i) for p, uv, i, tex, ref in l.cut]
                many.append((V, M, np.einsum("nij,j->ni", M[:, :, :3], m.mid) + M[:, :, 3], m.radius))
                continue
            for w in M:
                mid = w[:, :3] @ m.mid + w[:, 3]
                q = int(mid[0] // CELL), int(mid[2] // CELL)
                if l.solid:
                    solid[q].append((l.solid[0] @ w[:, :3].T + w[:, 3], l.solid[1], mid, m.radius))
                for p, uv, i, tex, ref in l.cut:
                    cut[q].append((p @ w[:, :3].T + w[:, 3], i, mid, m.radius, self._uv(uv, tex, ref)))
        for V, xyzr in trees:
            M = np.concatenate([ob.rotation(xyzr[:, 3], 0 * xyzr[:, 3], 0 * xyzr[:, 3]), xyzr[:, :3, None]], 2).astype(np.float32)
            P = np.concatenate([p for p, _, _ in V])
            mid = (P.min(0) + P.max(0)) / 2
            many.append((V, M, np.einsum("nij,j->ni", M[:, :, :3], mid) + M[:, :, 3], float(np.linalg.norm(P - mid, axis=1).max())))
        self.made = []
        self.solid, self.cut = self._cells(solid, b.flat, False), self._cells(cut, b.cutp, True)
        b.upload_textures()
        self.many = []
        for V, M, mid, r in many:
            at, I, P, U = 0, [], [], []
            for p, uv, i in V:
                P.append(p), U.append(uv), I.append(i + at)
                at += len(p)
            vb, ib, ins = c.buffer(np.column_stack([np.concatenate(P), np.concatenate(U)]).astype("f4").tobytes()), c.buffer(np.concatenate(I).astype("u4").tobytes()), c.buffer(reserve=48 * len(M), dynamic=True)
            vao = c.vertex_array(b.manyp, [(vb, "3f 4f", "pos", "uv"), (ins, "4f 4f 4f/i", "r0", "r1", "r2")], index_buffer=ib, index_element_size=4)
            self.made += [vb, ib, ins, vao]
            self.many.append((vao, ins, M.reshape(-1, 12).astype("f4"), mid, r))
        S = [s for s in (b.ground, self.solid, self.cut) if s]                      # everything in one list, so that it is sorted out in one go
        self.mid = np.concatenate([s[2] for s in S] + [m[3] for m in self.many])
        self.rad = np.concatenate([s[3] for s in S] + [np.full(len(m[3]), m[4]) for m in self.many])
        self.cells = [(s[0], *q) for s in S for q in s[1]]

    def _uv(self, uv, tex, ref) -> np.ndarray:
        return np.column_stack([uv, np.full(len(uv), self.b.layer(tex)), np.full(len(uv), ref)]).astype(np.float32)

    def _cells(self, D, prog, uv):
        """(vertex array, first index and count of each square, its middle, its radius)."""
        if not D:
            return None
        P, I, U, first, at, n = [], [], [], [], 0, 0
        mid, rad = [], []
        for q in sorted(D):
            s = n
            for x in D[q]:
                P.append(x[0]), I.append(x[1] + at)
                if uv:
                    U.append(x[4])
                at, n = at + len(x[0]), n + len(x[1])
            mids, r = np.array([x[2] for x in D[q]]), np.array([x[3] for x in D[q]])[:, None]
            lo, hi = (mids - r).min(0), (mids + r).max(0)
            first.append((s, n - s)), mid.append((lo + hi) / 2), rad.append(float(np.linalg.norm(hi - lo)) / 2)
        c, P = self.b.ctx, np.concatenate(P)
        vb = c.buffer((np.column_stack([P, np.concatenate(U)]) if uv else P).astype("f4").tobytes())
        ib = c.buffer(np.concatenate(I).astype("u4").tobytes())
        vao = c.vertex_array(prog, [(vb, "3f 4f", "pos", "uv") if uv else (vb, "3f", "pos")], index_buffer=ib, index_element_size=4)
        self.made += [vb, ib, vao]
        return vao, first, np.array(mid), np.array(rad)

    def draw(self, m: np.ndarray, r, u, c, wide: float, high: float) -> None:
        d = self.mid - c
        self.render(m, (np.abs(d @ r) < wide + self.rad) & (np.abs(d @ u) < high + self.rad))

    def render(self, m: np.ndarray, near: np.ndarray) -> None:
        import moderngl
        b, data = self.b, m.T.astype("f4").tobytes()
        for p in (b.flat, b.cutp, b.manyp):
            p["m"].write(data)
        at = len(self.cells)
        for i in np.nonzero(near[:at])[0]:
            vao, first, n = self.cells[i]
            vao.render(moderngl.TRIANGLES, vertices=n, first=first)
        for vao, ins, M, mid, _ in self.many:
            q = near[at:at + len(mid)]
            at += len(mid)
            n = int(q.sum())
            if n:
                ins.write(M[q].tobytes())
                vao.render(moderngl.TRIANGLES, instances=n)

    def release(self):
        for q in self.made:
            q.release()


class Baker:
    """ctx: a context of its own, so that baking may run in another thread than the window."""

    def __init__(self, lv, sun, models: ob.Models, opt: Options, say=lambda s: None, stop=lambda: False, depth: int = 4096):
        import moderngl
        if getattr(lv, "has_legacy", False):
            from .highres import coarse
            lv = coarse(lv)                             # shadows fall on the ground that the game draws
        self.lv, self.opt, self.models, self.say, self.stop = lv, opt, models, say, stop
        self.ctx = c = moderngl.create_context(standalone=True, require=330)
        self.gpu = c.info.get("GL_RENDERER", "")
        self.sun = np.array(sun, float) / np.linalg.norm(sun)
        self.flat, self.cutp, self.manyp = c.program(vertex_shader=_VS, fragment_shader=_NOFS), c.program(vertex_shader=_CVS, fragment_shader=_CFS), c.program(vertex_shader=_IVS, fragment_shader=_CFS)
        self.gprog, self.lprog = c.program(vertex_shader=_GVS, fragment_shader=_GFS), c.program(vertex_shader=_FVS, fragment_shader=_LFS)
        self.quad = c.vertex_array(self.lprog, [])
        self.tprog = c.program(vertex_shader=_FVS, fragment_shader=_TFS)
        self.tquad = c.vertex_array(self.tprog, [])
        self.hmap = c.texture((lv.height.shape[1], lv.height.shape[0]), 1, np.ascontiguousarray(lv.height, np.float32).tobytes(), dtype="f4")
        self.depth = c.depth_texture((depth, depth))
        self.depth.compare_func, self.depth.filter, self.depth.repeat_x, self.depth.repeat_y = "<=", (moderngl.LINEAR, moderngl.LINEAR), False, False
        self.dfb = c.framebuffer(depth_attachment=self.depth)
        self.P, self.N = c.texture((PAGE, PAGE), 4, dtype="f4"), c.texture((PAGE, PAGE), 4, dtype="f2")
        for t in (self.P, self.N):
            t.filter = moderngl.NEAREST, moderngl.NEAREST
        self.gfb = c.framebuffer([self.P, self.N])
        self.L = c.texture((PAGE, PAGE), 2, dtype="f4")
        self.lfb = c.framebuffer([self.L])
        self.R = c.texture((PAGE, PAGE), 1, dtype="f4")                                  # light of lamps
        self.rfb = c.framebuffer([self.R])
        self.kprog, self.wprog = c.program(vertex_shader=_FVS, fragment_shader=_KFS), c.program(vertex_shader=_GVS, fragment_shader=_WFS)
        self.kquad = c.vertex_array(self.kprog, [])
        self.wet = c.texture((PAGE, PAGE), 2, dtype="f1")
        self.wfb = c.framebuffer([self.wet])
        self.lamps, self.cubes = [], {}
        self.layers: dict[str, int] = {"": 0}
        self.tex, self.uploaded = None, 0
        self.images: dict[str, np.ndarray] = {}
        self.ground = self._ground()

    def close(self):
        self.ctx.release()

    # ---- textures with holes, all in one array
    def layer(self, tex: str) -> int:
        return self.layers.setdefault(tex, len(self.layers))

    def upload_textures(self):
        import moderngl
        if self.uploaded == len(self.layers):
            return
        a = np.full((len(self.layers), 256, 256), 255, np.uint8)
        for name, i in self.layers.items():
            img = self.images[name] if name in self.images else self.models.image(name) if name else None
            if img is not None:
                h, w = img.shape[:2]
                a[i] = img[np.arange(256) * h // 256][:, np.arange(256) * w // 256, 3]
        if self.tex:
            self.tex.release()
        self.tex = t = self.ctx.texture_array((256, 256, len(a)), 1, a.tobytes(), alignment=1)
        t.filter = moderngl.LINEAR, moderngl.LINEAR
        self.uploaded = len(self.layers)

    # ---- ground
    def _ground(self):
        lv, c = self.lv, self.ctx
        P, I, first, mid, rad, at, n = [], [], [], [], [], 0, 0

        def add(h, x0, z0, step, block):
            nonlocal at, n
            k = h.shape[0]
            X, Z = np.meshgrid(x0 + np.arange(k) * step, z0 + np.arange(k) * step)
            P.append(np.stack([X, h, Z], -1).reshape(-1, 3).astype(np.float32))
            for r in range(0, k - 1, block):
                for q in range(0, k - 1, block):
                    e, f = min(r + block, k - 1), min(q + block, k - 1)
                    g = (np.arange(r, e)[:, None] * k + np.arange(q, f)).ravel()
                    i = np.stack([g, g + k, g + 1, g + 1, g + k, g + k + 1], -1).ravel()
                    s = h[r:e + 1, q:f + 1]
                    lo, hi = np.array([X[0, q], s.min(), Z[r, 0]]), np.array([X[0, f], s.max(), Z[e, 0]])
                    I.append((i + at).astype(np.uint32)), first.append((n, len(i))), mid.append((lo + hi) / 2), rad.append(float(np.linalg.norm(hi - lo)) / 2)
                    n += len(i)
            at += k * k
        add(lv.height, -lv.half, -lv.half, lv.scale, max(int(round(CELL / lv.scale)), 16))
        from .view3d import SECONDARY
        for key, (x, z) in SECONDARY.items():
            a = lv.secondary.get(key)
            if a is not None:
                add(np.asarray(a) - .3, x * lv.world - lv.half, z * lv.world - lv.half, lv.world / (a.shape[0] - 1), 32)
        vb, ib = c.buffer(np.concatenate(P).tobytes()), c.buffer(np.concatenate(I).tobytes())
        return c.vertex_array(self.flat, [(vb, "3f", "pos")], index_buffer=ib, index_element_size=4), first, np.array(mid), np.array(rad)

    # ---- light on the page that lies in P and N
    def light(self, S: Scene, lo, hi, sun: np.ndarray, sky: np.ndarray, parts: int = 2, used=(PAGE, PAGE), soft: bool = True) -> np.ndarray:
        """(height, width, 2): how much of the sun and of the sky each point sees. lo, hi: the box of the points,
        used: the part of the page that has any, (width, height)."""
        import moderngl
        c, L = self.ctx, self.lprog
        self.lfb.use()
        self.lfb.clear()
        self.lfb.scissor = 0, 0, *used
        lo, hi = np.asarray(lo, float), np.asarray(hi, float)
        X, Z = (np.linspace(lo[i], hi[i] + 1e-3, parts + 1) for i in (0, 2))
        jobs = [(d, 0, (X[i], Z[j], X[i + 1], Z[j + 1])) for d in sun for i in range(parts) for j in range(parts)] + [(d, 1, (lo[0], lo[2], hi[0] + 1e-3, hi[2] + 1e-3)) for d in sky]
        L["P"].value, L["N"].value, L["D"].value, L["soft"].value = 0, 1, 2, int(soft)
        L["power"].value = self.opt.strength
        for d, is_sky, own in jobs:
            if self.stop():
                raise InterruptedError
            r = np.cross([0, 1.0, 0], d) if abs(d[1]) < .999 else np.array([1.0, 0, 0])
            r /= np.linalg.norm(r)
            u = np.cross(d, r)
            K = np.array([[x, y, z] for x in own[::2] for y in (lo[1], hi[1]) for z in own[1::2]])
            m = K.mean(0)
            wide, high = np.abs((K - m) @ r).max() + .5, np.abs((K - m) @ u).max() + .5
            back = float(np.abs((K - m) @ d).max()) + 5
            far = 2500.0
            M = np.eye(4)
            M[0, :3], M[1, :3], M[2, :3] = r / wide, u / high, -d * 2 / (far + back)
            M[:3, 3] = -M[:3, :3] @ m
            M[2, 3] += (far - back) / (far + back)
            self.dfb.use()
            self.dfb.clear(depth=1.0)
            c.enable(moderngl.DEPTH_TEST)
            c.disable(moderngl.CULL_FACE | moderngl.BLEND)
            if self.tex:
                self.tex.use(0)
            S.draw(M, r, u, m, wide, high)
            c.disable(moderngl.DEPTH_TEST)
            c.enable(moderngl.BLEND)
            c.blend_func = moderngl.ONE, moderngl.ONE
            self.lfb.use()
            self.P.use(0), self.N.use(1), self.depth.use(2)
            L["m"].write(M.T.astype("f4").tobytes())
            L["dir"].value, L["own"].value, L["px"].value, L["sky"].value = tuple(map(float, d)), tuple(map(float, own)), 2 * max(wide, high) / self.depth.width, is_sky
            self.quad.render(moderngl.TRIANGLES, vertices=3)
        c.disable(moderngl.BLEND)
        self.lfb.scissor = None
        a = np.frombuffer(self.lfb.read((0, 0, *used), components=2, dtype="f2"), np.float16).reshape(used[1], used[0], 2).astype(np.float32)
        a[..., 0] /= max(len(sun), 1)
        a[..., 1] /= max(float(sky[:, 1].sum()), 1e-6) if len(sky) else 1
        return np.clip(a, 0, 1)

    def glow(self, S: Scene, lo, hi, used=(PAGE, PAGE), only: str = "") -> np.ndarray | None:
        """(height, width): light of the lamps on the page that lies in P and N, or None when none reaches it."""
        import moderngl
        c, K, lo, hi = self.ctx, self.kprog, np.asarray(lo, float), np.asarray(hi, float)
        far = lambda q: q.source.glow(self.opt.lamp_power)
        L = [q for q in self.lamps if q.only in ("", only) and np.linalg.norm(np.clip(q.at, lo, hi) - q.at) < far(q)[1]]
        if not L:
            return None
        self.rfb.use()
        self.rfb.clear()
        K["P"].value, K["N"].value, K["D"].value, K["px"].value = 0, 1, 2, 2 / 1024
        for q in L:
            if self.stop():
                raise InterruptedError
            at, (r1, r2) = np.array(q.at), far(q)
            K["at"].value, K["reach"].value, K["power"].value, K["way"].value = q.at, (r1, r2), q.source.power, q.way
            K["cone"].value = (*(math.cos(math.radians(a)) for a in q.source.cone), 1.0) if q.source.cone else (0.0, 0.0, 0.0)
            near = np.linalg.norm(S.mid - at, axis=1) < r2 + S.rad
            n, f = .12, r2 + .5
            for axis in range(3):
                for sign in (1.0, -1.0):
                    d, u = np.zeros(3), np.zeros(3)
                    d[axis], u[(axis + 1) % 3] = sign, 1.0
                    r = np.cross(u, d)
                    M = np.zeros((4, 4))
                    M[0, :3], M[1, :3], M[2, :3], M[3, :3] = r, u, d * (f + n) / (f - n), d
                    M[:3, 3] = -M[:3, :3] @ at
                    M[2, 3] -= 2 * f * n / (f - n)
                    M[3, 3] = -float(d @ at)
                    self.dfb.use()
                    self.dfb.viewport = self.dfb.scissor = 0, 0, 1024, 1024
                    self.dfb.clear(depth=1.0)
                    c.enable(moderngl.DEPTH_TEST)
                    c.disable(moderngl.CULL_FACE | moderngl.BLEND)
                    if self.tex:
                        self.tex.use(0)
                    S.render(M, near)
                    self.dfb.scissor = None
                    self.dfb.viewport = 0, 0, *self.dfb.size
                    c.disable(moderngl.DEPTH_TEST)
                    c.enable(moderngl.BLEND)
                    c.blend_func = moderngl.ONE, moderngl.ONE
                    self.rfb.use()
                    self.rfb.scissor = 0, 0, *used
                    self.P.use(0), self.N.use(1), self.depth.use(2)
                    K["m"].write(M.T.astype("f4").tobytes())
                    K["part"].value = 1024 / self.depth.width
                    self.kquad.render(moderngl.TRIANGLES, vertices=3)
                    self.rfb.scissor = None
        c.disable(moderngl.BLEND)
        return np.clip(np.frombuffer(self.rfb.read((0, 0, *used), components=1, dtype="f2"), np.float16).reshape(used[1], used[0]).astype(np.float32), 0, 1)

    def forest(self, data: dict[str, np.ndarray], meshes) -> list:
        """Overgrowth for the scene. data: model -> rows of x, z, angle, as in the 3D view."""
        out = []
        for geo, d in data.items():
            V = []
            for i, (v, img) in enumerate(meshes.get(geo, True)):
                name = f"tree:{geo}:{i}"
                self.images[name] = img if img.shape[2] == 4 and img[..., 3].min() < 200 else None
                tex = name if self.images[name] is not None else ""
                V.append((v[:, :3], np.column_stack([v[:, 3:5], np.full(len(v), self.layer(tex)), np.full(len(v), .25)]).astype(np.float32), np.arange(len(v), dtype=np.uint32)))
            if V and len(d):
                y = self.lv.height_at(np.clip(d[:, 0], -self.lv.half, self.lv.half), np.clip(d[:, 1], -self.lv.half, self.lv.half))
                out.append((V, np.column_stack([d[:, 0], y, d[:, 1], d[:, 2]])))
        return out

    # ---- the whole work
    def run(self, stuff: list[Thing], trees=()) -> "Result":
        o, lv = self.opt, self.lv
        tiles = max(lv.color.shape[0] // 512, 1)
        if not o.size:
            o.size = int(np.clip(2 ** round(math.log2(2 * lv.world / tiles)), 256, 2048))
        res = Result(lv.name, tiles=tiles, size=o.size)
        n = max(int(round(lv.world / REGION)), 1)
        side = lv.world / n
        lods = [0]
        jobs = defaultdict(list)                        # lod -> [(thing, geom)]
        seen = set()
        if o.objects:
            for t in stuff:
                for g, G in enumerate(t.model.geoms if t.model.lit else []):
                    for k, l in enumerate(G):
                        if l.face and t.key(g, k) not in seen:          # two in the same metre share a name, and the game shows one picture on both
                            seen.add(t.key(g, k))
                            jobs[k].append((t, g))
            lods = sorted({0, *jobs})
        for k in lods:
            for t, g in jobs[k]:
                res.keys.append(t.key(g, k)), res.sizes.append(t.model.geoms[g][k].small(o, k))
        res.at, count = pack(res.sizes)
        res.atlases = [np.zeros((ATLAS, ATLAS, 3), np.uint8) for _ in range(count)]
        if o.terrain:
            res.ground = np.zeros((res.tiles * o.size, res.tiles * o.size, 3), np.uint8)
        no, whole = 0, dome(o.sky_rays)
        total = sum(1 + 2 * (k == 0) for k in lods) * n * n
        done = 0
        base = [t for t in stuff if not t.only]
        for k in lods:
            S = Scene(self, k, base, trees)
            sun = cone(self.sun, o.softness, max(o.sun_rays // (1 if k == 0 else 2), 1)) if self.sun[1] > .01 else np.zeros((0, 3))
            sky = whole if k == 0 else dome(max(o.sky_rays // 2, 8))
            G = defaultdict(list)
            for i, (t, g) in enumerate(jobs[k]):
                p = t.M[:, :3] @ t.model.mid + t.M[:, 3]
                q = (min(max(int((p[2] + lv.half) // side), 0), n - 1), min(max(int((p[0] + lv.half) // side), 0), n - 1))
                G["wrecks" if g else ("mode", t.only) if t.only else q if t.model.radius <= 30 else (q, no + i)].append((no + i, t, g))
            no += len(jobs[k])
            if k == 0 and o.around and o.terrain and len(lv.secondary) == 8:
                self._surroundings(S, res, sun, sky)
            for r in range(n):
                for c in range(n):
                    self.say(f"Baking: {100 * done // max(total, 1)} %" + ("" if k == 0 else f", versions for further away ({k} of {len(lods) - 1})"))
                    done += 3 if k == 0 else 1
                    if k == 0 and o.terrain:
                        self._ground_piece(S, res, r, c, n, side, sun, sky)
                    if (r, c) in G:
                        self._pieces(S, res, k, G.pop((r, c)), sun, sky)
                    for q in [q for q in G if q[0] == (r, c)]:                   # big ones one by one
                        self._pieces(S, res, k, G.pop(q), sun, sky)
            S.release()
            for key, L in G.items():
                if key == "wrecks":                     # lit without the whole buildings around them
                    gone = {id(t) for _, t, _ in L}
                    casters = [t for t in base if id(t) not in gone]
                else:                                   # what stands in one mode throws no shadow in the others
                    casters = [t for t in stuff if t.only in ("", key[1])]
                S = Scene(self, k, casters, trees)
                near = defaultdict(list)
                for q in L:
                    near[(q[0],) if key == "wrecks" or q[1].model.radius > 30 else (int(q[1].M[0, 3] // side), int(q[1].M[2, 3] // side))].append(q)
                for q in near.values():
                    self.say(f"Baking: {100 * done // max(total, 1)} %, " + ("wrecks" if key == "wrecks" else "objects of single modes"))
                    self._pieces(S, res, k, q, sun, sky, "" if key == "wrecks" else key[1])
                S.release()
        if res.ground is not None:
            unbury(res.ground, o.ambient)
        return res

    def _ground_piece(self, S, res, r, c, n, side, sun, sky):
        lv, o = self.lv, self.opt
        px = res.ground.shape[0]
        per = px // n
        for a in range(0, per, PAGE):
            for b in range(0, per, PAGE):
                k = min(per, PAGE)
                e = lv.world / px
                x, z = -lv.half + (c * per + b) * e, -lv.half + (r * per + a) * e
                res.ground[r * per + a:r * per + a + k, c * per + b:c * per + b + k] = self._lit_ground(S, self.hmap, lv.half, lv.scale, x, z, e, k, sun, sky, o.lamp_ground)

    def _lit_ground(self, S, hmap, half, scale, x, z, e, k, sun, sky, lamps=False, parts=2) -> np.ndarray:
        """A square of k x k pixels, e metres each, with its south-west corner at (x, z)."""
        import moderngl
        lv, o, T = self.lv, self.opt, self.tprog
        T["hmap"].value, T["corner"].value, T["pixel"].value, T["half_size"].value, T["scale"].value, T["sea"].value = 0, (x, z), e, half, scale, lv.sea_level
        T["clear"].value = max(o.clear, .1)
        hmap.use(0)
        self.gfb.use()
        self.gfb.clear()
        self.ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE | moderngl.BLEND)
        self.gfb.scissor = 0, 0, k, k
        self.tquad.render(moderngl.TRIANGLES, vertices=3)
        self.gfb.scissor = None
        y = np.frombuffer(self.gfb.read((0, 0, k, k), components=4, dtype="f4"), np.float32)[1::4]
        N = np.frombuffer(self.gfb.read((0, 0, k, k), components=4, attachment=1, dtype="f2"), np.float16).reshape(k, k, 4).astype(np.float32)
        lo, hi = (x, y.min(), z), (x + k * e, y.max() + .1, z + k * e)
        L = self.light(S, lo, hi, sun, sky, parts, used=(k, k), soft=False)
        if lamps and (g := self.glow(S, lo, hi, (k, k))) is not None:
            L[..., 1] = np.minimum(L[..., 1] + g, 1)
        return np.rint(np.stack([N[..., 3], L[..., 0] * np.clip(N[..., :3] @ self.sun.astype(np.float32) * o.strength, 0, 1), o.ambient + (1 - o.ambient) * L[..., 1]], -1) * 255)

    def _surroundings(self, S, res, sun, sky):
        from . import around
        import moderngl
        lv = self.lv
        h = np.ascontiguousarray(around.heights(lv), np.float32)
        hmap = self.ctx.texture((h.shape[1], h.shape[0]), 1, h.tobytes(), dtype="f4")
        hmap.filter = moderngl.NEAREST, moderngl.NEAREST
        res.around, k = np.zeros((3 * AROUND, 3 * AROUND, 3), np.uint8), AROUND
        for i, (x, z) in enumerate(SEC_COLOR_ORDER):
            self.say(f"Baking the surroundings: tile {i + 1} of 8")
            res.around[(z + 1) * k:(z + 2) * k, (x + 1) * k:(x + 2) * k] = self._lit_ground(
                S, hmap, 1.5 * lv.world, around.step(lv), x * lv.world - lv.half, z * lv.world - lv.half, lv.world / k, k, sun, sky, parts=4)
        hmap.release()

    def _pieces(self, S, res, lod, L, sun, sky, only=""):
        """Objects of one square, as many on a page as fit."""
        L = sorted(L, key=lambda q: (-res.sizes[q[0]][1], -res.sizes[q[0]][0]))
        at, pages = pack([res.sizes[i] for i, _, _ in L])
        for page in range(pages):
            V, I, W, n, m, lo, hi = [], [], [], 0, 0, np.full(3, 1e9), np.full(3, -1e9)
            here = [(q, at[j]) for j, q in enumerate(L) if at[j][0] == page]
            for (i, t, g), (_, x, y) in here:
                p, nr, uv, idx = t.model.geoms[g][lod].face
                w, h = res.sizes[i]
                p = p @ t.M[:, :3].T + t.M[:, 3]
                uv = uv - np.floor(uv.min(0)) if (uv.min() < -1e-3 or uv.max() > 1.001) else uv
                V.append(np.column_stack([p, nr @ t.M[:, :3].T, (uv * (w, h) + (x, y)) / PAGE])), I.append(idx + n)
                W += [(a + m, b + m) for a, b in t.model.geoms[g][lod].water]
                m += len(idx)
                n, lo, hi = n + len(p), np.minimum(lo, p.min(0)), np.maximum(hi, p.max(0))
            wet = self._surface(np.concatenate(V), np.concatenate(I), W)
            used = max(x + res.sizes[i][0] for (i, _, _), (_, x, _) in here), max(y + res.sizes[i][1] for (i, _, _), (_, _, y) in here)
            used = tuple(-(-u // 8) * 8 for u in used)
            a = self.light(S, lo, hi, sun, sky, 2 if float(np.ptp([lo[[0, 2]], hi[[0, 2]]], 0).max()) > 60 else 1, used)
            on = np.frombuffer(self.gfb.read((0, 0, *used), components=4, attachment=1, dtype="f1"), np.uint8).reshape(used[1], used[0], 4)[..., 3] > 0
            red = self.glow(S, lo, hi, used, only)
            red = np.zeros(a.shape[:2], np.float32) if red is None else red
            if wet:
                w = np.frombuffer(self.wfb.read((0, 0, *used), components=2, dtype="f1"), np.uint8).reshape(used[1], used[0], 2)
                red = np.where(w[..., 1] > 0, w[..., 0] / 255, red).astype(np.float32)      # on water: how deep it is
            a, on = pad(np.dstack([a, red]), on)
            for (i, _, _), (_, x, y) in here:
                w, h = res.sizes[i]
                b, f = a[y:y + h, x:x + w], on[y:y + h, x:x + w]
                b[~f] = b[f].mean(0) if f.any() else 1
                s, X, Y = res.at[i]
                res.atlases[s][Y:Y + h, X:X + w] = np.rint(np.stack([b[..., 2], b[..., 0], self.opt.ambient + (1 - self.opt.ambient) * b[..., 1]], -1) * 255)

    def _surface(self, V, I, water=()) -> bool:
        """Draws the surfaces spread out as in their lightmaps: position and normal of every pixel. First moved by a pixel in each direction,
        so that pixels cut by an edge also get a point of the surface."""
        import moderngl
        c = self.ctx
        vb, ib = c.buffer(V.astype("f4").tobytes()), c.buffer(I.astype("u4").tobytes())
        vao = c.vertex_array(self.gprog, [(vb, "3f 3f 2f", "pos", "nrm", "at")], index_buffer=ib, index_element_size=4)
        self.gfb.use()
        self.gfb.clear()
        c.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE | moderngl.BLEND)
        e = 2 / PAGE
        for x, y in ((-1, -1), (1, -1), (-1, 1), (1, 1), (0, -1), (0, 1), (-1, 0), (1, 0), (-.4, -.4), (.4, .4), (0, 0)):
            self.gprog["shift"].value = x * e, y * e
            vao.render(moderngl.TRIANGLES)
        if water:                                       # a second picture: depth of the ground under surfaces of water
            w, lv = self.wprog, self.lv
            self.wfb.use()
            self.wfb.clear()
            self.hmap.use(0)
            w["half_size"].value, w["scale"].value, w["clear"].value = lv.half, lv.scale, max(self.opt.clear, .1)
            wao = c.vertex_array(w, [(vb, "3f 12x 2f", "pos", "at")], index_buffer=ib, index_element_size=4)
            for x, y in ((-1, 0), (1, 0), (0, -1), (0, 1), (0, 0)):
                w["shift"].value = x * e, y * e
                for a, b in water:
                    wao.render(moderngl.TRIANGLES, vertices=b - a, first=a)
            wao.release()
        vao.release(), vb.release(), ib.release()
        return bool(water)


@dataclass
class Result:
    name: str
    tiles: int
    size: int
    ground: np.ndarray | None = None                    # the whole terrain, first row in the south
    around: np.ndarray | None = None                    # the map in the middle and the surroundings, left empty in the middle
    keys: list[str] = field(default_factory=list)
    sizes: list[tuple[int, int]] = field(default_factory=list)
    at: list[tuple[int, int, int]] = field(default_factory=list)
    atlases: list[np.ndarray] = field(default_factory=list)

    def files(self, say=lambda s: None) -> dict[str, bytes]:
        """Path inside the map -> contents."""
        jobs, s = [], self.size
        if self.ground is not None:
            for r in range(self.tiles):
                for c in range(self.tiles):
                    a = self.ground[r * s:r * s + s, c * s:c * s + s]
                    if np.ptp(a.reshape(-1, 3), axis=0).max() <= 2:                  # plain sea: a small picture does the same
                        a = np.full((8, 8, 3), np.rint(a.reshape(-1, 3).mean(0)), np.uint8)
                    jobs.append((f"Lightmaps/tx{c:02d}x{r:02d}.dds", a, int(math.log2(len(a))) + 1))
        jobs += [(f"Lightmaps/Objects/LightmapAtlas{i}.dds", a, 8) for i, a in enumerate(self.atlases)]
        say(f"Compressing {len(jobs)} textures")
        with ThreadPoolExecutor(4) as X:
            out = dict(zip((j[0] for j in jobs), X.map(lambda j: _dxt1(j[1], j[2]), jobs)))
        if self.around is not None:                     # a source, as BF2Editor keeps it: compiling paints it into the colours
            for i, (x, z) in enumerate(SEC_COLOR_ORDER):
                a = self.around[(z + 1) * AROUND:(z + 2) * AROUND, (x + 1) * AROUND:(x + 2) * AROUND]
                out[f"Editor/Lightmaps/tx_s{i}.dds"] = dds.bytes32(a, 255)
        if self.keys:
            out["Lightmaps/Objects/LightmapAtlas.tai"] = listing(self.name, self.keys, self.at, self.sizes).encode("latin-1")
        return out


def plan(stuff: list[Thing], o: Options) -> int:
    """How many atlases the lightmaps of these objects need."""
    seen, area = set(), 0
    for t in stuff:
        for g, G in enumerate(t.model.geoms if t.model.lit else []):
            for k, l in enumerate(G):
                if l.face and (q := t.key(g, k)) not in seen:
                    seen.add(q)
                    area += math.prod(l.small(o, k))
    return math.ceil(area / ATLAS ** 2)


def write(level: Path, bk, files: dict[str, bytes]) -> int:
    """Puts the files into the map. Old pictures of objects that the new list does not use go to the backups."""
    level = Path(level)
    new = {k.lower() for k in files}
    d = level / "Lightmaps" / "Objects"
    if any("/objects/" in k for k in new) and d.is_dir():
        for f in d.iterdir():
            n = f.name.lower()
            if f.is_file() and f"lightmaps/objects/{n}" not in new and (re.fullmatch(r"lightmapatlas\d+\.dds", n) or re.fullmatch(r".+=\d\d=-?\d+=-?\d+=-?\d+\.dds", n)):
                bk.keep(f)
                f.unlink()
    for k, b in files.items():
        f = bk.keep(level / k)
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_name(f.name + ".new")
        t.write_bytes(b)
        t.replace(f)
    return len(files)


# ---------------------------------------------------------------- a process of its own
MOST = 40                                               # atlases with the automatic size; most PR maps have fewer


def job(lv, sun, objs, lib, growth, mod: Path, opt: Options) -> dict:
    """All that baking needs, a copy: work on the map may go on meanwhile."""
    lv = copy.copy(lv)
    lv.color, lv.weights = np.zeros((lv.color.shape[0], 0), np.uint8), None         # only the size matters
    lv.sec_color = lv.sec_low = lv.sec_height = lv.low_texture = lv.low_recipe = lv.under = None
    return {"lv": lv, "sun": tuple(sun), "objs": objs, "lib": lib, "growth": growth, "mod": Path(mod), "opt": opt}


def work(j: dict, say=lambda s: None) -> Result:
    from .growth import Meshes
    from .lamps import Finder
    from .overgrowth_compile import Forest
    lv, o = j["lv"], copy.copy(j["opt"])
    models = ob.Models(j["lib"], j["mod"], lv.path)
    T = things(j["objs"], j["lib"], models, say)
    if o.objects and not o.shrink:
        for o.fine in (.01, .02, .03, .045, .065, .1, .15, .22, .33, .5, .75, 1.1):
            if plan(T, o) <= MOST:
                break
        print(f"one pixel on objects: {o.fine} m, atlases: {plan(T, o)}", flush=True)
    b = Baker(lv, j["sun"], models, o, say)
    trees = []
    if o.trees and j["growth"]:
        say("Placing trees")
        meshes = Meshes(j["mod"] / "objects")
        trees = b.forest(Forest().place(lv, j["growth"]["over"], meshes), meshes)
    if o.lamps:
        b.lamps = Finder(j["lib"]).lamps(j["objs"])
    return b.run(T, trees)


def start(j: dict, say=lambda s: None, stop=lambda: False) -> Result:
    """Bakes in another process: whatever happens to the graphics driver there, the editor and its 3D view stay alive."""
    for old in Path(tempfile.gettempdir()).glob("bf2pme_bake_*"):                     # left by an editor that did not close properly
        if time.time() - old.stat().st_mtime > 86400:
            shutil.rmtree(old, ignore_errors=True)
    d = Path(tempfile.mkdtemp(prefix="bf2pme_bake_"))
    p = None
    try:
        with open(d / "job", "wb") as f:
            pickle.dump(j, f, 5)
        p = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "bf2map.bake", str(d)], cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        lines, last = queue.Queue(), []
        threading.Thread(target=lambda: [lines.put(q) for q in p.stdout], daemon=True).start()
        while p.poll() is None or not lines.empty():
            if stop():
                raise InterruptedError
            try:
                q = lines.get(timeout=.1).rstrip()
            except queue.Empty:
                continue
            if q.startswith("> "):
                say(q[2:])
            elif q:
                last = [*last[-20:], q]
        if not (d / "result").exists():
            raise RuntimeError("Baking stopped before the end.\n" + "\n".join(last[-6:]))
        with open(d / "result", "rb") as f:
            return pickle.load(f)
    finally:
        if p and p.poll() is None:
            p.kill()
            p.wait()
        if p:
            p.stdin.close()
        for _ in range(20):                             # Windows lets go of the files a moment later
            shutil.rmtree(d, ignore_errors=True)
            if not d.exists():
                break
            time.sleep(.1)


def main(d: Path) -> None:
    import os
    with open(d / "job", "rb") as f:
        j = pickle.load(f)
    said = [0.0]

    def alone():                                        # the editor is gone when its end of the pipe closes
        sys.stdin.buffer.read()
        shutil.rmtree(d, ignore_errors=True)
        os._exit(1)
    threading.Thread(target=alone, daemon=True).start()

    def say(s):
        if time.monotonic() - said[0] > .1:
            said[0] = time.monotonic()
            print(">", s, flush=True)
    r = work(j, say)
    with open(d / "part", "wb") as f:
        pickle.dump(r, f, 5)
    (d / "part").replace(d / "result")
    sys.stdout.flush()
    os._exit(0)                                         # without waiting for the driver to tidy up


# ---------------------------------------------------------------- for the 3D view
@dataclass
class Lights:
    """Lightmaps ready to be shown: sun, sky and lamps (green, blue, red). where: (model, version for further away, x, y, z) -> atlas and its part."""
    ground: np.ndarray | None                           # (n, n, 3), the third one: depth of the water
    sheets: np.ndarray                                  # (atlases, s, s, 3)
    where: dict[tuple, tuple]
    around: np.ndarray | None = None                    # (n, n, 2) with the map in the middle


def _less(a: np.ndarray, most: int) -> np.ndarray:
    while a.shape[0] > most:
        a = ((a[::2, ::2].astype(np.uint16) + a[1::2, ::2] + a[::2, 1::2] + a[1::2, 1::2]) // 4).astype(np.uint8)
    return a


def _where(keys, at, sizes) -> dict:
    out = {}
    for k, (s, x, y), (w, h) in zip(keys, at, sizes):
        n, v, *p = k.rsplit("=", 4)
        if v[0] == "0" and len(p) == 3:
            out[(n, int(v[1:]), *map(int, p))] = (s, (x + .5) / ATLAS, (y + .5) / ATLAS, (w - 1) / ATLAS, (h - 1) / ATLAS)
    return out


def shown(r: Result) -> Lights:
    s = ATLAS if len(r.atlases) <= 16 else ATLAS // 2
    return Lights(None if r.ground is None else _less(r.ground[..., [1, 2, 0]], 4096),
                  np.stack([_less(a[..., [1, 2, 0]], s) for a in r.atlases]) if r.atlases else np.zeros((0, 1, 1, 3), np.uint8), _where(r.keys, r.at, r.sizes),
                  None if r.around is None else r.around[..., 1:].copy())


def read(level: Path) -> Lights | None:
    """The lightmaps now in the files of a map."""
    d = Path(level) / "Lightmaps"
    T = {}
    for f in d.glob("*.dds") if d.is_dir() else ():
        if m := re.fullmatch(r"(?i)tx(\d+)x(\d+)\.dds", f.name):
            T[int(m[2]), int(m[1])] = f
    ground = None
    n = max((max(k) for k in T), default=-1) + 1
    with ThreadPoolExecutor(4) as X:
        if T:
            s = min(4096 // n, 1024)                     # a tile of plain water may be tiny
            ground = np.full((n * s, n * s, 3), 255, np.uint8)
            for (r, c), a in zip(T, X.map(lambda f: _less(dds.read(f)[..., [1, 2, 0]], s), T.values())):
                k = s // a.shape[0]
                ground[r * s:r * s + s, c * s:c * s + s] = a.repeat(k, 0).repeat(k, 1) if k > 1 else a
        keys, at, sizes = [], [], []
        tai = d / "Objects" / "LightmapAtlas.tai"
        sheets = np.zeros((0, 1, 1, 3), np.uint8)
        if tai.exists():
            for m in re.finditer(r"(?m)^[^#\s]*?([^/\\\s]+)\.dds\s+\S+,\s*(\d+),\s*(\S+),\s*(\S+),\s*(\S+),\s*(\S+)\s*$", tai.read_text("latin-1")):
                x, y, w, h = (round(float(v) * ATLAS) for v in m.groups()[2:])
                keys.append(m[1].lower()), at.append((int(m[2]), x, y)), sizes.append((w, h))
            F = [d / "Objects" / f"LightmapAtlas{i}.dds" for i in range(max((a[0] for a in at), default=-1) + 1)]
            s = ATLAS if len(F) <= 16 else ATLAS // 2
            if F and all(f.exists() for f in F):
                A = list(X.map(lambda f: _less(dds.read(f)[..., [1, 2, 0]], s), F))
                if all(a.shape[:2] == (s, s) for a in A):
                    sheets = np.stack(A)
    far = None
    F = [Path(level) / "Editor" / "Lightmaps" / f"tx_s{i}.dds" for i in range(8)]
    if all(f.exists() for f in F):
        from .level import _resize
        far = np.full((3 * AROUND, 3 * AROUND, 2), 255, np.uint8)
        for f, (x, z) in zip(F, SEC_COLOR_ORDER):
            a = dds.read(f)[..., :3]
            a = a if a.shape[0] == AROUND else _resize(a, AROUND)
            far[(z + 1) * AROUND:(z + 2) * AROUND, (x + 1) * AROUND:(x + 2) * AROUND] = a[..., 1:]
    return Lights(ground, sheets, _where(keys, at, sizes) if len(sheets) else {}, far) if ground is not None or len(sheets) else None


def _dxt1(a: np.ndarray, mips: int) -> bytes:
    h, w = a.shape[:2]
    data = b"".join(dds._dxt1(dds._full(q)[i:i + 256]) for q in dds.halves(a)[:mips] for i in range(0, q.shape[0], 256))
    return dds.head(w, h, b"DXT1", mips, w * h // 2) + data



if __name__ == "__main__":
    from bf2map import bake                             # so that the classes in the files have the right names
    bake.main(Path(sys.argv[1]))
