"""Water in the preview, as RaShaderWaterBase.fx draws it: 60% of the water colour and 40% of a reflection, and the deeper, the less
of the bottom is seen. In the game the depth comes from the lightmaps (red on the ground, bake.py writes it), here from the terrain,
so the picture shows how the water will look after baking. With baked light shown, water planes use their real lightmap."""
from __future__ import annotations

import re
import struct
from pathlib import Path

import moderngl
import numpy as np

from . import dds
from .envmaps import FACES, folder

CLEAR = 3.0                                             # metres of water after which the bottom is not seen, as in bake.Options
SEA = 0.4                                               # the sea covers the bottom at least so much, measured on a screenshot from the game
CUT = 4                                                 # kind of material: a surface of water
WAVES = "common/textures/watervolume.dds"

VS = """#version 330
uniform mat4 mvp; in vec3 pos; in vec2 uv3; in vec4 r0, r1, r2, spot; in float tint, sheet; out vec3 wp, lm; flat out float sel;
void main(){ vec4 p = vec4(pos, 1); wp = vec3(dot(r0, p), dot(r1, p), dot(r2, p)); sel = tint;
  lm = vec3(spot.xy + uv3 * spot.zw, uv3.x < -8.0 ? -9.0 : sheet); gl_Position = mvp * vec4(wp, 1); }"""
FS = """#version 330
uniform sampler2D hmap; uniform float half_size, clear; uniform vec2 origin; uniform int plain, above;
uniform sampler3D waves; uniform samplerCube env; uniform sampler2DArray sheets; uniform sampler2D bmap; uniform int sea; uniform vec4 water, shine; uniform vec4 flow; uniform float power;
uniform vec3 sun_dir, fog_col, fog, eye; in vec3 wp, lm; flat in float sel; out vec4 frag;
#define SEED gl_FragCoord.xy
""" + "%s" + """void main(){
  vec3 q = vec3(wp.xz / vec2(29.13, 31.81) + flow.xy * flow.z, 0.0); q.z = flow.z * 10.0 + dot(q.xy, vec2(0.7, 1.13));
  vec3 N = normalize(texture(waves, q).rgb * 2.0 - 1.0), V = above == 1 ? vec3(0, 1, 0) : normalize(eye - wp);
  if (plain == 1) { frag = vec4(vec3(0.24, 0.42, 0.52) + 1.6 * dot(N, vec3(0.7, 0, -0.7)), 1); return; }        // in the list of objects
  float n = float(textureSize(hmap, 0).x);
  float deep = (wp.y - texture(hmap, ((wp.xz - origin + half_size) / (2.0 * half_size) * (n - 1.0) + 0.5) / n).r) / clear;
  if (baked == 1 && lm.z > -0.5) deep = texture(sheets, lm).b;
  float s = sunlit(wp, vec3(0, 1, 0)); if (sea == 1 && baked == 1) { vec3 k = texture(bmap, (wp.xz + half_size) / (2.0 * half_size)).rgb; deep = k.b; s = k.r; }
  vec3 c = mix(water.rgb, texture(env, reflect(-V, N)).rgb, 0.4 - (1.0 - clamp(s + 0.75, 0.0, 1.0)));
  c += shine.rgb * shine.a * s * pow(clamp(dot(N, normalize(sun_dir + V)), 0.0, 1.0), power) * max(dot(N, sun_dir), 0.0);
  float a = clamp(clamp(deep, 0.0, 1.0) + water.a, 0.0, 1.0), d = length(wp - eye); if (above == 1 && deep > 0.0) a = max(a, 0.6);
  if (sel > 0.5) { c = mix(c, sel > 1.5 ? vec3(0.35, 0.8, 1.0) : vec3(1.0, 0.75, 0.2), 0.45); a = max(a, 0.45); }
  if (a < 0.004) discard;
  frag = vec4(mix(c, fog_col, fog.z > 0.5 ? smoothstep(fog.x, fog.y, d) : 0.0), a);
}"""
ONE = np.array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, -9], np.float32)      # an object at 0, 0, 0 without a lightmap


