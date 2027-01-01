"""Podgląd 3D terenu na OpenGL z kamerą, pędzlem i kępami pól."""
from __future__ import annotations

import ctypes
import math
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import moderngl
import numpy as np
from PIL import Image
from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPen, QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QWidget

from . import around, dds, effects, keys, objects as ob, walk, water
from .level import SEC_COLOR_ORDER, SECONDARY, Level


def _is_up(code: int) -> bool:
    """Whether the key with this code of Windows is not held down now."""
    return sys.platform == "win32" and not ctypes.windll.user32.GetAsyncKeyState(code) & 0x8000


FOV, WALK_FOV, FOV_RANGE = 60.0, 63.0, (30.0, 110.0)   # degrees from the bottom to the top of the view; a soldier's is worldFOV 1.1


def patches(n: int, low: int = 0, eye=None, far: int = 0) -> np.ndarray:
    """Patches of 128 x 128 quads that cover n x n cells: (first column, first row, step, 0, steps of the neighbours: west, east, south, north).
    With low, the side of the coarsest grid, those further from eye (in cells) take only every second or fourth vertex.
    With far, the biggest step there, also the eight tiles of the surroundings, as big as the map: three by three with the map in the middle."""
    m = n * (3 if far else 1) // 128
    S = np.ones((m, m), np.int32)
    if low or far:
        k = max(far, n // low if low else 1)
        S[:] = k
        while k > 1:                                    # big patches near the eye are divided into four
            z, x = (np.arange(0, m, k) * 128 for _ in range(2))
            size = 128 * k
            far = lambda a, e: np.maximum(np.maximum(a - e, e - a - size), 0)
            d = np.hypot(np.hypot(far(x, eye[0])[None], far(z, eye[2])[:, None]), max(eye[1], 0))
            near = d < size * .75
            if far and k > (n // low if low else 1):    # the map itself never gets coarser than without the surroundings
                near |= ((x >= n) & (x < 2 * n))[None] & ((z >= n) & (z < 2 * n))[:, None]
            on = np.kron(near, np.ones((k, k), bool)) & (S == k)
            k //= 2
            S[on] = k
    r, c = np.mgrid[0:m, 0:m]
    first = (r % S == 0) & (c % S == 0)
    r, c = r[first], c[first]
    s = S[r, c]
    P = np.pad(S, 1, constant_values=1)
    return np.stack([c * 128, r * 128, s, s * 0, P[r + 1, c], P[r + 1, c + s + 1], P[r, c + 1], P[r + s + 1, c + 1]], 1).astype("i4")


# of the detail layers in the preview: red, green, yellow, blue, purple, cyan, far apart so that they show through the ground
LAYER_COLORS = np.array([[225, 45, 40], [60, 190, 60], [245, 205, 40], [50, 110, 240], [205, 70, 215], [40, 210, 215]], np.float32)

# Light counted live instead of baked, in the same way as bake.py does it. The sun: two pictures of depth seen from it, a sharp one near the camera
# and a wide one, with an edge that is the softer the further away the thing that throws the shadow. The sky: small pictures of depth from
# RAYS directions, near and wide, and every point asks how much of the sky it sees. SEED: a different number for every pixel.
RAYS, CELL, AMBIENT = 16, 1024, 0.4                     # AMBIENT as in bake.Options: light where no sky is seen
SUN_WIDE = math.tan(math.radians(1.0))                  # half of bake.Options.softness
_SHADE = f"""
#define RAYS {RAYS}
#define AMBIENT {AMBIENT}
#define SUN_WIDE {SUN_WIDE:.6f}
""" + """
uniform sampler2DShadow near_map, far_map, sky_map; uniform sampler2D near_raw; uniform mat4 near_sun, far_sun; uniform vec2 shade_texel, sky_texel;
uniform int shadows, sky_rays; uniform vec3 shade_dir, sun_box; uniform mat4 sky_box[2 * RAYS]; uniform vec4 sky_ray[RAYS];
// the light of the game on terrain, roads and grass: 2 x sky x blue + 4 x sun x green of the lightmap (RaCommon.fxh). The colours reach the shaders
// at 0.4 of what the map says, which was found by comparing the ground, houses and trees with pictures taken in the game.
#define ON_GROUND(sun, open) (0.8 * sky_col * (open) + 1.6 * sun_col * (sun))
float soft(sampler2DShadow m, vec3 q){
  float s = 0.0, d = 1.0 / float(textureSize(m, 0).x);
  for (int i = -1; i < 2; i++) for (int j = -1; j < 2; j++) s += textureLod(m, vec3(q.xy + vec2(i, j) * d, q.z), 0.0);
  return s / 9.0;
}
vec2 disc(int i, int n, float turn){ float r = sqrt((float(i) + 0.5) / float(n)), a = float(i) * 2.399963 + turn; return r * vec2(cos(a), sin(a)); }
#ifndef QUICK
float grain(){ return 6.2832 * fract(52.9829189 * fract(dot(SEED, vec2(0.06711056, 0.00583715)))); }
float edge(vec3 q, float lean){                        // sun_box: width and depth of the picture in metres, how many samples
  float turn = grain(), near = 0.0, n = 0.0;
  int m = int(sun_box.z); for (int i = 0; i < m; i++) { float z = textureLod(near_raw, q.xy + disc(i, m, turn) * 1.6 / sun_box.x, 0.0).r; if (z < q.z - 0.1 / sun_box.y) { near += z; n += 1.0; } }
  if (n == 0.0) return textureLod(near_map, q, 0.0);
  float r = clamp((q.z - near / n) * sun_box.y * SUN_WIDE, 0.0, 1.6) + 0.12, s = 0.0; q.z -= r * lean / sun_box.y;
  for (int i = 0; i < m; i++) s += textureLod(near_map, vec3(q.xy + disc(i, m, turn) * r / sun_box.x, q.z), 0.0);
  return s / float(m);
}
#endif
float open_part(vec3 p, vec3 N, float k, int i, float px, out float rim){
  vec3 d = sky_ray[i & (RAYS - 1)].xyz; float t = min(sqrt(max(1.0 - k * k, 0.0)) / max(k, 0.05), 4.0);
  vec3 a = (sky_box[i] * vec4(p + N * (0.02 + px) + d * (0.02 + px * t), 1)).xyz; rim = max(abs(a.x), abs(a.y));
  float o = textureLod(sky_map, vec3((clamp(a.xy, -0.995, 0.995) * 0.5 + 0.5 + vec2(i & 7, i >> 3)) / vec2(8, 4), a.z * 0.5 + 0.5), 0.0);
  return rim > 0.995 ? 1.0 : o;
}
float open_sky(vec3 p, vec3 N){                        // the blue channel of a lightmap
  float v = 0.0;
  for (int i = 0; i < sky_rays; i++) {                 // a number the driver does not know: one by AMD made 16 copies of this and stopped working
    float k = max(dot(N, sky_ray[i].xyz), 0.0), rim, far;
    float o = open_part(p, N, k, i, sky_texel.x, rim), w = open_part(p, N, k, i + RAYS, sky_texel.y, far);
    v += k * mix(o, w, smoothstep(0.75, 0.97, rim));
  }
  return sky_rays > 0 ? AMBIENT + (1.0 - AMBIENT) * min(v * sky_ray[0].w, 1.0) : 1.0;
}
uniform int baked;                                     // lightmaps instead of light counted live
float sunlit(vec3 p, vec3 N){                          // 0 in the shadow, 1 in the sun
  if (shadows == 0) return 1.0;
  if (dot(N, shade_dir) < 0.0) N = -N;
  vec3 a = (near_sun * vec4(p + (N * 1.5 + shade_dir) * shade_texel.x + shade_dir * 0.04, 1)).xyz;
#ifdef QUICK
  if (max(abs(a.x), abs(a.y)) < 0.98) return soft(near_map, a * 0.5 + 0.5);
#else
  float c = dot(N, shade_dir);
  if (max(abs(a.x), abs(a.y)) < 0.98) return edge(a * 0.5 + 0.5, c > 0.0 ? min(sqrt(max(1.0 - c * c, 0.0)) / max(c, 0.05), 4.0) : 0.0);
#endif
  a = (far_sun * vec4(p + (N * 1.5 + shade_dir) * shade_texel.y, 1)).xyz; float e = max(abs(a.x), abs(a.y));
  return e < 1.0 ? mix(soft(far_map, a * 0.5 + 0.5), 1.0, smoothstep(0.85, 1.0, e)) : 1.0;
}
"""
@lru_cache(1)
def _dome() -> np.ndarray:
    """(RAYS, 4): directions spread evenly over the sky, as bake.dome, and one over the sum of their heights."""
    i = np.arange(RAYS) + .5
    y, a = i / RAYS, i * 2.399963
    s = np.sqrt(1 - y * y)
    return np.stack([s * np.cos(a), y, s * np.sin(a), np.full(RAYS, 1 / y.sum())], 1).astype(np.float32)


_VS = """#version 330
uniform mat4 mvp; uniform sampler2D hmap; uniform float half_size; uniform float step_m;
uniform vec2 origin; uniform float drop;
in ivec4 node, side;                                   // first vertex and step of a patch, steps of its neighbours: west, east, south, north
out vec3 wp;
float H(ivec2 g){ return texelFetch(hmap, g, 0).r; }
void main(){
  ivec2 v = ivec2(gl_VertexID % 129, gl_VertexID / 129), g = node.xy + v * node.z;
  int a = v.x == 0 ? side.x : v.x == 128 ? side.y : 1, b = v.y == 0 ? side.z : v.y == 128 ? side.w : 1;
  float h;                                             // on the edge of a coarser patch the vertices lie on its lines, so there are no cracks
  if (a > node.z) { int k = g.y / a * a; h = k == g.y ? H(g) : mix(H(ivec2(g.x, k)), H(ivec2(g.x, k + a)), float(g.y - k) / float(a)); }
  else if (b > node.z) { int k = g.x / b * b; h = k == g.x ? H(g) : mix(H(ivec2(k, g.y)), H(ivec2(k + b, g.y)), float(g.x - k) / float(b)); }
  else h = H(g);
  wp = vec3(origin.x + g.x * step_m - half_size, h - drop, origin.y + g.y * step_m - half_size);
  gl_Position = mvp * vec4(wp, 1);
}"""
_FS = """#version 330
in vec3 wp; out vec4 frag;
uniform sampler2D hmap, cmap, lmap; uniform float half_size, step_m; uniform vec2 origin; uniform int mode;
uniform sampler2D w1, w2; uniform sampler2DArray dmap; uniform int has_detail; uniform float patch_m;
uniform float tiling[6]; uniform vec3 side[6];
uniform sampler2D gmap; uniform int growth; uniform vec3 pal[16];
uniform vec3 sun_dir, sun_col, sky_col, fog_col, fog;
uniform sampler2D bmap, amap; uniform int around; uniform float overlay; uniform vec3 far_pal[3];            // where which detail lies
uniform sampler2D smap, ltex; uniform int low_on, far_brush; uniform vec3 far_tile; uniform float low_type[6];
#define SEED gl_FragCoord.xy
uniform vec3 brush; uniform float hard; uniform sampler2D bshape; uniform int shaped; uniform vec2 bturn; uniform int show_brush, grid, primary; uniform vec2 hrange; uniform vec3 eye;
""" + _SHADE + """vec3 detail(vec2 p, vec3 N){
  vec3 a = texture(w1, p).rgb, b = texture(w2, p).rgb; float w[6] = float[6](a.r, a.g, a.b, b.r, b.g, b.b);
  vec3 q = vec3(wp.x + half_size, wp.y, wp.z + half_size) / patch_m, sum = vec3(0), dx = dFdx(q), dy = dFdy(q);
  vec3 k = pow(abs(N), vec3(4)); k /= k.x + k.y + k.z;
  for (int i = 0; i < 6; i++) {
    if (w[i] < 0.004) continue;
    float t = tiling[i], f = float(i); vec3 c = textureGrad(dmap, vec3(q.xz * t, f), dx.xz * t, dy.xz * t).rgb;
    if (side[i].z > 0.5) { vec2 s = side[i].xy;      // skały: tekstura rzutowana też z boków
      c = c * k.y + textureGrad(dmap, vec3(q.zy * s, f), dx.zy * s, dy.zy * s).rgb * k.x
                  + textureGrad(dmap, vec3(q.xy * s, f), dx.xy * s, dy.xy * s).rgb * k.z; }
    sum += w[i] * c;
  }
  return sum * 2.0;                                  // jak w TerrainShader_Hi.fxh: kolor * detal * 2
}
// what is left of the detail from afar and all there is in the surroundings, as in TerrainShader_Shared.fxh.
// part: how much of type 1 (flat ground) and 2 (rock). The game multiplies in linear light, hence the power.
float low(vec2 part, vec3 N){
  vec3 q = vec3(wp.x + half_size, wp.y, wp.z + half_size) / patch_m, k = smoothstep(vec3(0), vec3(1), abs(N)); k /= k.x + k.y + k.z;
  vec3 y = texture(ltex, q.xz * far_tile.z).rgb;
  float rock = y.r * k.y + texture(ltex, q.zy * far_tile.xy).g * k.x + texture(ltex, q.xy * far_tile.xy).g * k.z;
  return pow(mix(1.0, y.b * 2.0, smoothstep(0.0, 1.0, part.x)) * mix(1.0, rock * 2.0, part.y), 0.4545);
}
float H(vec2 uv){ return texture(hmap, uv).r; }
void main(){
  float n = float(textureSize(hmap, 0).x);
  vec2 p = (wp.xz - origin + half_size) / (2.0 * half_size);
  vec2 uv = (p * (n - 1.0) + 0.5) / n; float d = 1.0 / n;
  vec3 N = normalize(vec3(H(uv - vec2(d,0)) - H(uv + vec2(d,0)), 2.0 * step_m, H(uv - vec2(0,d)) - H(uv + vec2(0,d))));
  vec3 light;
  if (baked == 1 && primary == 1) { vec2 q = texture(bmap, p).rg; light = ON_GROUND(q.x, q.y); }
  else if (baked == 1 && around == 1) { vec2 q = texture(amap, wp.xz / (6.0 * half_size) + 0.5).rg; light = ON_GROUND(q.x, q.y); }
  else light = ON_GROUND(max(dot(N, sun_dir), 0.0) * sunlit(wp, N), open_sky(wp, N));
  vec3 c = texture(cmap, p).rgb;
  float dist = length(wp - eye);
  if (primary == 0 && mode < 2) {
    vec2 s = texture(smap, p).rb;
    vec3 o = far_pal[0] * (1.0 - min(s.x + s.y, 1.0)) + far_pal[1] * s.x + far_pal[2] * s.y;
    if (mode == 1) c = mix(o, c, 0.15);
    else c = mix(c * (low_on == 1 ? low(s, N) : 0.8), o, overlay);
  } else if (mode == 0) {
    float far = smoothstep(250.0, 900.0, dist);
    vec3 f = vec3(1);
    if (low_on == 1 && far > 0.0) {
      vec3 a = texture(w1, p).rgb, b = texture(w2, p).rgb; float w[6] = float[6](a.r, a.g, a.b, b.r, b.g, b.b); vec2 s = vec2(0);
      for (int i = 0; i < 6; i++) { if (low_type[i] == 1.0) s.x += w[i]; else if (low_type[i] == 2.0) s.y += w[i]; }
      f = vec3(low(min(s, 1.0), N));
    }
    if (has_detail == 1) c *= mix(detail(p, N), f, far);
  }
  else if (mode == 1) c = mix(texture(lmap, p).rgb, c, 0.15);
  else if (mode == 2) {
    float t = clamp((wp.y - hrange.x) / max(hrange.y - hrange.x, 0.01), 0.0, 1.0);
    c = mix(mix(vec3(.13,.35,.25), vec3(.85,.78,.5), smoothstep(0.,.5,t)), vec3(.95), smoothstep(.5,1.,t));
    float s = max((hrange.y - hrange.x) / 25.0, 1.0); s = s > 7.5 ? 10.0 : (s > 3.5 ? 5.0 : (s > 1.5 ? 2.0 : 1.0));
    float q = wp.y / s; c *= 1.0 - 0.45 * (1.0 - smoothstep(0.0, 1.5, abs(fract(q - 0.5) - 0.5) / fwidth(q)));
  } else if (mode == 3) c = vec3(0.62);              // 4: sam kolor
  if (primary == 1 && mode != 1) c = mix(c, texture(lmap, p).rgb, overlay);
  if (primary == 1 && growth == 1) {
    vec2 n = vec2(textureSize(gmap, 0)); int id = int(texelFetch(gmap, ivec2((wp.xz + half_size) / (2.0 * half_size) * (n - 1.0) + 0.5), 0).r * 255.0 + 0.5);
    if (id > 0) c = mix(c, pal[id & 15], 0.5);
  }
  c *= light;
  if (primary == 1 && grid == 1) {
    vec2 g = (wp.xz + half_size) / step_m; vec2 w = fwidth(g); vec2 e = abs(fract(g - 0.5) - 0.5) / w;
    c = mix(c, vec3(0), 0.35 * (1.0 - min(min(e.x, e.y), 1.0)) * clamp(1.0 - max(w.x, w.y) * 3.0, 0.0, 1.0));
    vec2 b = (wp.xz + half_size) / patch_m; vec2 k = abs(fract(b - 0.5) - 0.5) / fwidth(b);
    c = mix(c, vec3(1.0, 0.85, 0.2), 0.5 * (1.0 - min(min(k.x, k.y), 1.0)));
  }
  if (primary == 0 && grid == 1) {                       // each tile of the surroundings has its own files
    vec2 b = wp.xz / (2.0 * half_size), k = abs(fract(b) - 0.5) / fwidth(b) / 1.6;
    c = mix(c, vec3(1.0, 0.85, 0.2), 0.7 * (1.0 - min(min(k.x, k.y), 1.0)));
  }
  if (primary == 0 && far_brush == 1 && grid == 1) {
    vec2 g = (wp.xz + half_size) / step_m, w = fwidth(g), e = abs(fract(g - 0.5) - 0.5) / w;
    c = mix(c, vec3(0), 0.3 * (1.0 - min(min(e.x, e.y), 1.0)) * clamp(1.0 - max(w.x, w.y) * 3.0, 0.0, 1.0));
  }
  if ((primary == 1 || far_brush == 1) && show_brush == 1) {
    float r = distance(wp.xz, brush.xy), px = fwidth(r) * 1.5;
    c = mix(c, vec3(1), 0.9 * (1.0 - smoothstep(0.0, px, abs(r - brush.z))));
    if (shaped == 0) c = mix(c, vec3(1), 0.4 * (1.0 - smoothstep(0.0, px, abs(r - brush.z * hard))));
    else {                                              // the picture of the brush, as brushes.Tip.weight
      vec2 q = wp.xz - brush.xy, s = vec2(textureSize(bshape, 0));
      vec2 t = vec2(q.x * bturn.x - q.y * bturn.y, -(q.x * bturn.y + q.y * bturn.x)) * max(s.x, s.y) / (2.0 * brush.z) / s + 0.5;
      if (all(greaterThan(t, vec2(0))) && all(lessThan(t, vec2(1)))) c = mix(c, vec3(1.0, 0.85, 0.3), 0.6 * texture(bshape, t).r);
    }
  }
  frag = vec4(mix(c, fog_col, fog.z > 0.5 ? smoothstep(fog.x, fog.y, dist) : 0.55 * smoothstep(1500.0, 9000.0, dist)), 1);
}"""
_OVERLAY = """#version 330
in vec3 wp; out vec4 frag; uniform sampler2D pic; uniform vec2 mid, size, right, up; uniform float strength; uniform vec3 eye, fog;
void main(){
  vec2 d = wp.xz - mid, q = vec2(dot(d, right), dot(d, up)) / size + 0.5; vec4 c = texture(pic, q);
  if (any(lessThan(q, vec2(0))) || any(greaterThan(q, vec2(1)))) discard;
  frag = vec4(c.rgb, c.a * strength * (fog.z > 0.5 ? 1.0 - smoothstep(fog.x, fog.y, length(wp - eye)) : 1.0));
}"""                                                    # a picture laid over the terrain, see overlays.py
# Wind as in the game. Leaves (RaShaderLeaf.fx): the whole crown moves, big plants slowly and far. In overgrowth that part of the shader
# is switched off, so its trees stand still. Grass (Undergrowth.fx) bends more towards the top; the 16 movements the game
# chooses from are computed by the engine, so their speed here is a guess.
_WIND = """uniform float time, girth;
vec3 wind(vec3 p){ if (girth <= 0.0) return p; float r = max(girth + p.y, 0.1); return p + sin(time / r * 5.0) * r * r / 1024.0; }
"""
# Gusts that travel over the map. The game has nothing like this: its shaders do not know where a plant stands or do not get the time.
# gust: direction (x, z), speed in m/s, strength 0-1, or -1 when the plants move as in the game.
_GUST = """uniform vec4 gust;
float dice(vec2 p){ vec3 q = fract(p.xyx * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float noise(vec2 p){ vec2 i = floor(p), f = p - i; f *= f * (3.0 - 2.0 * f);
  return mix(mix(dice(i), dice(i + vec2(1, 0)), f.x), mix(dice(i + vec2(0, 1)), dice(i + vec2(1, 1)), f.x), f.y); }
float gusts(vec2 w){ vec2 q = vec2(dot(w, gust.xy) - time * gust.z, dot(w, vec2(-gust.y, gust.x)));
  return smoothstep(0.25, 0.8, noise(q * vec2(0.075, 0.032)) * 0.65 + noise(q * vec2(0.21, 0.09) + 7.3) * 0.35); }
vec2 crown(vec3 p, float girth, vec2 w){ float r = max(girth + p.y, 0.1), k = gusts(w);      // the higher, the further
  return gust.xy * gust.w * (min(r * r / 380.0, r * 0.07) * (0.2 + 1.1 * k) + 0.05 * min(r * 0.25, 1.0) * (0.4 + k) * sin(time * 6.0 + p.x * 1.7 + p.z * 2.1)); }
"""
_CVS = """#version 330
uniform mat4 mvp; uniform sampler2D hmap; uniform float half_size, sink, tall;
in vec3 pos, nrm; in vec2 uv; in vec4 inst; out vec2 t; out float sel, shade; out vec3 wp, N;
""" + _WIND + _GUST + """void main(){
  bool blow = gust.w >= 0.0; vec3 pos = blow ? pos : wind(pos); shade = 1.0; float a = radians(inst.z), c = cos(a), s = sin(a);
  vec2 w = inst.xy + vec2(pos.x * c + pos.z * s, -pos.x * s + pos.z * c);
  float n = float(textureSize(hmap, 0).x);
  float h = texture(hmap, ((w + half_size) / (2.0 * half_size) * (n - 1.0) + 0.5) / n).r;
  if (blow && girth > 0.0) w += crown(pos, girth, inst.xy);
  if (blow && tall > 0.0) {                                    // crops
    float up = clamp(pos.y / tall, 0.0, 1.0), k = gusts(w), v = gust.w * up * (0.12 + 0.6 * k + 0.05 * sin(time * 7.0 + dot(w, vec2(1.3, 1.9))));
    w += gust.xy * pos.y * sin(v); pos.y *= cos(v); shade = 1.0 + 0.75 * (k - 0.45) * up * gust.w;
  }
  wp = vec3(w.x, h + pos.y - sink, w.y); gl_Position = mvp * vec4(wp, 1); t = uv; sel = inst.w;
  N = vec3(nrm.x * c + nrm.z * s, nrm.y, -nrm.x * s + nrm.z * c);
}"""
# Liście jak w RaShaderLeaf.fx: alfa razy 2 i światło z obu stron. Zamiast losowych punktów gry miękką krawędź
# daje "alpha to coverage": część z 4 próbek piksela zostaje tłem.
LEAF_REF = 0.25
TREE_NEAR = 45.0                                # bliżej drzewa mają dokładny model
_LEAF = """
uniform vec3 sun_dir, tree_sun, tree_amb; uniform float dense;     // dense > 1: pełniejsze korony na minimapie
float cover(float a, float ref){ return clamp((a - ref) / max(fwidth(a), 0.002) + 0.5, 0.0, 1.0); }
vec3 leaf(vec3 c, vec3 N, float sun){
  float h = 0.5 + 0.5 * dot(normalize(N + vec3(0.0, 1e-4, 0.0)), sun_dir);
  return clamp(c * (tree_amb + h * h * tree_sun * sun), 0.0, 1.0);
}
"""
_CFS = """#version 330
uniform sampler2D tex; uniform vec3 fog_col, fog, eye; uniform int lit; in vec2 t; in float sel, shade; in vec3 wp, N; out vec4 frag;
#define SEED gl_FragCoord.xy""" + _SHADE + _LEAF + """
void main(){
  vec4 c; float k;
  if (lit == 1) { c = texture(tex, t, 1.0); k = cover(c.a * dense, 0.25); c.rgb = leaf(c.rgb, N, 1.0); }      // the game does not shade leaves
  else {                               // zboże: z daleka ma być zwartym łanem, więc wzmacniam przezroczystość
    c = texture(tex, t); vec2 s = vec2(textureSize(tex, 0)), x = dFdx(t) * s, y = dFdy(t) * s;
    float lod = 0.5 * log2(max(max(dot(x, x), dot(y, y)), 1e-8)); k = cover(c.a * (1.0 + max(lod, 0.0) * 0.6), 0.35);
    c.rgb *= 0.55 + 0.45 * sunlit(wp, vec3(0, 1, 0));
  }
  if (k <= 0.0) discard;
  frag = vec4(mix(mix(c.rgb * shade, vec3(1.0, 0.75, 0.2), sel * 0.25), fog_col, fog.z > 0.5 ? smoothstep(fog.x, fog.y, length(wp - eye)) : 0.0), k); }"""
# Trawa jak w Undergrowth.fx: kolor z terenu pod kępą, podstawa na ziemi, a na końcu zasięgu kępy maleją do zera.
_GVS = """#version 330
uniform mat4 mvp; uniform sampler2D hmap; uniform float half_size, range; uniform vec3 eye, sun_dir, sun_col, sky_col; uniform sampler2D bmap;
uniform float time, sway;
in vec3 pos; in vec2 uv; in float bend; in vec4 inst; in vec3 more; out vec2 t, p; out vec3 wp, light; flat out float own;
#define QUICK
""" + _SHADE + _GUST + """float H(vec2 w){ float n = float(textureSize(hmap, 0).x); return texture(hmap, ((w + half_size) / (2.0 * half_size) * (n - 1.0) + 0.5) / n).r; }
void main(){
  float a = radians(inst.z), c = cos(a), s = sin(a); vec3 q = pos * inst.w;
  vec2 w = inst.xy + vec2(q.x * c + q.z * s, -q.x * s + q.z * c), w0 = w; float h = H(inst.xy);
  float blade = q.y, shade = 1.0;
  if (gust.w >= 0.0 && sway * more.z > 0.0) {
    float flex = min(sqrt(sway * more.z / 0.015), 1.4), k = gusts(w), v = 1.2 * gust.w * flex * (0.15 + 0.85 * k + 0.08 * sin(time * 7.0 + dot(inst.xy, vec2(1.3, 1.9))));
    v = min(v, 1.3) * (0.35 + 0.65 * bend); w += gust.xy * q.y * sin(v); blade *= cos(v); shade += 0.9 * (k - 0.45) * bend * min(flex, 1.0) * gust.w;
  } else if (sway * more.z > 0.0) {
    float k = floor(fract(sin(dot(inst.xy, vec2(12.9898, 78.233))) * 43758.5453) * 16.0);
    w += vec2(sin(time * (1.1 + 0.06 * k) + k * 2.4), cos(time * (0.9 + 0.05 * k) + k * 1.7)) * sway * bend * more.z * 3.0;
  }
  float grow = clamp((range - distance(vec3(inst.x, h, inst.y), eye)) / (range * 0.25), 0.0, 1.0); h = H(w0);
  wp = vec3(w.x, h + more.y + blade * grow, w.y); gl_Position = grow > 0.0 ? mvp * vec4(wp, 1) : vec4(2, 2, 2, 1);
  vec3 N = normalize(vec3(H(w - vec2(1, 0)) - H(w + vec2(1, 0)), 2.0, H(w - vec2(0, 1)) - H(w + vec2(0, 1))));
  p = (w0 + half_size) / (2.0 * half_size);
  if (baked == 1) { vec2 k = textureLod(bmap, p, 0.0).rg; light = ON_GROUND(k.x, k.y) * shade; }
  else light = ON_GROUND(max(dot(N, sun_dir), 0.0) * sunlit(wp, N), open_sky(vec3(w0.x, h, w0.y), N)) * shade;
  t = uv; own = more.x;
}"""
_GFS = """#version 330
uniform sampler2D tex, cmap; uniform vec3 fog_col, fog, eye; in vec2 t, p; in vec3 wp, light; flat in float own; out vec4 frag;
void main(){
  vec4 c = texture(tex, t); float k = clamp((c.a - 0.25) / max(fwidth(c.a), 0.002) + 0.5, 0.0, 1.0); if (k <= 0.0) discard;
  c.rgb *= mix(vec3(1.0), texture(cmap, p).rgb * 2.0, own) * light;
  frag = vec4(mix(c.rgb, fog_col, fog.z > 0.5 ? smoothstep(fog.x, fog.y, length(wp - eye)) : 0.0), k);
}"""
_RVS = """#version 330
uniform mat4 mvp; uniform sampler2D hmap; uniform float half_size;
in vec2 pos; in vec4 uv; in float alpha, high; out vec4 t; out float a; out vec3 wp;
void main(){
  float n = float(textureSize(hmap, 0).x);
  wp = vec3(pos.x, high > -9000.0 ? high : texture(hmap, ((pos + half_size) / (2.0 * half_size) * (n - 1.0) + 0.5) / n).r + 0.05, pos.y);
  gl_Position = mvp * vec4(wp, 1); t = uv; a = alpha; if (max(abs(pos.x), abs(pos.y)) > half_size) a = 0.0;
}"""
_RFS = """#version 330
uniform sampler2D bmap; uniform float half_size; uniform sampler2D t0, t1; uniform vec3 fog_col, fog, eye; uniform float blend; uniform int sel; in vec4 t; in float a; in vec3 wp; out vec4 frag;
uniform vec3 sun_dir, sun_col, sky_col;
#define SEED gl_FragCoord.xy""" + _SHADE + """
void main(){
  vec3 N = normalize(cross(dFdx(wp), dFdy(wp))); if (N.y < 0.0) N = -N;
  vec3 light;
  if (baked == 1) { vec2 q = texture(bmap, (wp.xz + half_size) / (2.0 * half_size)).rg; light = ON_GROUND(q.x, q.y); }
  else light = ON_GROUND(max(dot(N, sun_dir), 0.0) * sunlit(wp, N), open_sky(wp, N));
  vec4 c0 = texture(t0, t.xy); vec3 c = mix(texture(t1, t.zw * 0.1).rgb, c0.rgb, blend) * light;   // jak RoadCompiled.fx
  c = mix(mix(c, vec3(1.0, 0.75, 0.2), float(sel) * 0.18), fog_col, fog.z > 0.5 ? smoothstep(fog.x, fog.y, length(wp - eye)) : 0.0);
  frag = vec4(c, c0.a * clamp(a, 0.0, 1.0));
}"""
_OVS = """#version 330
uniform mat4 mvp; in vec3 pos, nrm; in vec2 uv0, uv1, uv2, uv3; in vec4 r0, r1, r2, spot; in float tint, sheet;
out vec2 a, b, d; out vec3 N, wp, lm; flat out float sel;
""" + _WIND + _GUST + """void main(){
  bool blow = gust.w >= 0.0; vec4 p = vec4(blow ? pos : wind(pos), 1); wp = vec3(dot(r0, p), dot(r1, p), dot(r2, p));
  if (blow && girth > 0.0) wp.xz += crown(pos, girth, vec2(r0.w, r2.w));
  N = vec3(dot(r0.xyz, nrm), dot(r1.xyz, nrm), dot(r2.xyz, nrm)); a = uv0; b = uv1; d = uv2; sel = tint;
  lm = vec3(spot.xy + uv3 * spot.zw, uv3.x < -8.0 ? -9.0 : sheet);
  gl_Position = mvp * vec4(wp, 1);
}"""
_OFS = """#version 330
uniform sampler2D t0, t1, t2; uniform sampler2DArray sheets; uniform int cut; uniform vec3 sun_col, sky_col, fog_col, fog, eye, lamp_col;
in vec2 a, b, d; in vec3 N, wp, lm; flat in float sel; out vec4 frag;
#define SEED gl_FragCoord.xy""" + _SHADE + _LEAF + """
void main(){
  vec4 c = texture(t0, a, cut == 3 ? 1.0 : 0.0), q = texture(t1, b); vec3 e = c.rgb * q.rgb * texture(t2, d).rgb;      // jak RaShaderSTM.fx
  float k = cut == 0 ? 1.0 : cover(cut == 1 ? q.a : cut == 3 ? c.a * dense : c.a, cut == 3 ? 0.25 : 0.4); if (k <= 0.0) discard;
  if (cut == 3) e = leaf(c.rgb, N, 1.0);
  else {                                               // as RaShaderSTM.fx. q: sun, sky and lamps of the lightmap
    vec3 n = normalize(N), q; float l = dot(n, sun_dir), h = 0.5 + 0.5 * l;
    if (baked == 1 && lm.z > -0.5) q = texture(sheets, lm).rgb;
    else q = vec3(min(max(l, 0.0) * 2.0, 1.0) * sunlit(wp, n), open_sky(wp, n), 0.0);
    e *= 2.0 * (sky_col * q.y * clamp((1.0 - l * 0.2) * 0.65, 0.0, 1.0) + sun_col * h * h * q.x + lamp_col * q.z);
  }
  float dist = length(wp - eye);
  if (sel > 0.5) e = mix(e, sel > 1.5 ? vec3(0.35, 0.8, 1.0) : vec3(1.0, 0.75, 0.2), 0.45);
  frag = vec4(mix(e, fog_col, fog.z > 0.5 ? smoothstep(fog.x, fog.y, dist) : 0.55 * smoothstep(1500.0, 9000.0, dist)), k);
}"""
# Cząstki jak w Particles.fx: kwadrat zwrócony do oka, dwie klatki animacji zmieszane ze sobą. Kolor jest pomnożony przez alfę,
# więc dym (przykrywa) i ogień (dodaje światło) rysują się razem, od najdalszych.
_PVS = """#version 330
uniform mat4 mvp; uniform vec3 right, up;
in vec3 pos, col; in vec4 uv; in vec2 cell; in float size, alpha, mix_, turn, layer, add, flat_;
out vec2 a, b; out vec4 c; out vec3 wp; out float m; flat out float l, plus;
void main(){
  vec2 q = vec2(gl_VertexID & 1, gl_VertexID >> 1), p = (q - 0.5) * size; float k = cos(turn), s = sin(turn);
  p = vec2(p.x * k - p.y * s, p.x * s + p.y * k);
  wp = pos + (flat_ > 0.5 ? vec3(p.x, 0.05, p.y) : right * p.x + up * p.y); gl_Position = mvp * vec4(wp, 1);
  q.y = 1.0 - q.y; a = uv.xy + q * cell; b = uv.zw + q * cell; c = vec4(col, alpha); m = mix_; l = layer; plus = add;
}"""
_PFS = """#version 330
uniform sampler2DArray tex; uniform vec3 sun_col, fog_col, fog, eye; in vec2 a, b; in vec4 c; in vec3 wp; in float m; flat in float l, plus; out vec4 frag;
void main(){
  vec4 t = mix(texture(tex, vec3(a, l)), texture(tex, vec3(b, l)), m);
  float k = t.a * c.a, f = fog.z > 0.5 ? smoothstep(fog.x, fog.y, length(wp - eye)) : 0.0;
  if (plus > 0.5) k *= 1.0 - f;
  if (k < 0.004) discard;
  vec3 e = pow(t.rgb, vec3(2.2)) * c.rgb * (plus > 0.5 ? vec3(1.0) : 0.35 + 0.65 * sun_col);
  e = pow(e / (1.0 + 0.25 * e), vec3(1.0 / 2.2));
  frag = vec4((plus > 0.5 ? e : mix(e, fog_col, f)) * k, k * (1.0 - plus));
}"""
_LVS = "#version 330\nuniform mat4 mvp; in vec3 pos; out vec3 wp; void main(){ wp = pos; gl_Position = mvp * vec4(pos, 1); }"
_LFS = """#version 330
uniform vec4 col; uniform vec3 fog_col, fog, eye; in vec3 wp; out vec4 frag;
void main(){ float f = fog.z > 0.5 ? smoothstep(fog.x, fog.y, length(wp - eye)) : 0.0; frag = vec4(mix(col.rgb, fog_col, f), mix(col.a, 1.0, f)); }"""


# Kopuła z common/Sky/Skydome: u to strona świata, v wysokość (0 w zenicie, 1 na horyzoncie). domeRotation obraca ją zgodnie z zegarem;
# sprawdzone na mapach PR, gdzie słońce z tekstury stoi tam, skąd pada światło. Chmury leżą na płaskim suficie, jak drugie UV siatki.
_SVS = """#version 330
out vec2 q; void main(){ q = vec2(gl_VertexID == 1 ? 3 : -1, gl_VertexID == 2 ? 3 : -1); gl_Position = vec4(q, 0, 1); }"""
_SFS = """#version 330
in vec2 q; out vec4 frag;
uniform vec3 right, up, ahead; uniform sampler2D sky, c1, c2; uniform float rot; uniform vec2 weight, fade;
void main(){
  vec3 d = normalize(ahead + q.x * right + q.y * up);
  float a = atan(d.x, d.z) - rot, h = asin(clamp(d.y, -1.0, 1.0));
  vec2 uv = vec2(fract((2.945243 - a) / 6.2831853), clamp(1.0 - h / 1.5707963, 0.001, 0.999));
  vec3 c = textureLod(sky, uv, 0.0).rgb;
  if (d.y > 0.0) {
    float r = h > 0.0873 ? 0.3 / tan(h) : mix(5.6, 3.43, h / 0.0873), b = a - 0.14;      // przy horyzoncie sufit się zagina
    vec2 p = vec2(-sin(b), cos(b)) * r + vec2(0, 1);
    float far = 1.0 / length(vec2(cos(h) / 878.7, sin(h) / 290.0));
    vec4 k = (texture(c1, p) * weight.x + texture(c2, p) * weight.y) * (1.0 - clamp((far - fade.x) / max(fade.y, 0.001), 0.0, 1.0));
    c = mix(c, k.rgb, clamp(k.a, 0.0, 1.0));
  }
  frag = vec4(c, 1);
}"""


class Overlay(QWidget):
    """Napisy i ramka zaznaczania nad widokiem 3D. Nie przejmuje myszy."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def _hud(self, q, s) -> None:
        c = QPointF(self.width() / 2, self.height() / 2)
        q.setPen(QPen(QColor(0, 0, 0, 160), 3))
        q.drawPoint(c)
        q.setPen(QPen(QColor(255, 255, 255, 220), 1.6))
        q.drawPoint(c)
        what = "Swimming" if s.swim else ("Standing", "Crouching", "Prone")[s.pose]
        text = "{0}, eyes {1:.2f} m above ground   ·   Shift sprint, Space jump, Ctrl crouch, Z prone   ·   Esc ends".format(what, s.eye[1] - s.pos[1])
        self._line(q, text)

    def _line(self, q, text: str) -> None:
        """One line of text at the top of the view."""
        c, m = QPointF(self.width() / 2, 0), q.fontMetrics()
        r = QRectF(c.x() - m.horizontalAdvance(text) / 2 - 12, 10, m.horizontalAdvance(text) + 24, m.height() + 12)
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(20, 22, 26, 190))
        q.drawRoundedRect(r, 5, 5)
        q.setPen(QColor(235, 238, 242))
        q.drawText(r, Qt.AlignCenter, text)

    def _sun(self, q) -> None:
        """Krzyżyk na środku i miejsce, w którym stoi słońce."""
        v, c = self.view, QPointF(self.width() / 2, self.height() / 2)
        S, ok = v.screen((v.eye + v.sun() * 1000)[None])
        for col, w in ((QColor(0, 0, 0, 170), 4.0), (QColor(255, 214, 90), 1.8)):
            q.setPen(QPen(col, w))
            q.setBrush(Qt.NoBrush)
            for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                q.drawLine(c + QPointF(x, y) * 5, c + QPointF(x, y) * 13)
            if ok[0]:
                p = QPointF(*S[0])
                q.drawEllipse(p, 17, 17)
                for a in np.arange(8) * np.pi / 4:
                    e = QPointF(float(np.cos(a)), float(np.sin(a)))
                    q.drawLine(p + e * 22, p + e * 29)

    def paintEvent(self, _) -> None:
        v = self.view
        if v.lv is None or not (v.grid or v.labels or v.band or v.soldier or v.sun_mark or v.gizmo or v._pace_seen > time.monotonic()):
            return
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        if v.grid and not v.soldier:
            f = QFont(self.font())
            f.setPointSizeF(8)
            q.setFont(f)
            m = q.fontMetrics()
            for text, (a, b), far in v.tile_labels():
                p = a + (b - a) / max(np.hypot(*(b - a)), 1) * 34
                r = QRectF(p[0] - m.horizontalAdvance(text) / 2 - 3, p[1] - m.height() / 2, m.horizontalAdvance(text) + 6, m.height())
                if r.intersects(QRectF(self.rect())):
                    q.fillRect(r, QColor(20, 22, 26, 130))
                    q.setPen(QColor(255, 220, 90) if far else QColor(255, 240, 180))
                    q.drawText(r, Qt.AlignCenter, text)
        if v.sun_mark:
            self._sun(q)
        if v.soldier:
            self._hud(q, v.soldier)
        elif v._pace_seen > time.monotonic():
            m = v.fly_speed()
            self._line(q, f"Flying speed × {v.pace:.2g}   ·   {m:.{0 if m >= 10 else 1}f} m/s here" + ("   ·   wheel up: faster" if v.pace < .4 else ""))
        if v.labels:
            S, ok = v.screen(np.array([l[0] for l in v.labels], float))
            f = QFont(self.font())
            f.setPointSizeF(8.5)
            f.setBold(True)
            q.setFont(f)
            m = q.fontMetrics()
            for (_, text, col), (x, y), on in zip(v.labels, S, ok):
                if not on or not (-100 < x < self.width() + 100 and -40 < y < self.height() + 40):
                    continue
                lines = text.split("\n")
                w, h = max(m.horizontalAdvance(t) for t in lines) + 8, m.height() * len(lines) + 4
                r = QRectF(x - w / 2, y - h - 6, w, h)
                q.setPen(Qt.NoPen)
                q.setBrush(QColor(20, 22, 26, 190))
                q.drawRoundedRect(r, 3, 3)
                q.setPen(QColor(*(int(c * 255) for c in col[:3])))
                q.drawText(r, Qt.AlignCenter, text)
        if v.gizmo and not v.soldier and v.lv is not None and (v.objects_on or v.gizmo.always):
            v.gizmo.draw(q)
        if v.band:
            a, b = v.band
            q.setPen(QPen(QColor(255, 210, 60), 1.5, Qt.DashLine))
            q.setBrush(QColor(255, 210, 60, 30))
            q.drawRect(QRectF(QPointF(*a), QPointF(*b)).normalized())


class View3D(water.WaterView, QOpenGLWidget):
    hovered = Signal(object)                 # (x, z) albo None
    pressed = Signal(float, float, object)
    dragged = Signal(float, float, float)    # x, z, dt
    released = Signal()
    double_clicked = Signal(float, float)
    resize_brush = Signal(float)
    paced = Signal(float)
    walking = Signal(bool)
    fov, walk_fov = FOV, WALK_FOV
    _range = 0.0, 1.0                        # lowest and highest point of the map
    _far_low = 0.0                           # lowest point of the surroundings
    far_least = 0.0                          # smallest radius of the brush outside the map

    def __init__(self):
        super().__init__()
        f = QSurfaceFormat()
        f.setVersion(3, 3)
        f.setProfile(QSurfaceFormat.CoreProfile)
        f.setDepthBufferSize(24)
        f.setSamples(4)
        self.setFormat(f)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(500, 400)
        self.lv: Level | None = None
        self.ctx = None
        self.eye, self.yaw, self.pitch = np.array([0.0, 400.0, -600.0]), 0.0, -35.0
        self.brush_tip, self._tip_tex = None, (None, None)           # brushes.Tip, and (its shape, texture)
        self.mode, self.grid, self.brush_radius, self.brush_hard = 0, True, 20.0, 0.4
        self.brush_visible, self.cursor3d = True, None
        self.lines: list[tuple[np.ndarray, tuple, bool]] = []
        self.marks: list[tuple[np.ndarray, tuple, float]] = []       # punkty kontrolne: pozycje, kolor, rozmiar
        self._details: tuple | None = None
        self._roads: dict[str, tuple] = {}
        self._road_data: dict[str, tuple] = {}
        self._road_tex: dict[str, tuple] = {}
        self._pprog = None
        self.road_loader = None                                      # nazwa szablonu -> (rgba0, rgba1, blend)
        self._keys: set[int] = set()
        self._codes: dict[int, int] = {}                             # held key -> its code in Windows
        self.keymap = keys.Map()
        self._pending: dict[str, list[int]] = {}
        self._reload = False
        self._clumps: dict[str, tuple] = {}
        self._clump_data: dict[str, np.ndarray] = {}
        self._crops = {}
        self._last, self._drag, self._painting = QPoint(), None, False
        self.mods = Qt.NoModifier                                    # klawisze trzymane razem z myszą
        self.pace, self._pace_seen = 1.0, 0.0                        # speed of flying, set with the wheel
        self.turner, self._turn = None, None                         # narzędzie, które środkowym przyciskiem obraca zamiast przesuwać widok
        self._clock = QElapsedTimer()
        self._clock.start()
        self._clock_fx = QElapsedTimer()
        self._clock_fx.start()
        self._timer = QTimer(self, interval=16, timeout=self._tick)
        self._timer.start()
        self.labels: list[tuple] = []                                # (punkt, tekst, kolor)
        self.band = None                                             # ramka zaznaczania: dwa punkty ekranu
        self.gizmo = None                                            # uchwyty zaznaczonych obiektów (ui_gizmo.Gizmo)
        self.far = False                                             # the brush reaches the surroundings
        self.around_on = True                                        # the surroundings are drawn
        self._overlays, self._laying = [], 0                         # pictures over the terrain: (image, overlays.Overlay); 1 while they are drawn
        self.layer_tint, self.layer_colors = 0.0, LAYER_COLORS.copy()       # 0-1: how strongly the colours of the layers cover the ground
        self._low, self._low_dirty, self.low_on, self.low_types = None, False, True, [0.0] * 6      # low detail texture and its size
        self.sky_clicks = False                                      # klik ponad horyzontem też coś znaczy
        self.env = {"sun_dir": (0.45, 0.65, -0.61), "sun": (0.50, 0.47, 0.40), "sky": (0.58, 0.56, 0.50), "osun": (0.66, 0.61, 0.52), "osky": (0.70, 0.67, 0.60),
                    "fog_color": (0.73, 0.80, 0.81), "fog": (100.0, 750.0), "fog_on": False, "water": (0.2, 0.32, 0.35)}
        self.sun_mark, self._sky_tex = False, {}                     # znacznik słońca i wczytane tekstury nieba
        self.objects_on = True
        self._obj = np.zeros((0, 6)), np.zeros(0, int), [], np.zeros(0, np.float32)
        self.effects_on, self._fx_source, self._fx, self._fx_dirty = True, None, None, True      # dym i ogień
        self.sway_on, self.sway_trees, self._sway_seen = True, False, False                      # sway_trees: overgrowth too, unlike the game
        self._fx_tex, self._fx_names, self._fx_seen, self._fx_t0 = None, [], False, time.perf_counter()
        self._ghost = self._extra = self._always = np.zeros((0, 6)), np.zeros(0, int), []
        self._all_near = False
        self._models, self._kinds, self._otex = None, {}, {}
        self._wait, self._ready, self._pool = set(), deque(), ThreadPoolExecutor(3)
        self._obj_dirty, self._obj_eye, self._batches = True, None, []
        self.shadows_on, self._shade_use, self._shade_new, self._shade = False, False, 0, []     # live shadows, a counter of changes
        self.sky_light, self.sky_left, self._dome = True, 0, None                                # the sky with them; pictures still to be drawn
        self.baked_on, self._lights, self._light_tex, self._spots = False, None, None, None       # lightmaps shown on the map
        self.overlay = Overlay(self)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.overlay.setGeometry(self.rect())

    def set_lights(self, lights) -> None:
        """Lightmaps to show (bake.Lights) or None."""
        self._lights, self._spots, self._obj_dirty = lights, None, True
        if self._light_tex:
            self.makeCurrent()
            for t in self._light_tex:
                t.release()
        self._light_tex = None
        self.update()

    def _light_textures(self):
        if self._light_tex is None:
            g, s = self._lights.ground, self._lights.sheets
            g = np.full((1, 1, 3), 255, np.uint8) if g is None else g
            s = s if len(s) else np.full((1, 1, 1, 3), (255, 255, 0), np.uint8)
            r = getattr(self._lights, "around", None)
            r = np.full((1, 1, 2), 255, np.uint8) if r is None else r
            a = self.ctx.texture((g.shape[1], g.shape[0]), 3, np.ascontiguousarray(g).tobytes(), alignment=1)
            b = self.ctx.texture_array((s.shape[2], s.shape[1], len(s)), 3, np.ascontiguousarray(s).tobytes(), alignment=1)
            a.build_mipmaps()
            a.repeat_x = a.repeat_y = b.repeat_x = b.repeat_y = False
            b.filter = moderngl.LINEAR, moderngl.LINEAR
            r = self.ctx.texture((r.shape[1], r.shape[0]), 2, np.ascontiguousarray(r).tobytes(), alignment=1)
            r.repeat_x = r.repeat_y = False
            self._light_tex = a, b, r
        return self._light_tex

    def _light_spots(self) -> np.ndarray:
        """(n, 2, 5): where the lightmap of every object lies, for its near and far model. Sheet -9: it has none."""
        if self._spots is None or self._spots[0] is not self._obj[0] or self._spots[1] is not self._obj[1]:
            pose, kind, names = self._obj[:3]
            W, out, lib = self._lights.where, np.tile(np.float32([0, 0, 0, 0, -9]), (len(pose), 2, 1)), self._models and self._models.lib
            files = [lib.parts(n)[:1] for n in names] if lib else [()] * len(names)
            stem = [f[0][0].replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0].lower() if f else "" for f in files]
            for i, (p, k) in enumerate(zip(pose[:, :3].tolist(), kind.tolist())):
                q = tuple(int(v) for v in p)
                a = W.get((stem[k], 0, *q))
                if a:
                    b = next((W[t] for t in ((stem[k], j, *q) for j in range(6, 0, -1)) if t in W), a)
                    out[i] = (*a[1:], a[0]), (*b[1:], b[0])
            self._spots = self._obj[0], self._obj[1], out
        return self._spots[2]

    # ---- obiekty ----
    def set_models(self, models) -> None:
        """Nowe źródło modeli (inna mapa albo mod)."""
        self._models, self._kinds, self._wait = models, {}, set()
        self._ready.clear()
        self._otex, self._obj_dirty = {}, True
        self.update()

    def set_suffix(self, suffix: str) -> None:
        """Another custom texture suffix of the map: only the textures that have such a version are read again."""
        m = self._models
        if m is None or m.suffix == suffix:
            return
        was, m.suffix = m.suffix, suffix
        self._fx_names, self._fx_dirty = [], True
        if self.ctx is None:
            return
        self.makeCurrent()
        new = {}
        for k in [k for k in self._otex if k.split("|")[0]]:
            name, _, ref = k.partition("|")
            if m.file(name, was) != m.file(name, suffix):
                old = self._otex.pop(k)
                new[old] = self._texture(name, [0], float(ref or 0))
        for parts, *_ in self._kinds.values() if new else ():
            for lod in parts:
                for _, tex, _ in lod:
                    tex[:] = [new.get(t, t) for t in tex]
        for t in new:
            t.release()
        self.update()

    def set_objects(self, pose: np.ndarray, kind: np.ndarray, names: list[str], tint: np.ndarray) -> None:
        """pose: (n, 6) x, y, z, yaw, pitch, roll; kind: numer nazwy w names; tint: 1 = zaznaczony."""
        self._obj, self._obj_dirty, self._fx_dirty = (pose, kind, names, tint), True, True
        self.update()

    def set_ghost(self, objs) -> None:
        """Podgląd obiektów, które dopiero mają stanąć."""
        self._ghost, self._obj_dirty, self._fx_dirty = self._packed(objs), True, True
        self.update()

    def set_extra(self, objs) -> None:
        """Dodatkowe modele spoza StaticObjects.con, np. pojazdy."""
        self._extra, self._obj_dirty = self._packed(objs), True
        self.update()

    def set_always(self, objs) -> None:
        """Obiekty rysowane niezależnie od narzędzia, np. windy i bramy."""
        self._always, self._obj_dirty, self._fx_dirty = self._packed(objs), True, True
        self.update()

    @staticmethod
    def _packed(objs):
        names = sorted({o.name.lower() for o in objs})
        at = {n: i for i, n in enumerate(names)}
        return ob.arrays(objs), np.array([at[o.name.lower()] for o in objs], int), names

    @property
    def loading(self) -> int:
        return len(self._wait)

    def _request(self, name: str) -> None:
        if name in self._kinds or name in self._wait or self._models is None:
            return
        self._wait.add(name)
        m, ready = self._models, self._ready

        def job():
            try:
                r = m.load(name)
            except Exception:                              # zepsuty model nie może zatrzymać podglądu
                r = [[], []]
            ready.append((m, name, r))
        self._pool.submit(job)

    # ---- efekty ----
    def set_effects(self, source) -> None:
        self._fx_source, self._fx_dirty = source, True
        self.update()

    def _fx_field(self, sets):
        """Emitery i ich tekstury. Tekstury zostają na karcie, dopóki nie dojdzie nowa."""
        f = effects.Field(self._fx_source, sets)
        if any(t not in self._fx_names for t in f.textures):
            self._fx_names = sorted({*self._fx_names, *f.textures})
            n, L = 512, []
            for t in self._fx_names:
                img = self._models.image(t + ".dds", 1024) if self._models else None
                L.append(np.zeros((n, n, 4), np.uint8) if img is None else np.asarray(Image.fromarray(img).resize((n, n), Image.BILINEAR)))
            if self._fx_tex:
                self._fx_tex.release()
            self._fx_tex = self.ctx.texture_array((n, n, len(L)), 4, np.stack(L).tobytes())
            self._fx_tex.build_mipmaps()
            self._fx_tex.filter = moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR
            self._fx_tex.repeat_x = self._fx_tex.repeat_y = False
        if f.n:
            f.c["layer"] = np.array([self._fx_names.index(d["texture"]) for d in f.defs], np.float32)
        return f

    def _draw_effects(self, mvp: bytes, right, up, field=None, t=None, cut=None, eye=None) -> int:
        """Rysuje cząstki i zwraca ich liczbę."""
        a = field.frame(time.perf_counter() - self._fx_t0 + 500 if t is None else t, self.eye if eye is None else eye, cut)
        if not len(a):
            return 0
        c, P = self.ctx, self.pprog
        if self._fx_buf.size < a.nbytes:
            self._fx_buf.orphan(a.nbytes * 2)
        self._fx_buf.write(a.tobytes())
        P["mvp"].write(mvp)
        P["right"].value, P["up"].value, P["tex"].value = tuple(map(float, right)), tuple(map(float, up)), 0
        self._light(P)
        self._fx_tex.use(0)
        c.enable(moderngl.BLEND | moderngl.DEPTH_TEST)
        c.disable(moderngl.CULL_FACE)
        c.blend_func = moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA
        c.fbo.depth_mask = False
        self._fx_vao.render(moderngl.TRIANGLE_STRIP, vertices=4, instances=len(a))
        c.fbo.depth_mask = True
        c.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        c.disable(moderngl.BLEND)
        return len(a)

    def _effects(self, m: np.ndarray) -> None:
        self._fx_seen = False
        if not (self.effects_on and self.objects_on and self._fx_source and self._models) or self._all_near:
            return
        if self._fx_dirty:
            self._fx, self._fx_dirty = self._fx_field([self._obj[:3], self._always, self._ghost]), False
        if self._fx.n:
            r, u, _ = self._axes()
            self._fx_seen = self._draw_effects(m.T.astype("f4").tobytes(), r, u, self._fx, cut=effects.planes(m)) > 0

    def effect_picture(self, name: str, w: int, h: int):
        """Obrazek samego efektu (dym, ogień) albo None, gdy obiekt nie ma cząstek."""
        from PySide6.QtGui import QImage
        if self.ctx is None or self._fx_source is None or not self._fx_source.emitters(name):
            return None
        self.makeCurrent()
        old = self.ctx.detect_framebuffer(self.defaultFramebufferObject())
        f = self._fx_field([(np.zeros((1, 6)), np.zeros(1, int), [name])])
        t, a = max(((t, f.frame(t, np.array([0.0, 0.0, -1e-3]))) for t in 500 + np.arange(8) * 0.13), key=lambda q: float((q[1]["alpha"] * q[1]["size"] ** 2).sum()))      # migające też mają być widać
        if len(a):                                         # kadr obejmuje prawie wszystkie cząstki
            s = a["size"][:, None] / 2
            lo, hi = np.percentile(a["pos"] - s, 8, axis=0), np.percentile(a["pos"] + s, 92, axis=0)
        else:
            lo, hi = np.full(3, -1.0), np.full(3, 1.0)
        mid, R = (lo + hi) / 2, max(float((hi - lo).max()) * 0.56, 0.2)
        d = np.array([-0.5, -0.12, 0.86])
        d /= np.linalg.norm(d)
        r = np.cross([0, 1, 0], d)
        r /= np.linalg.norm(r)
        u = np.cross(d, r)
        M = np.eye(4)
        M[0, :3], M[1, :3], M[2, :3] = r / (R * w / h), u / R, d / 5000
        M[:3, 3] = -M[:3, :3] @ mid
        fb, env = self.ctx.simple_framebuffer((w, h)), self.env
        fb.use()
        self.ctx.clear(0.36, 0.45, 0.52, 1.0, 1.0)
        self.env = {**env, "fog_on": False, "sun": (0.9, 0.87, 0.8)}
        self._draw_effects(M.T.astype("f4").tobytes(), r, u, f, t, eye=mid - d * R * 4)
        self.env = env
        data = np.frombuffer(fb.read(components=3, alignment=1), np.uint8).reshape(h, w, 3)[::-1].tobytes()
        fb.release()
        old.use()
        self.doneCurrent()
        return QImage(data, w, h, w * 3, QImage.Format_RGB888).copy()

    def _soft(self, on: bool) -> None:
        """Alfa wyznacza, ile próbek piksela przykrywa liść. Alfę samego okna wyrównuje koniec paintGL()."""
        (self.ctx.enable_direct if on else self.ctx.disable_direct)(0x809E)        # GL_SAMPLE_ALPHA_TO_COVERAGE

    def _holed(self, img: np.ndarray, ref: float):
        """Tekstura z dziurami. Z daleka zostaje tak samo gęsta jak z bliska."""
        t = self.ctx.texture((img.shape[1], img.shape[0]), 4, np.ascontiguousarray(img).tobytes())
        t.build_mipmaps()
        if (img[..., 3] < 250).any():
            for i, m in enumerate(dds.leaf_mips(img, ref)):
                t.write(m.tobytes(), level=i + 1)
        t.anisotropy = 2.0
        return t

    def _texture(self, name: str, limit: list, ref: float = 0.0):
        """ref > 0: próg przezroczystości materiału, który ma dziury."""
        k = name.replace("\\", "/").lower().lstrip("/") + (f"|{ref}" if ref else "")
        if k not in self._otex:
            img = self._models.image(name) if name else None
            if img is None:
                img = np.full((2, 2, 4), 255 if not name else 170, np.uint8)
                img[..., 3] = 255
            if ref:
                t = self._holed(img, ref)
            else:
                t = self.ctx.texture((img.shape[1], img.shape[0]), 4, img.tobytes())
                t.build_mipmaps()
                t.anisotropy = 4.0
            self._otex[k] = t
            limit[0] -= img.size
        return self._otex[k]

    def _take_models(self) -> None:
        """Przenosi gotowe modele na kartę po trochu, żeby okno się nie zacinało."""
        budget = [6_000_000]
        while self._ready and budget[0] > 0:
            m, name, lods = self._ready.popleft()
            if m is not self._models:
                continue
            self._wait.discard(name)
            out, lo, hi = [], np.full(3, np.inf), np.full(3, -np.inf)
            ins = [self.ctx.buffer(reserve=72, dynamic=True) for _ in lods]
            tris = []
            for i, lod in enumerate(lods):
                parts = []
                for V, idx, tex, alpha in lod:
                    if i == 0:
                        lo, hi = np.minimum(lo, V[:, :3].min(0)), np.maximum(hi, V[:, :3].max(0))
                        tris.append(V[idx, :3].reshape(-1, 3, 3))
                    vb, ib = self.ctx.buffer(V.tobytes()), self.ctx.buffer(idx.tobytes())
                    if water.is_water(tex):
                        parts.append((self._water_vao(vb, ins[i], ib), [], water.CUT))
                        continue
                    vao = self.ctx.vertex_array(self.oprog, [
                        (vb, "3f 3f 2f 2f 2f 2f", "pos", "nrm", "uv0", "uv1", "uv2", "uv3"),
                        (ins[i], "4f 4f 4f 1f 4f 1f/i", "r0", "r1", "r2", "tint", "spot", "sheet")], index_buffer=ib, index_element_size=4)
                    cut = 3 if alpha == ob.LEAF else (2 if not tex[1] else 1) if alpha else 0
                    hole = {3: 0, 2: 0, 1: 1}.get(cut)         # która tekstura materiału ma dziury
                    parts.append((vao, [self._texture(q, budget, (LEAF_REF if cut == 3 else 0.4) if j == hole and q else 0.0)
                                        for j, q in enumerate(tex)], cut))
                    budget[0] -= V.nbytes
                out.append(parts)
            if not tris:
                lo, hi = np.full(3, -0.5), np.full(3, 0.5)
            self._kinds[name] = out, ins, (lo, hi), tris
            self._obj_dirty = True

    def _instances(self) -> None:
        """Dzieli obiekty na bliskie i dalekie i wysyła ich macierze."""
        self._shade_new += self._obj_dirty
        self._obj_dirty, self._obj_eye, self._batches = False, self.eye.copy(), []
        for (pose, kind, names), tint in ((self._obj[:3], self._obj[3]), (self._always, 0.0), (self._extra, 0.0), (self._ghost, 2.0)):
            if not len(pose):
                continue
            ghost, tint = tint is not self._obj[3], np.broadcast_to(np.float32(tint), len(pose))
            d = np.linalg.norm(pose[:, :3] - self.eye, axis=1)
            M = np.concatenate([ob.rotation(*pose[:, 3:6].T), pose[:, :3, None]], 2).reshape(-1, 12)
            I = np.concatenate([M, tint[:, None], np.tile(np.float32([0, 0, 0, 0, -9]), (len(pose), 1))], 1).astype(np.float32)
            L = self._light_spots() if self.baked_on and self._lights is not None and pose is self._obj[0] else None
            order = np.argsort(kind, kind="stable")
            cut = np.searchsorted(kind[order], np.arange(len(names) + 1))
            for k in np.argsort([d[order[a:b]].min() if b > a else 1e9 for a, b in zip(cut[:-1], cut[1:])]):
                ids = order[cut[k]:cut[k + 1]]
                if not len(ids):
                    continue
                if names[k] not in self._kinds:
                    self._request(names[k])
                    continue
                parts, ins, (lo, hi), _ = self._kinds[names[k]]
                r = max(float(np.linalg.norm(hi - lo)) / 2, 0.3)
                near = d[ids] < 45 + r * 7
                if self._all_near:                          # widok z góry: wszystko, prostszym modelem
                    near[:] = not parts[1]
                for i, s in enumerate((ids[near], ids[~near & (self._all_near | (d[ids] < r * 260))])):
                    if L is not None:
                        I[s, 13:] = L[s, i]
                    if len(s) and parts[i]:
                        self._batches.append((parts[i], ins[i], I[s].tobytes(), len(s), r, names[k].lower() in self._crops))

    def _draw_objects(self, mvp: bytes, shadow: bool = False) -> None:
        if self._obj_dirty or self._obj_eye is None or np.abs(self._obj_eye - self.eye).max() > 12:
            self._instances()
        O = self.oprog
        O["mvp"].write(mvp)
        for i in range(3):
            O[f"t{i}"].value = i + 1
        self._light(O, True)
        self._soft(True)
        O["time"].value, O["gust"].value = self._moment(), self._gust()
        for parts, ins, data, n, r, crop in self._batches:
            if shadow and crop:
                continue
            ins.orphan(len(data))
            ins.write(data)
            for vao, tex, cut in parts:
                if cut == water.CUT:                        # see-through, so after everything else
                    continue
                for i, t in enumerate(tex):
                    t.use(i + 1)
                O["cut"].value = cut
                O["girth"].value = r if cut == 3 and self._sways() else 0.0
                self._sway_seen |= cut == 3 and self._sways()
                vao.render(moderngl.TRIANGLES, instances=n)
        self._soft(False)

    def _moment(self) -> float:
        return (time.perf_counter() - self._fx_t0) % 3600.0

    wind, gusts_on = None, False                             # wind: (strength, direction) from the map

    def _gust(self) -> tuple[float, float, float, float]:
        s, a = self.wind or (1.5, 90.0)
        a = np.radians(a)
        return float(np.sin(a)), float(np.cos(a)), min(3.5 + 1.2 * s, 14.0), float(1 - np.exp(-.7 * s)) if self.gusts_on and self._sways() else -1.0

    def _sways(self) -> bool:
        return self.sway_on and not self._all_near

    def sun(self) -> np.ndarray:
        """Kierunek do słońca."""
        s = np.array(self.env["sun_dir"], float)
        return s / max(np.linalg.norm(s), 1e-6)

    def facing(self) -> tuple[float, float]:
        """Dokąd patrzy środek widoku: (strona świata 0-360, wysokość) w stopniach."""
        return self.yaw % 360, self.pitch

    def face(self, azimuth: float, height: float) -> None:
        self.yaw, self.pitch = azimuth, float(np.clip(height, -89.9, 89.0))
        self.update()

    def _sky_texture(self, f):
        """Tekstura nieba albo chmur. Pusty obraz, gdy pliku nie da się wczytać."""
        if f not in self._sky_tex:
            try:
                img = dds.read(f) if f else np.zeros((1, 1, 4), np.uint8)
            except (OSError, ValueError):
                img = np.zeros((1, 1, 4), np.uint8)
            t = self.ctx.texture((img.shape[1], img.shape[0]), 4, np.ascontiguousarray(img).tobytes())
            t.build_mipmaps()
            self._sky_tex[f] = t
        return self._sky_tex[f]

    def _draw_sky(self, axes=None) -> None:
        """axes: (right, up, ahead) of a square picture 90° wide, None: the camera."""
        d = self.env.get("dome")
        if not d:
            return
        used = [d["sky"], *(k[0] for k in d["clouds"])]
        for k in [k for k in self._sky_tex if k and k not in used]:        # przeglądanie listy nie zapycha karty
            self._sky_tex.pop(k).release()
        clouds = (d["clouds"] + [(None, 0.0)] * 2)[:2]
        P, (r, u, f) = self.sprog, axes or self._axes()
        t = 1.0 if axes else self.tan
        for k, v in (("right", r * t * (1.0 if axes else self.width() / max(self.height(), 1))), ("up", u * t), ("ahead", f), ("weight", [k[1] for k in clouds]), ("fade", d["fade"])):
            P[k].value = tuple(map(float, v))
        P["rot"].value = math.radians(d["rot"])
        for i, (n, k) in enumerate((("sky", d["sky"]), ("c1", clouds[0][0]), ("c2", clouds[1][0]))):
            self._sky_texture(k).use(i)
            P[n].value = i
        self.ctx.disable(moderngl.DEPTH_TEST | moderngl.BLEND | moderngl.CULL_FACE)
        self.svao.render(moderngl.TRIANGLES, vertices=3)

    def _light(self, P, objects: bool = False) -> None:
        e = self.env
        sun, sky = (e.get("osun", e["sun"]), e.get("osky", e["sky"])) if objects else (e["sun"], e["sky"])
        for k, v in (("sun_dir", self.sun()), ("sun_col", sun), ("sky_col", sky), ("fog_col", e["fog_color"]), ("lamp_col", e.get("lamp", (0.0, 0.0, 0.0))),
                     ("fog", (*e["fog"], float(e["fog_on"]))), ("eye", self.eye),
                     ("tree_sun", e.get("tree_sun", (1.0, .94, .80))), ("tree_amb", e.get("tree_amb", (.90, .90, .80)))):
            if k in P:
                P[k].value = tuple(map(float, v))
        if "baked" in P:
            on = self.baked_on and self._lights is not None and not self._all_near
            P["baked"].value = int(on and (P in (self.oprog, self._wprog) or self._lights.ground is not None))
            if on:
                a, b, r = self._light_textures()
                a.use(12), b.use(13), r.use(14)
            if "around" in P:
                P["around"].value = int(on and self._lights.around is not None)
        if "shadows" in P:
            P["shadows"].value = int(self._shade_use)
            if self._shade_use:
                if "sun_box" in P:
                    P["sun_box"].value = self._shade[0][4] * 4096, 3000.0, 16.0
                if "near_raw" in P:
                    self._shade[0][0].use(16), self._raw.use(16)
                P["near_sun"].write(self._shade[0][3]), P["far_sun"].write(self._shade[1][3])
                P["shade_texel"].value, P["shade_dir"].value = (self._shade[0][4], self._shade[1][4]), tuple(map(float, self.sun()))
                self._shade[0][0].use(10), self._shade[1][0].use(11)
            if "sky_rays" in P:
                k = self._dome
                P["sky_rays"].value = RAYS * int(self._shade_use and k is not None and k[5] and self.sky_light)
                if P["sky_rays"].value:
                    k[0].use(15)
                    P["sky_box"].write(b"".join(k[3])), P["sky_ray"].write(_dome().tobytes())
                    P["sky_texel"].value = k[4]
        if "dense" in P:
            P["dense"].value = 4.0 if self._all_near else 1.0

    def thumbnail(self, name: str, w: int, h: int):
        """Obrazek modelu albo None, dopóki się wczytuje."""
        from PySide6.QtGui import QImage
        if self._models is None or self.ctx is None:
            return None
        if name not in self._kinds:
            self._request(name)
            self.update()
            return None
        parts, ins, (lo, hi), _ = self._kinds[name]
        self.makeCurrent()
        c, O, eye, env = self.ctx, self.oprog, self.eye, self.env
        old = c.detect_framebuffer(self.defaultFramebufferObject())
        ms, fb = c.simple_framebuffer((w, h), samples=4), c.simple_framebuffer((w, h))
        ms.use()
        c.clear(0.23, 0.26, 0.29, 1.0, 1.0)
        c.enable(moderngl.DEPTH_TEST)
        c.disable(moderngl.CULL_FACE | moderngl.BLEND)
        f = np.array([-0.62, -0.42, 0.66])
        f /= np.linalg.norm(f)
        r = np.cross([0, 1, 0], f)
        r /= np.linalg.norm(r)
        V, mid, R = np.stack([r, np.cross(f, r), f]), (lo + hi) / 2, max(float(np.linalg.norm(hi - lo)) / 2, 0.1)
        q = np.array([[a, b, d] for a in (lo[0], hi[0]) for b in (lo[1], hi[1]) for d in (lo[2], hi[2])]) - mid
        half = np.abs(q @ V.T).max(0)
        s = max(half[0] / (w * 0.46), half[1] / (h * 0.44))
        M = np.eye(4)
        M[0, :3], M[1, :3], M[2, :3] = V[0] / (s * w / 2), V[1] / (s * h / 2), V[2] / (R * 1.1)
        M[:3, 3] = -M[:3, :3] @ mid
        self.eye, self.env = mid, {"fog": (0, 1), "fog_color": (0, 0, 0), "fog_on": False, "sun_dir": (0.75, 0.6, -0.45), "sun": (0.65, 0.63, 0.58), "sky": (0.72, 0.72, 0.72)}
        O["mvp"].write(M.T.astype("f4").tobytes())
        O["girth"].value = 0.0
        self._light(O)
        self.eye, self.env = eye, env
        for i in range(3):
            O[f"t{i}"].value = i + 1
        I = np.array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, -9], np.float32).tobytes()
        ins[0].orphan(len(I))
        ins[0].write(I)
        self._soft(True)
        for vao, tex, cut in parts[0]:
            if cut == water.CUT:
                self._water_picture(M, vao)
                continue
            for i, t in enumerate(tex):
                t.use(i + 1)
            O["cut"].value = cut
            vao.render(moderngl.TRIANGLES, instances=1)
        self._soft(False)
        c.copy_framebuffer(fb, ms)
        data = np.frombuffer(fb.read(components=3, alignment=1), np.uint8).reshape(h, w, 3)[::-1].tobytes()
        ms.release(), fb.release()
        old.use()
        self.doneCurrent()
        return QImage(data, w, h, w * 3, QImage.Format_RGB888).copy()

    def picture(self, parts, w: int, h: int, back=(0.6, 0.66, 0.68), tint=None):
        """Obrazek rośliny z boku. parts: [(wierzchołki (n, 8): pozycja, uv, normalna, tekstura rgba)], tint: kolor ziemi dla trawy."""
        from PySide6.QtGui import QImage
        if self.ctx is None or not parts:
            return None
        self.makeCurrent()
        c, k = self.ctx, 3                                  # trzykrotne powiększenie wygładza brzegi liści
        old = c.detect_framebuffer(self.defaultFramebufferObject())
        if self._pprog is None:
            self._pprog = c.program(vertex_shader="""#version 330
uniform mat4 mvp; in vec3 pos; in vec2 uv; in vec3 nrm; out vec2 t; out vec3 N; void main(){ t = uv; N = nrm; gl_Position = mvp * vec4(pos, 1); }""",
                                    fragment_shader="""#version 330
uniform sampler2D tex; uniform vec3 tint; in vec2 t; in vec3 N; out vec4 frag;
void main(){ vec4 c = texture(tex, t); if (c.a < 0.3) discard;
  frag = vec4(c.rgb * tint * (0.95 + 0.35 * dot(normalize(N + vec3(0, 1e-4, 0)), normalize(vec3(0.6, 0.7, -0.4)))), 1); }""")
        fb = c.framebuffer([c.renderbuffer((w * k, h * k), 3)], c.depth_renderbuffer((w * k, h * k)))
        fb.use()
        c.clear(*back, 1.0, 1.0)
        c.enable(moderngl.DEPTH_TEST)
        c.disable(moderngl.CULL_FACE | moderngl.BLEND)
        f = np.array([-0.42, -0.2, 0.88])
        f /= np.linalg.norm(f)
        r = np.cross([0, 1, 0], f)
        r /= np.linalg.norm(r)
        V = np.stack([r, np.cross(f, r), f])
        q = np.concatenate([p[:, :3] for p, _ in parts]) @ V.T
        lo, hi = q.min(0), q.max(0)
        s = max((hi[0] - lo[0]) / (w * 0.92), (hi[1] - lo[1]) / (h * 0.92), 1e-4)
        M = np.eye(4)
        M[:3, :3] = V / np.array([[s * w / 2], [s * h / 2], [max(hi[2] - lo[2], 0.01) * 0.55]])
        M[:3, 3] = -(lo + hi) / 2 / (s * w / 2, s * h / 2, max(hi[2] - lo[2], 0.01) * 0.55)
        self._pprog["mvp"].write(M.T.astype("f4").tobytes())
        self._pprog["tint"].value, self._pprog["tex"].value = tuple(2 * v for v in tint) if tint else (1.0, 1.0, 1.0), 1
        for v, img in parts:
            vb, t = c.buffer(np.ascontiguousarray(v, np.float32).tobytes()), c.texture((img.shape[1], img.shape[0]), 4, img.tobytes())
            t.build_mipmaps()
            t.use(1)
            vao = c.vertex_array(self._pprog, [(vb, "3f 2f 3f", "pos", "uv", "nrm")])
            vao.render(moderngl.TRIANGLES)
            vao.release(), vb.release(), t.release()
        a = np.frombuffer(fb.read(components=3, alignment=1), np.uint8).reshape(h, k, w, k, 3).mean((1, 3)).round().astype(np.uint8)[::-1]
        for x in (*fb.color_attachments, fb.depth_attachment, fb):
            x.release()
        old.use()
        self.doneCurrent()
        return QImage(np.ascontiguousarray(a).tobytes(), w, h, w * 3, QImage.Format_RGB888).copy()

    def screen(self, pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Punkty świata -> piksele okna i czy są przed kamerą."""
        q = np.c_[pts, np.ones(len(pts))] @ self._mvp().T
        w = np.where(np.abs(q[:, 3]) < 1e-6, 1e-6, q[:, 3])
        return np.stack([(q[:, 0] / w + 1) * self.width() / 2, (1 - q[:, 1] / w) * self.height() / 2], 1), q[:, 3] > 0.5

    def tile_labels(self) -> list[tuple[str, np.ndarray, bool]]:
        """(name, north-western corner and middle on the screen, whether of the surroundings) of the tiles big enough to be named. The names
        are those of the files in Colormaps, Detailmaps and Lightmaps."""
        lv = self.lv
        H, s = lv.half, lv.world / lv.tiles
        T = [(f"tx{c:02d}x{r:02d}", c * s - H, (r + 1) * s - H, s, False) for r in range(lv.tiles) for c in range(lv.tiles)]
        if self.around_on and self.sec:
            T += [(f"tx_s{i}", x * lv.world - H, z * lv.world + H, lv.world, True) for i, (x, z) in enumerate(SEC_COLOR_ORDER)]
        P = np.array([(x + dx * w, z - dz * w) for _, x, z, w, _ in T for dx, dz in ((0, 0), (.5, .5), (1, 0))])
        y = around.ground_at(lv, P[:, 0], P[:, 1]) if around.side(lv) else lv.height_at(P[:, 0], P[:, 1])
        S, ok = self.screen(np.c_[P[:, 0], y, P[:, 1]])
        S, ok = S.reshape(-1, 3, 2), ok.reshape(-1, 3).all(1) if len(ok) else ok
        return [(t[0], q[:2], t[4]) for t, q, on in zip(T, S, ok) if on and min(np.hypot(*(q[2] - q[0])), 2 * np.hypot(*(q[1] - q[0]))) > 80]

    def _ray(self, pos) -> np.ndarray:
        r, u, f = self._axes()
        t = self.tan
        d = f + (2 * pos.x() / self.width() - 1) * t * self.width() / self.height() * r + (1 - 2 * pos.y() / self.height()) * t * u
        return d / np.linalg.norm(d)

    def pick_object(self, pos) -> int | None:
        """Obiekt pod kursorem."""
        q = self.hit(pos)
        return q[0] if q else None

    def hit(self, pos, data=None):
        """(numer, punkt, normalna) obiektu pod kursorem: najpierw pudełka, potem trójkąty modelu."""
        pose, kind, names = (data or self._obj)[:3]
        if not len(pose) or not self.objects_on:
            return None
        d, box = self._ray(pos), np.zeros((len(names), 2, 3))
        for k, n in enumerate(names):
            if n in self._kinds:
                box[k] = self._kinds[n][2]
        R = ob.rotation(*pose[:, 3:6].T)
        o = np.einsum("nji,nj->ni", R, self.eye - pose[:, :3])
        e = np.einsum("nji,j->ni", R, d)
        e = np.where(np.abs(e) < 1e-9, 1e-9, e)
        a, b = (box[kind, 0] - 0.05 - o) / e, (box[kind, 1] + 0.05 - o) / e
        t0, t1 = np.minimum(a, b).max(1), np.maximum(a, b).min(1)
        hit = np.flatnonzero((t1 > np.maximum(t0, 0)) & (box[kind, 1] > box[kind, 0]).any(1))
        g = self.pick(pos)
        far = np.linalg.norm(np.array([g[0], float(self.lv.height_at(*g)), g[1]]) - self.eye) + 0.6 if g else 1e9
        best, at, side = None, far, np.array([0.0, 1.0, 0.0])
        for i in hit[np.argsort(t0[hit])][:60]:
            if t0[i] > at:
                break
            tris = self._kinds[names[kind[i]]][3]
            if not tris:
                t, n = max(t0[i], 0), -d
            else:
                T = np.concatenate(tris)
                e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
                h = np.cross(e[i], e2)
                det = (e1 * h).sum(1)
                det = np.where(np.abs(det) < 1e-12, 1e-12, det)
                s = o[i] - T[:, 0]
                u = (s * h).sum(1) / det
                q = np.cross(s, e1)
                v = (q @ e[i]) / det
                w = (e2 * q).sum(1) / det
                ok = (u >= 0) & (v >= 0) & (u + v <= 1) & (w > 0)
                if not ok.any():
                    continue
                k = np.flatnonzero(ok)[w[ok].argmin()]
                t, n = w[k], R[i] @ np.cross(e1[k], e2[k])
            if t < at:
                best, at, side = int(i), t, n
        if best is None:
            return None
        side = side / max(np.linalg.norm(side), 1e-9)
        return best, self.eye + d * at, -side if side @ d > 0 else side

    # ---- dane ----
    def set_level(self, lv: Level | None) -> None:
        self.stop_walk()
        self.lv, self._reload = lv, True
        self._pending.clear()
        self.lines, self.marks, self._road_data, self.labels, self.band = [], [], {}, [], None
        self._tree_data, self.growth, self._growth_dirty = {}, None, True
        self.set_lights(None)
        self.water_changed()
        if lv:
            y = float(lv.height.max())
            self.eye = np.array([0.0, y + lv.world * 0.35, -lv.world * 0.6])
            self.yaw, self.pitch = 0.0, -32.0
        self.update()

    def set_crops(self, crops: dict, textures: dict[str, np.ndarray]) -> None:
        self._crops = {k: (c, textures.get(k)) for k, c in crops.items()}

    def set_clumps(self, data: dict[str, np.ndarray]) -> None:
        """data: nazwa uprawy -> (n, 4): x, z, obrót, zaznaczenie."""
        self._clump_data = data
        self._clumps_dirty = True
        self.update()

    _clumps_dirty = False

    def set_details(self, images: list[np.ndarray] | None, tiling=(), side=()) -> None:
        """Sześć tekstur detalu (512, 512, 3), ich powtórzenia na kafel i rzutowanie z boków."""
        self._details = (images, [float(v) for v in tiling], [tuple(map(float, v)) for v in side])
        self._details_dirty = images is not None
        self.update()

    _details_dirty = False

    def set_layer_colors(self, a) -> None:
        self.layer_colors = np.array(a, np.float32)
        if self.lv is not None:
            n = self.lv.color.shape[0]
            self.invalidate("weights", 0, n, 0, n)
        self.update()

    def _far_colors(self) -> list[tuple]:
        """The surroundings know only the type of ground, so each type has the colour of the first layer that leaves it there."""
        kinds = [int(k) if k in (1, 2) else 0 for k in self.low_types]
        return [tuple(float(v) / 255 for v in (self.layer_colors[kinds.index(k)] if k in kinds else (64, 69, 77))) for k in range(3)]

    def set_low(self, img: np.ndarray | None, tiling=((2.0, 2.0), 16.0)) -> None:
        """Low detail texture (n, n, 3) and its repeats on a terrain tile: on slopes, on flat ground."""
        self._low, self._low_dirty = (img, (*map(float, tiling[0]), float(tiling[1]))), True
        self.update()

    def set_roads(self, data: dict[str, tuple]) -> None:
        """data: nazwa -> (szablon, priorytet, trójkąty z roads.preview, zaznaczenie)."""
        self._road_data = data
        self.update()

    growth: np.ndarray | None = None          # mapa materiałów roślin do pokazania na terenie
    palette = np.zeros((16, 3), np.float32)
    _growth_dirty = False

    def set_growth(self, a: np.ndarray | None) -> None:
        self.growth, self._growth_dirty = a, True
        self.update()

    def set_trees(self, data: dict[str, np.ndarray], loader) -> None:
        """data: model -> (n, 4): x, z, obrót, 0. loader: model -> [(wierzchołki, tekstura)]."""
        self._tree_data, self._tree_loader, self._tree_eye = data, loader, None
        self._shade_new += 1
        self.update()

    _tree_data: dict[str, np.ndarray] = {}
    _tree_eye, _tree_range = None, 700.0

    def _draw_trees(self) -> None:
        if not self._tree_data:
            return
        move = self._tree_eye is None or np.abs(self._tree_eye - self.eye).max() > 12
        if move:
            self._tree_eye = self.eye.copy()
        D = {}
        if move:                                           # z bliska dokładny model, dalej najprostszy
            D = {name: np.hypot(np.hypot(d[:, 0] - self.eye[0], d[:, 1] - self.eye[2]), max(self._above(), 0)) for name, d in self._tree_data.items()}
        for name, d in self._tree_data.items():
            for near in (False, True):
                k = name, near
                if near and (self._all_near or k not in self._trees and not (move and (D[name] < TREE_NEAR).any())):
                    continue
                fresh = k not in self._trees
                if fresh:
                    parts, ins = [], self.ctx.buffer(reserve=16, dynamic=True)
                    for v, img in self._tree_loader(name, near):
                        t = self._holed(img, LEAF_REF)
                        vb = self.ctx.buffer(np.ascontiguousarray(v, np.float32).tobytes())
                        wide = float(np.linalg.norm(np.ptp(v[:, :3], 0))) / 2 if (img[..., 3] < 250).any() else 0.0      # a trunk does not move
                        parts.append((self.ctx.vertex_array(self.cprog, [(vb, "3f 2f 3f", "pos", "uv", "nrm"), (ins, "4f/i", "inst")]), t, wide))
                    self._trees[k] = [parts, ins, 0]
                    self._shade_new += 1
                parts, ins, count = tr = self._trees[k]
                if move or fresh:
                    r = D[name] if move else np.hypot(d[:, 0] - self.eye[0], d[:, 1] - self.eye[2])
                    q = d[r < TREE_NEAR] if near else d[(r < self._tree_range) & (self._all_near | (r >= TREE_NEAR))]
                    tr[2] = count = len(q)
                    if count:
                        b = np.ascontiguousarray(q, np.float32).tobytes()
                        ins.orphan(len(b))
                        ins.write(b)
                if count:
                    for vao, t, wide in parts:
                        t.use(1)
                        moves = (self.sway_trees or self.gusts_on) and self._sways()
                        self.cprog["girth"].value = wide if moves else 0.0
                        self._sway_seen |= moves
                        vao.render(moderngl.TRIANGLES, instances=count)

    def _above(self) -> float:
        return float(self.eye[1]) - float(self.lv.height_at(self.eye[0], self.eye[2]))

    # ---- trawa
    grass_source, grass_on = None, True                    # grass_source: kamera -> (promień, [(typ, kępy)]) i zasoby
    _grass_range = 0.0

    def set_grass(self, source) -> None:
        """source: obiekt z place(kamera), mesh(typ) i image(nazwa) albo None. Nowe źródło czyści siatki na karcie."""
        self.grass_source, self._grass_eye, self._grass_new = source, None, True
        self.update()

    def grass_changed(self) -> None:
        self._grass_eye = None
        self.update()

    _grass_new = _grass_moves = False

    def _draw_grass(self, mvp: bytes) -> None:
        if self._grass_new:
            for vao, ins, t, _ in self._grass.values():
                vao.release(), ins.release(), t.release()
            self._grass, self._grass_new = {}, False
        if self.grass_source is None or not self.grass_on or self._all_near:
            return
        c = self.ctx
        if self._grass_eye is None or np.abs(self._grass_eye - self.eye).max() > 8:
            self._grass_eye = self.eye.copy()
            self._grass_range, items = self.grass_source.place(self.eye)
            by: dict = {}
            for d, rows in items:
                k = d.get("Mesh", "").lower(), d.get("Texture", "").lower(), d.get("CrossSize", "")
                by.setdefault(k, (d, []))[1].append(rows)
            self._grass_moves = any(float(r[:, 6].max()) > 0 for _, r in items)
            for g in self._grass.values():
                g[3] = 0
            for k, (d, rows) in by.items():
                if k not in self._grass:
                    v = np.asarray(self.grass_source.mesh(d), np.float32)
                    y = v[:, 1] - v[:, 1].min()
                    vb = c.buffer(np.ascontiguousarray(np.column_stack([v, y / max(float(y.max()), 1e-6)]), np.float32).tobytes())
                    ins, t = c.buffer(reserve=28, dynamic=True), self._holed(self.grass_source.image(d.get("Texture") or d.get("Mesh", "")), LEAF_REF)
                    t.repeat_x = t.repeat_y = False
                    self._grass[k] = [c.vertex_array(self.gprog, [(vb, "3f 2f 1f", "pos", "uv", "bend"), (ins, "4f 3f/i", "inst", "more")]), ins, t, 0]
                b = np.ascontiguousarray(np.concatenate(rows), np.float32)
                self._grass[k][1].orphan(b.nbytes)
                self._grass[k][1].write(b.tobytes())
                self._grass[k][3] = len(b)
        if not any(g[3] for g in self._grass.values()):
            return
        G = self.gprog
        G["mvp"].write(mvp)
        self._light(G)
        G["hmap"].value, G["tex"].value, G["cmap"].value = 0, 1, 2
        G["half_size"].value, G["range"].value = self.lv.half, max(self._grass_range - 8, 1.0)
        sway = max(self.grass_source.sway, 0.0) if self._sways() and self._grass_moves else 0.0
        G["time"].value, G["sway"].value, G["gust"].value = self._moment(), sway, self._gust()
        self._sway_seen |= sway > 0
        self.tex["color"].use(2)
        self._soft(True)
        for vao, _, t, n in self._grass.values():
            if n:
                t.use(1)
                vao.render(moderngl.TRIANGLES, instances=n)
        self._soft(False)

    def invalidate(self, name: str, r0: int, r1: int, c0: int, c1: int) -> None:
        p = self._pending.get(name)
        self._pending[name] = [r0, r1, c0, c1] if p is None else [
            min(p[0], r0), max(p[1], r1), min(p[2], c0), max(p[3], c1)]
        self.update()

    def invalidate_all(self) -> None:
        self._reload = True
        self.update()

    # ---- OpenGL ----
    def initializeGL(self) -> None:
        self.ctx = c = moderngl.create_context(require=330)
        self.prog = c.program(vertex_shader=_VS, fragment_shader=_FS)
        self.vprog, self._over_tex = c.program(vertex_shader=_VS, fragment_shader=_OVERLAY), {}
        self.cprog = c.program(vertex_shader=_CVS, fragment_shader=_CFS)
        self.lprog = c.program(vertex_shader=_LVS, fragment_shader=_LFS)
        self.oprog = c.program(vertex_shader=_OVS, fragment_shader=_OFS)
        self.sprog = c.program(vertex_shader=_SVS, fragment_shader=_SFS)
        self._water_start(_SHADE)
        self.svao, self._sky_tex, self._shade, self._dome, self._light_tex = c.vertex_array(self.sprog, []), {}, [], None, None
        self._blank = c.depth_texture((1, 1))
        self._blank.compare_func = "<="
        self._raw = c.sampler(filter=(moderngl.NEAREST, moderngl.NEAREST), compare_func="", repeat_x=False, repeat_y=False)
        self._kinds, self._otex, self._obj_dirty = {}, {}, True
        self.rprog = c.program(vertex_shader=_RVS, fragment_shader=_RFS)
        self.gprog = c.program(vertex_shader=_GVS, fragment_shader=_GFS)
        self.pprog = c.program(vertex_shader=_PVS, fragment_shader=_PFS)
        self._fx_buf, self._fx_tex, self._fx_names, self._fx_dirty = c.buffer(reserve=68 * 4096, dynamic=True), None, [], True
        self._fx_vao = c.vertex_array(self.pprog, [(self._fx_buf, effects.FORMAT, *({"mix": "mix_", "flat": "flat_"}.get(n, n) for n in effects.NAMES))])
        for P in (self.prog, self.cprog, self.oprog, self.rprog, self.gprog):          # two kinds of samplers must not share a place
            for k, v in (("near_map", 10), ("far_map", 11), ("sky_map", 15), ("near_raw", 16)):
                if k in P:
                    P[k].value = v
        self.prog["amap"].value = 14
        self.prog["bmap"].value = self.rprog["bmap"].value = self.gprog["bmap"].value = 12
        self.oprog["sheets"].value = 13
        self.prog["dmap"].value = 5
        self._grass, self._grass_eye = {}, None
        self.dtex = self.gtex = self.ltex = None
        self._trees = {}
        g = np.arange(129 * 129, dtype=np.uint32).reshape(129, 129)
        a, b, d, e = g[:-1, :-1], g[:-1, 1:], g[1:, :-1], g[1:, 1:]
        ib = c.buffer(np.stack([a, d, b, b, d, e], -1).tobytes())
        self._patch_index, self._patches, self._nine = ib, {}, [None, {}]
        self.lbuf = c.buffer(reserve=12 * 4096, dynamic=True)
        self.lvao = c.vertex_array(self.lprog, [(self.lbuf, "3f", "pos")])
        self.tex, self.sec = {}, []
        self._reload = True

    def _layer_rgb(self, r0, r1, c0, c1) -> np.ndarray:
        w = self.lv.weights[r0:r1:4, c0:c1:4].astype(np.float32) / 255
        return np.ascontiguousarray((w @ self.layer_colors).astype(np.uint8))

    def _upload_all(self) -> None:
        c, lv = self.ctx, self.lv
        for t in [*self.tex.values(), *(x for s in self.sec for x in s[:3])]:
            t.release()
        self.tex, self.sec = {}, []
        n, k = lv.n, lv.color.shape[0]
        self._range = float(lv.height.min()), float(lv.height.max())
        self._far_low = min((float(a.min()) for a in lv.secondary.values()), default=self._range[0])

        def height(a):
            t = c.texture((a.shape[1], a.shape[0]), 1, np.ascontiguousarray(a, np.float32).tobytes(), dtype="f4", alignment=4)
            t.filter, t.repeat_x, t.repeat_y = (moderngl.LINEAR, moderngl.LINEAR), False, False
            return t

        def rgb(a):
            t = c.texture((a.shape[1], a.shape[0]), 3, np.ascontiguousarray(a).tobytes(), alignment=1)
            t.build_mipmaps()
            t.filter, t.repeat_x, t.repeat_y = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR), False, False
            t.anisotropy = 8.0
            return t

        self.tex = {"height": height(lv.height), "color": rgb(lv.color), "layers": rgb(self._layer_rgb(0, k, 0, k))}
        for i, name in enumerate(("w1", "w2")):
            t = c.texture((k, k), 3, np.ascontiguousarray(lv.weights[..., i * 3:i * 3 + 3]).tobytes(), alignment=1)
            t.filter, t.repeat_x, t.repeat_y = (moderngl.LINEAR, moderngl.LINEAR), False, False
            self.tex[name] = t
        mean = lv.color[::16, ::16].reshape(-1, 3).mean(0).astype(np.uint8)
        for key, pos in SECONDARY.items():
            a = lv.secondary.get(key)
            if a is None or (a.shape[0] - 1) % 128:
                continue
            box = np.s_[(pos[1] + 1) * 512:(pos[1] + 2) * 512, (pos[0] + 1) * 512:(pos[0] + 2) * 512]
            self.sec.append((height(a), *(rgb(q[box] if q is not None else np.tile(mean, (2, 2, 1))) for q in (lv.sec_color, lv.sec_low)), pos, a.shape[0] - 1))
        self._pending.clear()
        self._reload = False
        self._shade_new += 1

    def _upload_pending(self) -> None:
        self._shade_new += any(k.endswith("height") for k in self._pending)
        for name, (r0, r1, c0, c1) in self._pending.items():
            if name in ("over", "under"):
                self._growth_dirty = True
            if name == "under":
                self._grass_eye = None
            if name.startswith("sec_"):
                self._upload_far(name, r0, r1, c0, c1)
            elif name == "height":
                a = np.ascontiguousarray(self.lv.height[r0:r1, c0:c1])
                if a.size:                              # looking through 16 million points for every picture would take too long
                    self._range = min(self._range[0], float(a.min())), max(self._range[1], float(a.max()))
                self.tex["height"].write(a.tobytes(), viewport=(c0, r0, c1 - c0, r1 - r0), alignment=4)
            elif name == "color":
                a = np.ascontiguousarray(self.lv.color[r0:r1, c0:c1])
                self.tex["color"].write(a.tobytes(), viewport=(c0, r0, c1 - c0, r1 - r0), alignment=1)
                self.tex["color"].build_mipmaps()
            elif name == "weights":
                r0, c0 = r0 // 4 * 4, c0 // 4 * 4
                a = self._layer_rgb(r0, r1, c0, c1)
                self.tex["layers"].write(a.tobytes(), viewport=(c0 // 4, r0 // 4, a.shape[1], a.shape[0]), alignment=1)
                self.tex["layers"].build_mipmaps()
                for i, t in enumerate(("w1", "w2")):
                    a = np.ascontiguousarray(self.lv.weights[r0:r1, c0:c1, i * 3:i * 3 + 3])
                    self.tex[t].write(a.tobytes(), viewport=(c0, r0, c1 - c0, r1 - r0), alignment=1)
        self._pending.clear()

    def _upload_far(self, name: str, r0: int, r1: int, c0: int, c1: int) -> None:
        """Changed tiles of the surroundings."""
        for tex in self.sec:
            (x, z), k = tex[3], tex[4] if name == "sec_height" else 512
            r, c = (z + 1) * k, (x + 1) * k
            n = k + (name == "sec_height")
            if r0 < r + n and r1 > r and c0 < c + n and c1 > c:
                t = tex[("sec_height", "sec_color", "sec_low").index(name)]
                if name == "sec_height":
                    i0, i1, j0, j1 = max(r0, r), min(r1, r + n), max(c0, c), min(c1, c + n)
                    a = np.ascontiguousarray(self.lv.sec_height[i0:i1, j0:j1])
                    self._far_low = min(self._far_low, float(a.min()))
                    t.write(a.tobytes(), viewport=(j0 - c, i0 - r, j1 - j0, i1 - i0), alignment=4)
                    continue
                t.write(np.ascontiguousarray(getattr(self.lv, name)[r:r + n, c:c + n]).tobytes(), alignment=1)
                t.build_mipmaps()

    def _upload_low(self) -> None:
        if self.ltex:
            self.ltex.release()
        self.ltex, self._low_dirty = None, False
        if self._low[0] is not None:
            a = np.ascontiguousarray(self._low[0])
            self.ltex = t = self.ctx.texture((a.shape[1], a.shape[0]), 3, a.tobytes(), alignment=1)
            t.build_mipmaps()
            t.filter, t.anisotropy = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR), 8.0

    def _upload_clumps(self) -> None:
        for name, d in self._clump_data.items():
            if name not in self._crops:
                continue
            if name not in self._clumps:
                crop, img = self._crops[name]
                m, lod = crop.mesh, crop.mesh.geoms[0][0]
                v = m.vertices
                p, uv = m.offset(0), m.offset(5)
                vb = self.ctx.buffer(np.concatenate([v[:, p:p + 3], v[:, uv:uv + 2]], 1).astype("f4").tobytes())
                idx = np.concatenate([m.indices[t.istart:t.istart + t.inum].astype(np.uint32) + t.vstart
                                      for t in lod.materials])
                if img is None:
                    img = np.full((4, 4, 4), (200, 180, 80, 255), np.uint8)
                tex = self.ctx.texture((img.shape[1], img.shape[0]), 4, img.tobytes())
                tex.build_mipmaps()
                ins = self.ctx.buffer(reserve=16, dynamic=True)
                vao = self.ctx.vertex_array(self.cprog, [(vb, "3f 2f", "pos", "uv"), (ins, "4f/i", "inst")],
                                            index_buffer=self.ctx.buffer(idx.tobytes()), index_element_size=4)
                self._clumps[name] = (vao, ins, tex, float(v[:, p + 1].max()))
            ins = self._clumps[name][1]
            b = np.ascontiguousarray(d, np.float32).tobytes()
            if b:
                ins.orphan(len(b))
                ins.write(b)
        self._clumps_dirty = False
        self._shade_new += 1

    def _upload_details(self) -> None:
        a = np.ascontiguousarray(np.stack(self._details[0]))
        if self.dtex:
            self.dtex.release()
        self.dtex = t = self.ctx.texture_array((a.shape[2], a.shape[1], len(a)), 3, a.tobytes(), alignment=1)
        t.build_mipmaps()
        t.filter, t.anisotropy = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR), 8.0
        self._details_dirty = False

    def _upload_roads(self) -> None:
        for k in [k for k in self._roads if k not in self._road_data]:
            for o in self._roads.pop(k)[:2]:
                o.release()
        for k, (_, _, tri, _) in self._road_data.items():
            old = self._roads.get(k)
            if old and old[2] is tri:
                continue
            if old:
                old[0].release(), old[1].release()
                del self._roads[k]
            if len(tri):
                V = tri if tri.shape[1] == 8 else np.column_stack([tri, np.full(len(tri), -1e4)])      # the height comes from the terrain
                b = self.ctx.buffer(np.ascontiguousarray(V, np.float32).tobytes())
                vao = self.ctx.vertex_array(self.rprog, [(b, "2f 4f 1f 1f", "pos", "uv", "alpha", "high")])
                self._roads[k] = (vao, b, tri)

    def drop_roads(self) -> None:
        """Road textures will be read again."""
        self._road_tex.clear()
        self.update()

    def _road_textures(self, tpl: str):
        if tpl not in self._road_tex:
            a, b, blend = self.road_loader(tpl) if self.road_loader else (None, None, 1.0)
            out = []
            for img, clamp in ((a, True), (b, False)):
                if img is None:
                    img = np.full((4, 4, 4), (150, 140, 125, 255), np.uint8)
                t = self.ctx.texture((img.shape[1], img.shape[0]), 4, np.ascontiguousarray(img).tobytes())
                t.build_mipmaps()
                t.repeat_x, t.anisotropy = not clamp, 8.0
                out.append(t)
            self._road_tex[tpl] = (*out, blend)
        return self._road_tex[tpl]

    def _axes(self):
        y, p = math.radians(self.yaw), math.radians(self.pitch)
        f = np.array([math.sin(y) * math.cos(p), math.sin(p), math.cos(y) * math.cos(p)])
        r = np.array([math.cos(y), 0.0, -math.sin(y)])
        return r, np.cross(f, r), f          # układ lewoskrętny jak w BF2

    @property
    def tan(self) -> float:
        """Half of the height of the view one metre ahead."""
        return math.tan(math.radians(self.walk_fov if self.soldier else self.fov) / 2)

    def set_fov(self, fly: float, walk: float) -> None:
        self.fov, self.walk_fov = (float(np.clip(v, *FOV_RANGE)) for v in (fly, walk))
        self.update()

    def _joined(self) -> bool:
        """Whether the surroundings have the grid of the map, so that all nine tiles are divided together, without cracks between them."""
        return self.around_on and len(self.sec) == 8 and all(s[4] == self.lv.n - 1 for s in self.sec) and self.lv.n > 257

    def _tile(self, x: int, z: int) -> None:
        """One of the nine tiles, its height map in use."""
        n, low = self.lv.n - 1, max(self.lv.low_n - 1, 0)
        key = (n, low, *(round(v / 8) for v in self.eye))
        if self._nine[0] != key:
            y = float(self.lv.height_at(self.eye[0], self.eye[2]))
            a = patches(n, low, (self.eye + [3 * self.lv.half, -y, 3 * self.lv.half]) / self.lv.scale, min(16, n // 128))
            at = a[:, 1] // n * 3 + a[:, 0] // n
            a[:, :2] %= n
            for i in range(9):
                p = self._nine[1].get(i)
                if p is None:
                    buf = self.ctx.buffer(reserve=32, dynamic=True)
                    p = self._nine[1][i] = [self._patch_arrays(buf), buf, 0]
                q = a[at == i]
                p[1].orphan(max(q.nbytes, 32))
                p[1].write(q.tobytes())
                p[2] = len(q)
            self._nine[0] = key
        both, _, count = self._nine[1][z * 3 + x + 4]
        both[self._laying].render(moderngl.TRIANGLES, instances=count)

    def _ground(self, n: int, low: int = 0) -> None:
        """Draws n x n cells of the height map in use. low: side of the coarsest grid, for a map too fine to be drawn whole."""
        key = (n, low, *(round(v / 8) for v in self.eye)) if low else (n, 0)
        p = self._patches.get(low > 0 and "fine" or n)
        if p is None:
            buf = self.ctx.buffer(reserve=32 * max((n // 128) ** 2, 1), dynamic=True)
            p = self._patches[low > 0 and "fine" or n] = [self._patch_arrays(buf), buf, None, 0]
        if p[2] != key:
            y = float(self.lv.height_at(self.eye[0], self.eye[2])) if low else 0.0
            a = patches(n, low, (self.eye + [self.lv.half, -y, self.lv.half]) / self.lv.scale if low else None)
            p[1].orphan(max(a.nbytes, 32))
            p[1].write(a.tobytes())
            p[2:] = key, len(a)
        p[0][self._laying].render(moderngl.TRIANGLES, instances=p[3])

    def _patch_arrays(self, buf) -> tuple:
        """The same patches for the terrain and for the pictures laid over it."""
        return tuple(self.ctx.vertex_array(P, [(buf, "4i 4i/i", "node", "side")], index_buffer=self._patch_index, index_element_size=4) for P in (self.prog, self.vprog))

    def set_overlays(self, pictures: list) -> None:
        """pictures: (image, first row at the top, its overlays.Overlay). The later ones lie on top."""
        self._overlays = pictures
        self.update()

    def _draw_overlays(self, mvp: bytes, one: bool) -> None:
        c, P, lv = self.ctx, self.vprog, self.lv
        for k in [k for k in self._over_tex if k not in {id(a) for a, _ in self._overlays}]:
            self._over_tex.pop(k)[0].release()
        P["mvp"].write(mvp)
        P["hmap"].value, P["pic"].value, P["half_size"].value, P["eye"].value = 0, 1, lv.half, tuple(map(float, self.eye))
        e = self.env
        P["fog"].value = (*map(float, e["fog"]), float(e["fog_on"]))
        c.enable(moderngl.BLEND)
        c.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        c.depth_func, c.polygon_offset = "<=", (-1.0, -2.0)
        fbo = c.fbo
        fbo.depth_mask, self._laying = False, 1
        try:
            for a, o in self._overlays:
                if id(a) not in self._over_tex:
                    t = c.texture((a.shape[1], a.shape[0]), a.shape[2], np.ascontiguousarray(a[::-1]).tobytes(), alignment=1)
                    t.build_mipmaps()
                    t.filter, t.anisotropy, t.repeat_x, t.repeat_y = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR), 8.0, False, False
                    self._over_tex[id(a)] = t, a                # the picture is kept, so that its number is not given to another one
                self._over_tex[id(a)][0].use(1)
                right, up = o.axes()
                P["mid"].value, P["size"].value, P["strength"].value = (o.x, o.z), (max(o.width, .1), max(o.height, .1)), o.strength
                P["right"].value, P["up"].value = tuple(map(float, right)), tuple(map(float, up))
                self.tex["height"].use(0)
                P["step_m"].value, P["origin"].value, P["drop"].value = lv.scale, (0.0, 0.0), 0.0
                self._tile(0, 0) if one else self._ground(lv.n - 1, max(lv.low_n - 1, 0))
                P["drop"].value = 0.0 if one else 0.3
                for h, _, _, (x, z), k in self.sec if self.around_on else ():
                    h.use(0)
                    P["origin"].value, P["step_m"].value = (x * lv.world, z * lv.world), lv.world / k
                    self._tile(x, z) if one else self._ground(k)
        finally:
            fbo.depth_mask, self._laying = True, 0
            c.polygon_offset, c.depth_func = (0.0, 0.0), "<"
            c.disable(moderngl.BLEND)

    def _mvp(self) -> np.ndarray:
        r, u, f = self._axes()
        v = np.eye(4)
        v[0, :3], v[1, :3], v[2, :3] = r, u, -f
        v[:3, 3] = -v[:3, :3] @ self.eye
        up = self.eye[1] - float(self.lv.height_at(self.eye[0], self.eye[2])) if self.lv else 100.0
        near, far, t = min(max(abs(up) / 15, 0.08), 1.0), 30000.0, 1 / self.tan
        p = np.zeros((4, 4))
        p[0, 0], p[1, 1] = t * self.height() / max(self.width(), 1), t
        p[2, 2], p[2, 3], p[3, 2] = (far + near) / (near - far), 2 * far * near / (near - far), -1
        return p @ v

    def paintGL(self) -> None:
        c = self.ctx
        fbo = c.detect_framebuffer(self.defaultFramebufferObject())
        fbo.use()
        c.clear(*map(float, self.env["fog_color"]), 1.0, 1.0)
        self.overlay.update()
        lv = self.lv
        if lv is None:
            return
        if self._reload:
            self._upload_all()
        if self._pending:
            self._upload_pending()
        if self._clumps_dirty:
            self._upload_clumps()
        if self._details_dirty:
            self._upload_details()
        self._upload_roads()
        self._shade_use = self._shadows()
        if self._shade_use and self.sky_light:
            self._shade_use = False                        # the pictures must not read themselves
            self._open_sky()
            self._shade_use = True
        fbo.use()
        self._draw_sky()
        self._scene(self._mvp())
        self._shade_use = False
        self.lprog["fog"].value = 0.0, 1.0, 0.0            # linii i znaczników mgła nie zasłania
        c.disable(moderngl.DEPTH_TEST)
        for pts, col, loop in self.lines:
            self._draw(pts, col, moderngl.LINE_LOOP if loop else moderngl.LINE_STRIP)
        for pts, col, size in self.marks:
            for s, k in ((size + 4, (0, 0, 0, 1)), (size, col)):
                c.point_size = s
                self._draw(pts, k, moderngl.POINTS)
        fbo.color_mask = False, False, False, True         # okno ma być nieprzezroczyste, bo inaczej liście jaśnieją
        fbo.clear(0.0, 0.0, 0.0, 1.0)
        fbo.color_mask = True, True, True, True
        fbo.use()

    def _shadows(self) -> bool:
        """Draws what the sun sees, but only after a change or a longer move. False when there are no shadows to show."""
        s = self.sun()
        if not self.shadows_on or s[1] < 0.03:
            return False
        c, lv = self.ctx, self.lv
        if not self._shade:
            for _ in range(2):
                t = c.depth_texture((4096, 4096))
                t.compare_func, t.repeat_x, t.repeat_y, t.filter = "<=", False, False, (moderngl.LINEAR, moderngl.LINEAR)
                self._shade.append([t, c.framebuffer(depth_attachment=t), None, b"", 0.0])
        if self.objects_on and (self._obj_dirty or self._obj_eye is None or np.abs(self._obj_eye - self.eye).max() > 12):
            self._instances()
        r = np.cross([0.0, 1.0, 0.0], s) if s[1] < 0.999 else np.array([1.0, 0.0, 0.0])
        r /= np.linalg.norm(r)
        u, up, f = np.cross(s, r), max(self._above(), 0.0), self._axes()[2]
        for k, (size, deep) in enumerate(((60 + up * 1.2, 1500.0), (700 + up * 1.5, 6000.0))):
            H = self._shade[k]
            size = 60 * 1.5 ** math.ceil(math.log(size / 60) / math.log(1.5))              # steps, so that climbing does not redraw all the time
            x, z = (round((self.eye[i] + f[i] * size * 0.5) / size * 4) * size / 4 for i in (0, 2))
            key = x, z, size, tuple(s), self._shade_new, self.objects_on
            if H[2] == key:
                continue
            q, px = np.array([x, float(lv.height_at(x, z)), z]), 2 * size / H[0].width
            M = np.eye(4)
            M[0, :3], M[1, :3], M[2, :3] = r / size, u / size, -s / deep
            M[:2, 3] = [-round(float(a @ q) / px) * px / size for a in (r, u)]              # whole pixels: edges do not swim
            M[2, 3] = float(s @ q) / deep
            H[2:] = [key, M.T.astype("f4").tobytes(), px]
            H[1].use()
            H[1].clear(depth=1.0)
            self._cast(H[3])
        return True

    def _open_sky(self) -> None:
        """Pictures of depth from many directions of the sky, all in one texture. After a move or a change one is drawn anew in every frame."""
        c, lv = self.ctx, self.lv
        if self._dome is None:
            t = c.depth_texture((8 * CELL, 4 * CELL))
            t.compare_func, t.repeat_x, t.repeat_y, t.filter = "<=", False, False, (moderngl.LINEAR, moderngl.LINEAR)
            self._dome = [t, c.framebuffer(depth_attachment=t), [None] * 2 * RAYS, [b""] * 2 * RAYS, (0.0, 0.0), False]
        k, up, f = self._dome, max(self._above(), 0.0), self._axes()[2]
        px, left = [], 0
        for wide, (size, deep) in enumerate(((70 + up * 0.8, 1500.0), (600 + up * 1.5, 6000.0))):
            size = 70 * 1.5 ** math.ceil(math.log(size / 70) / math.log(1.5))
            x, z = (round((self.eye[i] + f[i] * size * 0.4) / size * 3) * size / 3 for i in (0, 2))
            key = x, z, size, self._shade_new, self.objects_on
            px.append(2 * size / CELL)
            old = [i for i in range(wide * RAYS, (wide + 1) * RAYS) if k[2][i] != key]
            for i in old[:int(not left)]:
                s, q = _dome()[i % RAYS, :3].astype(float), np.array([x, float(lv.height_at(x, z)), z])
                r = np.cross([0.0, 1.0, 0.0], s) if s[1] < 0.999 else np.array([1.0, 0.0, 0.0])
                r /= np.linalg.norm(r)
                M = np.eye(4)
                M[:3, :3] = r / size, np.cross(s, r) / size, -s / deep
                M[:3, 3] = -M[:3, :3] @ q
                k[2][i], k[3][i] = key, M.T.astype("f4").tobytes()
                at = i % 8 * CELL, i // 8 * CELL, CELL, CELL
                k[1].viewport = at
                k[1].use()
                k[1].clear(depth=1.0, viewport=at)
                self._cast(k[3][i])
            left += len(old)
        k[4], left = tuple(px), left - (left > 0)
        self.sky_left = left
        k[5] |= not left                                   # not shown before there is a picture from every side
        if left:
            QTimer.singleShot(8, self.update)

    def _cast(self, mvp: bytes) -> None:
        """Everything that throws a shadow, seen with the given matrix. The colour goes nowhere. Crops throw none: fields are not baked
        into lightmaps either, because Fields.con stands in the game part of Init.con."""
        c, lv, P, C = self.ctx, self.lv, self.prog, self.cprog
        c.enable(moderngl.DEPTH_TEST)
        c.disable(moderngl.CULL_FACE | moderngl.BLEND)
        c.polygon_offset = 1.5, 4.0
        for i in (10, 11, 15, 16):                         # a picture must not be read while it is drawn: some drivers stop working for good
            self._blank.use(i)
        sway, self.sway_on = self.sway_on, False
        self._light(P)
        P["mvp"].write(mvp)
        P["hmap"].value, P["half_size"].value = 0, lv.half
        self.tex["height"].use(0)
        P["step_m"].value, P["origin"].value, P["primary"].value, P["drop"].value = lv.scale, (0.0, 0.0), 1, 0.0
        one = self._joined()
        self._tile(0, 0) if one else self._ground(lv.n - 1, max(lv.low_n - 1, 0))
        P["primary"].value, P["drop"].value = 0, 0.0 if one else 0.3
        for h, _, _, (x, z), k in self.sec if self.around_on else ():
            h.use(0)
            P["origin"].value, P["step_m"].value = (x * lv.world, z * lv.world), lv.world / k
            self._tile(x, z) if one else self._ground(k)
        self.tex["height"].use(0)
        C["mvp"].write(mvp)
        self._light(C)
        C["hmap"].value, C["tex"].value, C["half_size"].value = 0, 1, lv.half
        C["lit"].value, C["sink"].value, C["girth"].value, C["gust"].value, C["tall"].value = 1, 0.0, 0.0, self._gust(), 0.0
        self._draw_trees()
        if self.objects_on:
            self._draw_objects(mvp, True)
        self._soft(False)
        c.polygon_offset = 0.0, 0.0
        self.sway_on = sway

    def _scene(self, m: np.ndarray) -> None:
        c, lv = self.ctx, self.lv
        c.enable(moderngl.DEPTH_TEST)
        c.disable(moderngl.CULL_FACE | moderngl.BLEND)
        mvp = m.T.astype("f4").tobytes()
        P = self.prog

        def u(name, v):
            if name in P:
                P[name].value = v

        P["mvp"].write(mvp)
        u("hmap", 0), u("cmap", 1), u("lmap", 2), u("half_size", lv.half), u("mode", self.mode)
        u("hrange", self._range), u("eye", tuple(map(float, self.eye)))
        self._light(P)
        u("grid", int(self.grid)), u("hard", self.brush_hard)
        cur = self.cursor3d
        u("show_brush", int(self.brush_visible and cur is not None))
        size = max(self.brush_radius, self.far_least if cur and max(map(abs, cur)) > lv.half else 0.0)
        u("brush", (cur[0], cur[1], size) if cur else (0.0, 0.0, 1.0))
        tip = self.brush_tip
        if tip and self._tip_tex[0] is not tip.shape:
            if self._tip_tex[1]:
                self._tip_tex[1].release()
            a = np.ascontiguousarray((tip.shape.a * 255).astype(np.uint8))
            t = self.ctx.texture(a.shape[::-1], 1, a.tobytes(), alignment=1)
            t.build_mipmaps()
            t.repeat_x = t.repeat_y = False
            self._tip_tex = tip.shape, t
        u("shaped", int(tip is not None)), u("bshape", 9)
        if tip:
            self._tip_tex[1].use(9)
            u("bturn", (math.cos(math.radians(tip.turn)), math.sin(math.radians(tip.turn))))
        self.tex["height"].use(0), self.tex["color"].use(1), self.tex["layers"].use(2)
        self.tex["w1"].use(3), self.tex["w2"].use(4)
        u("w1", 3), u("w2", 4), u("dmap", 5), u("patch_m", lv.patch_m), u("has_detail", int(self.dtex is not None))
        if self.dtex:
            self.dtex.use(5)
            u("tiling", self._details[1]), u("side", self._details[2])
        if self._low_dirty:
            self._upload_low()
        u("ltex", 7), u("smap", 8), u("low_on", int(self.low_on and self.ltex is not None)), u("low_type", [float(v) for v in self.low_types])
        u("far_brush", int(self.far)), u("overlay", float(self.layer_tint)), u("far_pal", self._far_colors())
        if self.ltex:
            self.ltex.use(7)
            u("far_tile", self._low[1])
        if self._growth_dirty:
            if self.gtex:
                self.gtex.release()
            self.gtex, a = None, self.growth
            if a is not None:
                self.gtex = c.texture((a.shape[1], a.shape[0]), 1, np.ascontiguousarray(a).tobytes(), alignment=1)
                self.gtex.filter = moderngl.NEAREST, moderngl.NEAREST
            self._growth_dirty = False
        u("gmap", 6), u("growth", int(self.gtex is not None))
        if self.gtex:
            self.gtex.use(6)
            u("pal", [tuple(map(float, v)) for v in self.palette])
        u("step_m", lv.scale), u("origin", (0.0, 0.0)), u("primary", 1), u("drop", 0.0)
        one = self._joined()
        self._tile(0, 0) if one else self._ground(lv.n - 1, max(lv.low_n - 1, 0))
        u("primary", 0), u("drop", 0.0 if one else 0.3)
        for h, col, part, (x, z), k in self.sec if self.around_on else ():
            h.use(0), col.use(1), part.use(8)
            u("origin", (x * lv.world, z * lv.world)), u("step_m", lv.world / k)
            self._tile(x, z) if one else self._ground(k)
        if self._overlays:
            self._draw_overlays(mvp, one)
        self.tex["height"].use(0)
        self._draw_roads(mvp)
        self.tex["height"].use(0)
        self._sway_seen = False
        C = self.cprog
        C["mvp"].write(mvp)
        self._light(C)
        C["hmap"].value, C["tex"].value, C["half_size"].value = 0, 1, lv.half
        C["lit"].value, C["sink"].value, C["girth"].value, C["time"].value = 0, 0.25, 0.0, self._moment()
        C["gust"].value = blow = self._gust()
        self._soft(True)
        for name, d in self._clump_data.items():
            if len(d) and name in self._clumps:
                vao, _, tex, C["tall"].value = self._clumps[name]
                self._sway_seen |= blow[3] >= 0
                tex.use(1)
                vao.render(moderngl.TRIANGLES, instances=len(d))
        C["lit"].value, C["sink"].value, C["tall"].value = 1, 0.0, 0.0
        self._draw_trees()
        self._soft(False)
        self._draw_grass(mvp)
        if self._ready:
            self._take_models()
        if self.objects_on:
            self._draw_objects(mvp)
        if self._wait:                                     # dopiero teraz, bo nowe modele zamawia _draw_objects()
            QTimer.singleShot(30, self.update)
        self.lprog["mvp"].write(mvp)
        self._light(self.lprog)
        c.enable(moderngl.BLEND)
        self._draw_water(mvp)
        self._effects(m)
        c.enable(moderngl.BLEND)

    def from_above(self, size: int, trees: bool = True, objects: bool = True, light: dict | None = None) -> np.ndarray | None:
        """Cała mapa z góry bez perspektywy, północ u góry. None, dopóki modele się wczytują."""
        if self.ctx is None or self.lv is None:
            return None
        lv, c = self.lv, self.ctx
        keep = {k: getattr(self, k) for k in ("eye", "env", "grid", "mode", "brush_visible", "growth", "objects_on", "_tree_data",
                                              "_tree_range", "_ghost", "_extra", "low_on", "far", "layer_tint", "_overlays")}
        H = lv.half
        M = np.array([[1 / H, 0, 0, 0], [0, 0, 1 / H, 0], [0, -1 / 5000, 0, 0], [0, 0, 0, 1]], float)
        self.makeCurrent()
        old = c.detect_framebuffer(self.defaultFramebufferObject())
        rows = []
        try:
            none = np.zeros((0, 6)), np.zeros(0, int), []
            self.env = {**self.env, **(light or {}), "fog_on": False}
            self.grid, self.mode, self.brush_visible, self.growth, self._growth_dirty, self.layer_tint = False, 0, False, None, True, 0.0
            self.objects_on, self._ghost, self._extra, self._tree_range = objects, none, none, 1e9
            self.low_on = self.far = False                     # the minimap keeps the plain colour of the ground
            self._overlays = []
            if not trees:
                self._tree_data = {}
            self.eye = np.array([0.0, 60.0, 0.0])
            self._tree_eye, self._all_near = None, True
            if self._reload:
                self._upload_all()
            if self._pending:
                self._upload_pending()
            if self._clumps_dirty:
                self._upload_clumps()
            if self._details_dirty:
                self._upload_details()
            self._upload_roads()
            self._instances()
            if self.loading and objects:
                self.update()
                return None
            n = 1024                                       # kaflami, żeby starczyło pamięci karty przy 4 próbkach
            k = size // n
            ms, fb = c.simple_framebuffer((n, n), samples=4), c.simple_framebuffer((n, n))
            for r in range(k):
                row = []
                for q in range(k):
                    T = np.diag([k, k, 1.0, 1.0])
                    T[0, 3], T[1, 3] = k - 1 - 2 * q, 2 * r + 1 - k
                    ms.use()
                    c.clear(*map(float, self.env["water"]), 1.0, 1.0)
                    self._scene(T @ M)
                    c.copy_framebuffer(fb, ms)
                    row.append(np.frombuffer(fb.read(components=3, alignment=1), np.uint8).reshape(n, n, 3)[::-1])
                rows.append(np.concatenate(row, 1))
            ms.release(), fb.release()
        finally:
            for a, v in keep.items():
                setattr(self, a, v)
            self._all_near, self._tree_eye, self._obj_dirty, self._growth_dirty = False, None, True, True
            old.use()
            self.doneCurrent()
            self.update()
        return np.concatenate(rows)

    def surroundings(self, at, faces, size: int, light: dict | None = None, force: bool = False) -> list[np.ndarray] | None:
        """Square pictures 90° wide from one point, for reflections. faces: (right, up, ahead). None while the models around are loading."""
        if self.ctx is None or self.lv is None:
            return None
        c = self.ctx
        keep = {k: getattr(self, k) for k in ("eye", "env", "grid", "mode", "brush_visible", "growth", "_ghost", "_extra", "grass_on", "sway_on", "effects_on", "objects_on", "far", "layer_tint", "around_on", "_overlays")}
        self.far, self.around_on, self._overlays = False, True, []
        self.makeCurrent()
        old = c.detect_framebuffer(self.defaultFramebufferObject())
        out, none = [], (np.zeros((0, 6)), np.zeros(0, int), [])
        try:
            self.env = {**self.env, **(light or {})}
            self.grid, self.mode, self.brush_visible, self.growth, self._growth_dirty, self.layer_tint = False, 0, False, None, True, 0.0
            self._ghost, self._extra, self.grass_on, self.sway_on, self.effects_on, self.objects_on = none, none, False, False, False, True
            self.eye = np.array(at, float)
            self._obj_dirty = True
            if self._reload:
                self._upload_all()
            if self._pending:
                self._upload_pending()
            if self._clumps_dirty:
                self._upload_clumps()
            if self._details_dirty:
                self._upload_details()
            self._upload_roads()
            if self._ready:
                self._take_models()
            self._instances()
            if self.loading and not force:
                self.update()
                return None
            ms, fb = c.simple_framebuffer((size, size), samples=4), c.simple_framebuffer((size, size))
            for r, u, f in faces:
                r, u, f = (np.array(v, float) for v in (r, u, f))
                near, far = 0.3, 30000.0
                M = np.zeros((4, 4))
                M[0, :3], M[1, :3], M[2, :3], M[3, :3] = r, u, f * (far + near) / (far - near), f
                M[:, 3] = -M[:, :3] @ self.eye
                M[2, 3] -= 2 * far * near / (far - near)
                ms.use()
                c.clear(*map(float, self.env["fog_color"]), 1.0, 1.0)
                self._draw_sky((r, u, f))
                c.enable(moderngl.DEPTH_TEST)
                self._scene(M)
                c.copy_framebuffer(fb, ms)
                out.append(np.frombuffer(fb.read(components=3, alignment=1), np.uint8).reshape(size, size, 3)[::-1])
            ms.release(), fb.release()
        finally:
            for a, v in keep.items():
                setattr(self, a, v)
            self._obj_dirty, self._growth_dirty, self._tree_eye = True, True, None
            old.use()
            self.doneCurrent()
            self.update()
        return out

    def _draw_roads(self, mvp: bytes) -> None:
        if not self._roads:
            return
        c, R = self.ctx, self.rprog
        R["mvp"].write(mvp)
        self._light(R)
        R["hmap"].value, R["t0"].value, R["t1"].value, R["half_size"].value = 0, 1, 2, self.lv.half
        c.enable(moderngl.BLEND)
        c.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        c.depth_func, c.polygon_offset = "<=", (-2.0, -8.0)
        fbo = c.fbo
        fbo.depth_mask = False                 # jak w grze: o tym, co na wierzchu, decyduje kolejność
        for k in sorted(self._roads, key=lambda k: self._road_data[k][1]):
            a, b, blend = self._road_textures(self._road_data[k][0])
            a.use(1), b.use(2)
            R["blend"].value, R["sel"].value = blend, int(self._road_data[k][3])
            self._roads[k][0].render(moderngl.TRIANGLES)
        fbo.depth_mask = True
        c.polygon_offset, c.depth_func = (0.0, 0.0), "<"
        c.disable(moderngl.BLEND)

    def _draw(self, pts, col, prim) -> None:
        pts = pts[:4096]
        if len(pts):
            self.lbuf.write(np.ascontiguousarray(pts, np.float32).tobytes())
            self.lprog["col"].value = col
            self.lvao.render(prim, vertices=len(pts))

    # ---- żołnierz ----
    soldier: walk.Soldier | None = None

    def start_walk(self, lib, tree_file=lambda name: None, tree_base=lambda name: np.zeros(3)) -> bool:
        """Stawia żołnierza tam, gdzie patrzy środek widoku. lib: biblioteka obiektów albo None, tree_file: siatka drzewa,
        tree_base: jego punkt leżący na ziemi."""
        if self.lv is None or self.soldier:
            return False
        lv, e = self.lv, self.eye
        x, z = e[0], e[2]
        if e[1] - float(lv.height_at(x, z)) > 6:
            x, z = self.pick(QPointF(self.width() / 2, self.height() / 2)) or (x, z)
        x, z = (float(np.clip(v, -lv.half + 2, lv.half - 2)) for v in (x, z))
        W = walk.World(lv.height_at, lv.sea_level, lv.half)
        if lib is not None:
            for pose, kind, names in (self._obj[:3], self._always):
                if len(pose):
                    W.add(pose[:, :3], ob.rotation(*pose[:, 3:6].T), kind, names, lambda n: W.of_object(lib, n.lower()))
        for name, d in self._tree_data.items():
            f = tree_file(name)
            if f and len(d):
                T, zero = W.file(f), np.zeros(len(d))
                if len(T):
                    R = ob.rotation(d[:, 2], zero, zero)
                    W.add(np.column_stack([d[:, 0], lv.height_at(d[:, 0], d[:, 1]), d[:, 1]]) - R @ tree_base(name), R, zero,
                          [name], lambda n, T=T: T)
        self.soldier = walk.Soldier(W, np.zeros(3))
        self.soldier.place(x, z)
        self._free = self.eye.copy(), self.yaw, self.pitch
        self.eye, self.pitch = self.soldier.eye, max(-30.0, min(self.pitch, 10.0)) if self.pitch > -30 else 0.0
        self._keys.clear()
        self._drag, self._painting, self.cursor3d = None, False, None
        self.hovered.emit(None)
        self.setFocus()
        self.setCursor(Qt.BlankCursor)
        self._center()
        self.walking.emit(True)
        self.update()
        return True

    def stop_walk(self) -> None:
        """Kamera zostaje w miejscu żołnierza, znowu wolna."""
        if self.soldier:
            self.soldier = None
            self._keys.clear()
            self.unsetCursor()
            self.walking.emit(False)
            self.update()

    def _center(self) -> None:
        self._last = self.rect().center()
        if self.isActiveWindow():
            QCursor.setPos(self.mapToGlobal(self._last))
            self._last = self.mapFromGlobal(QCursor.pos())  # przy skalowaniu ekranu środek wypada o piksel obok

    def _walk(self, dt: float) -> None:
        s = self.soldier
        k = lambda a, b: (a in self._keys) - (b in self._keys)
        a = math.radians(self.yaw)
        f, r = k(Qt.Key_W, Qt.Key_S), k(Qt.Key_D, Qt.Key_A)
        way = np.array([math.sin(a) * f + math.cos(a) * r, math.cos(a) * f - math.sin(a) * r])
        n = np.hypot(*way)
        if not n and s.calm:
            return
        s.step(dt, way / max(n, 1.0), Qt.Key_Shift in self._keys and f > 0)
        self.eye = s.eye
        self.update()

    def event(self, e) -> bool:
        if self.soldier and e.type() == QEvent.ShortcutOverride:       # W, G czy Ctrl nie mogą uruchamiać skrótów okna
            e.accept()
            return True
        return super().event(e)

    # ---- wskazywanie i kamera ----
    def pick(self, pos) -> tuple[float, float] | None:
        lv = self.lv
        if lv is None:
            return None
        r, u, f = self._axes()
        t = self.tan
        sx = (2 * pos.x() / self.width() - 1) * t * self.width() / self.height()
        sy = (1 - 2 * pos.y() / self.height()) * t
        d = f + sx * r + sy * u
        d /= np.linalg.norm(d)
        s = np.geomspace(1, 20000, 1500)
        q = self.eye + s[:, None] * d
        height = (lambda x, z: around.ground_at(lv, x, z)) if self.far else lv.height_at
        inside = np.abs(q[:, [0, 2]]).max(1) <= lv.half * (3 if self.far else 1)
        below = inside & (q[:, 1] <= height(q[:, 0], q[:, 2]))
        if not below.any():
            return None
        i = int(below.argmax())
        lo, hi = s[max(i - 1, 0)], s[i]
        for _ in range(18):
            m = (lo + hi) / 2
            p = self.eye + m * d
            lo, hi = (lo, m) if p[1] <= height(p[0], p[2]) else (m, hi)
        p = self.eye + hi * d
        return float(p[0]), float(p[2])

    def look_at(self, x: float, z: float, dist: float) -> None:
        self.yaw, self.pitch = 0.0, -50.0
        f = self._axes()[2]
        self.eye = np.array([x, float(self.lv.height_at(x, z)), z]) - f * dist
        self.update()

    def top_view(self) -> None:
        if self.lv:
            self.yaw, self.pitch = 0.0, -89.9
            self.eye = np.array([0.0, float(self.lv.height.max()) + self.lv.world * 0.9, 0.0])
            self.update()

    def mousePressEvent(self, e) -> None:
        self.setFocus()
        if self.soldier:
            return
        self._last, self.mods = e.position().toPoint(), e.modifiers()
        if e.button() == Qt.LeftButton:
            p = self.pick(e.position())
            if p:
                self._painting = True
                self.cursor3d = p
                self.pressed.emit(*p, e.modifiers())
            elif self.sky_clicks and self.lv:
                self._painting = True
                self.cursor3d = None
                self.pressed.emit(math.nan, math.nan, e.modifiers())
        elif e.button() in (Qt.RightButton, Qt.MiddleButton):
            self._drag = e.button()
            if e.button() == Qt.MiddleButton and self.turner and not e.modifiers() & Qt.ShiftModifier and self.turner.turn_start():
                self._turn = self._last

    def mouseMoveEvent(self, e) -> None:
        d = e.position().toPoint() - self._last
        if self.soldier:
            if d.x() or d.y():
                self.yaw += d.x() * 0.12
                self.pitch = max(-85.0, min(85.0, self.pitch - d.y() * 0.12))
                self._center()
                self.update()
            return
        self._last, self.mods = e.position().toPoint(), e.modifiers()
        if self._turn is not None:
            self.turner.turn_move(d.x())
        elif self._drag == Qt.RightButton:
            self.yaw += d.x() * 0.2
            self.pitch = max(-89.9, min(89.0, self.pitch - d.y() * 0.2))
        elif self._drag == Qt.MiddleButton:
            r, u, _ = self._axes()
            self.eye += (-r * d.x() + u * d.y()) * self._speed() * 0.004
        else:
            self.cursor3d = self.pick(e.position())
            self.hovered.emit(self.cursor3d)
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self._painting:
            self._painting = False
            self.released.emit()
        elif e.button() == self._drag:
            self._drag = None
            if self._turn is not None:
                at, self._turn = self._turn, None
                if (at - self._last).manhattanLength() > 3 and self.isActiveWindow():      # kursor wraca nad obracany obiekt
                    QCursor.setPos(self.mapToGlobal(at))
                    self._last = at
                self.turner.turn_end()

    def mouseDoubleClickEvent(self, e) -> None:
        p = None if self.soldier else self.pick(e.position())
        if e.button() == Qt.LeftButton and (p or (self.sky_clicks and self.lv and not self.soldier)):
            self.double_clicked.emit(*(p or (math.nan, math.nan)))

    def leaveEvent(self, e) -> None:
        if not self._painting:
            self.cursor3d = None
            self.hovered.emit(None)
            self.update()

    def wheelEvent(self, e) -> None:
        if self.soldier:
            return
        s = (e.angleDelta().y() or e.angleDelta().x()) / 120
        self.mods = e.modifiers()
        if e.modifiers() & Qt.ShiftModifier or (self.turner and e.modifiers() & Qt.ControlModifier):
            self.resize_brush.emit(1.12 ** s)
        else:
            self.set_pace(self.pace * 1.25 ** s)
            self._pace_seen = time.monotonic() + 1.5
            QTimer.singleShot(1600, self.overlay.update)
            self.paced.emit(self.pace)
        self.update()
        self.overlay.update()

    def set_pace(self, k: float) -> None:
        """How much faster than usual W A S D fly."""
        k = float(np.clip(k, .1, 16))
        self.pace = 1.0 if abs(math.log(k)) < .02 else k

    def fly_speed(self) -> float:
        return self._speed() * self.pace

    def _speed(self) -> float:
        """Metry na sekundę, zależnie od wysokości nad terenem."""
        g = float(self.lv.height_at(self.eye[0], self.eye[2])) if self.lv else 0
        return float(np.clip(abs(self.eye[1] - g) * 1.2, 25, 1500))

    _MOVE = {Qt.Key_W, Qt.Key_S, Qt.Key_A, Qt.Key_D, Qt.Key_Q, Qt.Key_E}

    def keyPressEvent(self, e) -> None:
        if self.soldier:
            s, k = self.soldier, self.keymap(keys.pressed(e), "walk")
            if not e.isAutoRepeat():
                self._hold(k, e)
                if k == Qt.Key_Escape:
                    self.stop_walk()
                elif k == Qt.Key_Space:
                    if s.pose != walk.STAND:
                        s.set_pose(walk.STAND)
                    else:
                        s.jump(s.speed(Qt.Key_Shift in self._keys) if self._keys & {Qt.Key_W, Qt.Key_S, Qt.Key_A, Qt.Key_D} else 0.0)
                elif k in (Qt.Key_Control, Qt.Key_Z):
                    p = walk.CROUCH if k == Qt.Key_Control else walk.PRONE
                    s.set_pose(walk.STAND if s.pose == p else p)
                self.update()
            return
        if e.key() == Qt.Key_Control:
            self.mods |= Qt.ControlModifier
        if not self.fly_key(e):
            super().keyPressEvent(e)

    def fly_key(self, e) -> bool:
        """Starts flying if this is one of its keys. Also called for keys pressed while the panel has the keyboard."""
        k = self.keymap(keys.pressed(e))
        if self.soldier or self.lv is None or k not in self._MOVE or e.modifiers() & Qt.ControlModifier:
            return False
        self._hold(k, e)
        return True

    def _hold(self, k: int, e) -> None:
        self._keys.add(k)
        self._codes[k] = e.nativeVirtualKey() if e.spontaneous() else 0

    def _let_go(self) -> None:
        """Forgets keys that are no longer down. Windows does not always tell that a key was released, e.g. when the layout of the
        keyboard changes meanwhile, and a forgotten S would hold back W until the program is started again."""
        for k in [k for k in self._keys if (c := self._codes.get(k)) and _is_up(c)]:
            self._keys.discard(k)

    def keyReleaseEvent(self, e) -> None:
        if not e.isAutoRepeat():
            self._keys.discard(self.keymap(keys.pressed(e), "walk" if self.soldier else "view"))
            if e.key() == Qt.Key_Control:
                self.mods &= ~Qt.ControlModifier

    def focusOutEvent(self, e) -> None:
        self._keys.clear()
        self.mods = Qt.NoModifier
        self.stop_walk()                                   # mysz wraca do użytkownika

    def _tick(self) -> None:
        dt = min(self._clock.restart() / 1000, 0.1)
        if self._keys:
            self._let_go()
        if self.soldier:
            self._walk(dt)
            return
        if (self._fx_seen or self._sway_seen) and self.isActiveWindow() and self._clock_fx.elapsed() > 30:      # dym rusza się w ok. 30 klatkach na sekundę
            self._clock_fx.restart()
            self.update()
        if self._keys and self.lv:
            if self.pace < .4:                              # so slow that it may look as if the keys did not work
                self._pace_seen = time.monotonic() + 1.5
                self.overlay.update()
            r, _, f = self._axes()
            k = lambda a, b: (a in self._keys) - (b in self._keys)
            self.eye += (f * k(Qt.Key_W, Qt.Key_S) + r * k(Qt.Key_D, Qt.Key_A)
                         + np.array([0, 1.0, 0]) * k(Qt.Key_E, Qt.Key_Q)) * self.fly_speed() * dt
            self.update()
        if self._painting and (self.cursor3d or self.sky_clicks):
            self.dragged.emit(*(self.cursor3d or (math.nan, math.nan)), dt)