def is_water(maps) -> bool:
    """The game draws a material with this texture as water, whatever the rest of the mesh says."""
    return bool(maps) and "watertemp" in str(maps[0]).lower()


def faces(path: Path) -> list[np.ndarray]:
    """Six pictures of a DDS cube, None when it is not one."""
    b = Path(path).read_bytes()
    h, w = struct.unpack_from("<2I", b, 12)
    code, mips = b[84:88], max(struct.unpack_from("<I", b, 28)[0], 1)
    unit = {b"DXT1": 8, b"DXT3": 16, b"DXT5": 16}.get(code)
    if b[:4] != b"DDS " or not struct.unpack_from("<I", b, 112)[0] & 0x200:
        raise ValueError("This is not a cube")
    size = [max((w >> i) + 3, 4) // 4 * (max((h >> i) + 3, 4) // 4) * unit if unit else max(w >> i, 1) * max(h >> i, 1) * 4 for i in range(mips)]
    head = bytearray(b[:128])
    struct.pack_into("<I", head, 28, 1)
    struct.pack_into("<I", head, 112, 0)
    k = sum(size)
    if len(b) < 128 + 5 * k + size[0]:
        raise ValueError("The cube is cut short")
    return [dds.read(bytes(head) + b[128 + i * k:128 + i * k + size[0]])[..., :3] for i in range(6)]


def waves(path: Path) -> np.ndarray:
    """(8, 256, 256, 3) normals of the waves, a flat surface when the file is missing."""
    try:
        b = Path(path).read_bytes()
        h, w, _, d = struct.unpack_from("<4I", b, 12)
        v = np.frombuffer(b, "<u2", w * h * d, 128).reshape(d, h, w)
        return np.stack([(v >> 11) * 8.226, (v >> 5 & 63) * 4.0476, (v & 31) * 8.226], -1).round().astype(np.uint8)
    except (OSError, ValueError, struct.error):
        return np.full((1, 1, 1, 3), (128, 255, 128), np.uint8)


_PLANE = re.compile(r"water|fushewplane")


def unseen(level: Path, objs) -> list[tuple[int, bool]]:
    """Water planes that the game draws fully transparent, because the depth in their lightmap is 0: [(number of the object, True)].
    False: the plane has no lightmap where it stands now, only others have. Read from the files of the map."""
    d = Path(level) / "Lightmaps" / "Objects"
    O = [(i, o) for i, o in enumerate(objs) if _PLANE.search(o.name.lower())]
    if not O or not (d / "LightmapAtlas.tai").exists():
        return []
    has, sheet, out = {}, {}, []
    for m in re.finditer(r"(?m)^[^#\s]*?([^/\\\s]+)\.dds\s+\S+,\s*(\d+),\s*(\S+),\s*(\S+),\s*(\S+),\s*(\S+)\s*$", (d / "LightmapAtlas.tai").read_text("latin-1")):
        if _PLANE.search(m[1].lower()):
            has[m[1].lower()] = int(m[2]), *map(float, m.groups()[2:])
    for i, o in O:
        k = has.get(f"{o.name.lower()}=00=" + "=".join(str(int(v)) for v in o.pos))
        if k is None:
            out.append((i, False))
            continue
        if k[0] not in sheet:
            f = d / f"LightmapAtlas{k[0]}.dds"
            sheet[k[0]] = dds.read(f)[..., 0] if f.exists() else np.full((1, 1), 255, np.uint8)
        a = sheet[k[0]]
        r, c, h, w = (max(int(round(v * a.shape[0])), n) for v, n in zip((k[2], k[1], k[4], k[3]), (0, 0, 1, 1)))
        if a[r:r + h, c:c + w].max(initial=0) < 8:
            out.append((i, True))
    return out


class WaterView:
    """Part of view3d.View3D: the sea, water planes and what they reflect."""
    water_clear = CLEAR
    _wprog = _waves = None

    def _water_start(self, shade: str) -> None:
        c = self.ctx
        self._wprog = P = c.program(vertex_shader=VS, fragment_shader=FS % shade)
        P["near_raw"].value, P["near_map"].value, P["far_map"].value, P["sheets"].value, P["env"].value, P["waves"].value, P["hmap"].value, P["bmap"].value = 16, 10, 11, 13, 1, 2, 0, 12
        V = np.zeros((4, 14), np.float32)
        V[:, :3], V[:, 12:] = [(-1, 0, -1), (1, 0, -1), (-1, 0, 1), (1, 0, 1)], -9
        self._sea_ins = c.buffer(ONE.tobytes(), dynamic=True)
        self._sea = self._water_vao(c.buffer(V.tobytes()), self._sea_ins, c.buffer(np.array([0, 2, 1, 1, 2, 3], np.uint32).tobytes()))
        self._cubes, self._waves, self._mirrors = {}, None, None

    def _water_vao(self, vb, ins, ib):
        return self.ctx.vertex_array(self._wprog, [(vb, "3f 36x 2f", "pos", "uv3"), (ins, "4f 4f 4f 1f 4f 1f/i", "r0", "r1", "r2", "tint", "spot", "sheet")],
                                     index_buffer=ib, index_element_size=4)

    # ---- reflections
    def water_changed(self) -> None:
        """New reflections in the files of the map, or another map."""
        self._mirrors = None

    def _cube(self, six) -> moderngl.TextureCube:
        t = self.ctx.texture_cube(six[0].shape[1::-1], 3, b"".join(np.ascontiguousarray(f).tobytes() for f in six), alignment=1)
        t.build_mipmaps()
        t.filter = moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR
        return t

    def _mirror(self, p=None) -> moderngl.TextureCube:
        """What the water at p reflects, None: the sea. The game takes the nearest environment map, for the sea water/EnvMap.dds."""
        if self._mirrors is None:
            for t in self._cubes.values():
                t.release()
            self._cubes = {}
            root, at, files = self.lv.path, np.zeros((0, 3)), []
            if root.is_dir():
                f = folder(self.lv) / "EnvironmentMapInfo.emi"
                m = re.findall(r"(?m)^(EnvMap\d+)[ \t]+(-?\d+),(-?\d+),(-?\d+)", f.read_text("latin-1")) if f.exists() else []
                at, files = np.array([k[1:] for k in m], float).reshape(-1, 3), [folder(self.lv) / f"{k[0]}.dds" for k in m]
            sea = next((q for d in (root.iterdir() if root.is_dir() else ()) if d.is_dir() and d.name.lower() == "water"
                        for q in d.iterdir() if q.name.lower() == "envmap.dds"), None)
            self._mirrors = at, files, sea
        at, files, sea = self._mirrors
        f = sea if p is None else files[int(((at - p) ** 2).sum(1).argmin())] if files else None
        if f is not None and f not in self._cubes:
            try:
                self._cubes[f] = self._cube(faces(f))
            except (OSError, ValueError, struct.error):
                self._cubes[f] = None
        if f is not None and self._cubes[f] is not None:
            return self._cubes[f]
        d = self.env.get("dome")                          # no picture: only the sky
        k = "sky", str(d), tuple(self.env["fog_color"])
        if k not in self._cubes:
            for old in [q for q in self._cubes if isinstance(q, tuple)]:
                self._cubes.pop(old).release()
            self._cubes[k] = self._cube([self._sky_face(a) for a in FACES])
        return self._cubes[k]

    def _sky_face(self, axes, n: int = 64) -> np.ndarray:
        c, was = self.ctx, self.ctx.fbo
        fb = c.simple_framebuffer((n, n))
        fb.use()
        c.clear(*map(float, self.env["fog_color"]), 1.0, 1.0)
        self._draw_sky(tuple(np.array(v, float) for v in axes))
        out = np.frombuffer(fb.read(components=3, alignment=1), np.uint8).reshape(n, n, 3)[::-1]
        fb.release()
        was.use()
        return out

    # ---- drawing
    def _water_picture(self, M: np.ndarray, vao) -> None:
        """For the list of objects."""
        env = self.env
        self.env = {**env, "water": (0, 0, 0)}
        self._water_setup(M.T.astype("f4").tobytes())
        self.env = env
        self._wprog["plain"].value = 1
        vao.render(moderngl.TRIANGLES, instances=1)

    def _water_setup(self, mvp: bytes) -> None:
        P, e = self._wprog, self.env
        if self._waves is None or self._waves[0] is not self._models:
            if self._waves:
                self._waves[1].release()
            f = self._models.file(WAVES) if self._models else None
            v = waves(f) if f else waves(Path("-"))
            t = self.ctx.texture3d(v.shape[2::-1], 3, v.tobytes(), alignment=1)
            t.build_mipmaps()
            t.filter = moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR
            self._waves = self._models, t
        P["mvp"].write(mvp)
        self._light(P)
        x, y, speed = e.get("wave", (0.0, 0.0, 100.0))
        P["flow"].value = x, y, self._moment() * 1000.0 / max(speed, 1.0) / 80.0, 0.0      # how fast the engine turns the 8 pictures is a guess
        P["water"].value = *map(float, e["water"]), 0.0
        P["shine"].value, P["power"].value = tuple(map(float, e.get("shine", (0, 0, 0, 0)))), float(e.get("shine_power", 2.0))
        P["clear"].value, P["above"].value, P["plain"].value, P["origin"].value = float(self.water_clear), int(self._all_near), 0, (0.0, 0.0)
        P["half_size"].value = self.lv.half
        self._waves[1].use(2)

    def _draw_water(self, mvp: bytes) -> None:
        c, lv = self.ctx, self.lv
        planes = [b for b in self._batches if any(k == CUT for _, _, k in b[0])] if self.objects_on else []
        sea = lv.sea_level > min(self._range[0], self._far_low)
        if not planes and not sea:
            return
        if sea:
            mirror = self._mirror()                       # may draw the sky, so before the rest is set
        near = [(b, self._mirror(np.frombuffer(b[2], np.float32).reshape(-1, 18)[:, [3, 7, 11]].mean(0))) for b in planes]
        c.enable(moderngl.DEPTH_TEST | moderngl.BLEND)
        c.disable(moderngl.CULL_FACE)
        c.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        self._water_setup(mvp)
        P = self._wprog
        if sea:
            lit = self._lights is not None and self._lights.ground is not None
            mirror.use(1)
            P["water"].value = *map(float, self.env["water"]), SEA
            for h, (x, z) in ((self.tex["height"], (0, 0)), *((s[0], s[3]) for s in self.sec if self.around_on)):
                at = ONE.copy()
                at[[0, 10]], at[[3, 7, 11]] = lv.half, (x * lv.world, lv.sea_level, z * lv.world)
                self._sea_ins.write(at.tobytes())
                h.use(0)
                P["origin"].value, P["sea"].value = (x * lv.world, z * lv.world), int(x == z == 0 and lit)
                self._sea.render(moderngl.TRIANGLES, instances=1)
            P["origin"].value, P["sea"].value, P["water"].value = (0.0, 0.0), 0, (*map(float, self.env["water"]), 0.0)
        self.tex["height"].use(0)
        for (parts, ins, data, n, *_), t in near:
            t.use(1)
            ins.orphan(len(data))
            ins.write(data)
            for vao, _, k in parts:
                if k == CUT:
                    vao.render(moderngl.TRIANGLES, instances=n)
