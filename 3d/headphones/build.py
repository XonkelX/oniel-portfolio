"""Procedural over-ear wireless headphones ("plip") for the portfolio 3D viewer.

Run from the repo root (wrap renders in the shared GPU slot when several agents render):
  blender -b --factory-startup -P 3d/headphones/build.py               # build + export + poster
  blender -b --factory-startup -P 3d/headphones/build.py -- preview     # also QA renders into 3d/headphones/renders/
  blender -b --factory-startup -P 3d/headphones/build.py -- nopost      # export only (no poster render)
  extra preview flags: clay (grey material override), ibl (no lamps, soft grey world), explode (mid-explode view)

Design idea: round cups whose outer face is a perforated anodised grille; the perforations ripple out in
rings from an off-centre glossy "dot" (the touch pad), like a drop hitting water. Halo yokes, a steel
slider coming out of an anodised housing, leatherette cushions with contrast stitching.

Contract with the website (same as the other models):
  glTF Y-up, real scale in metres, origin at the bottom centre, front (the wearer's face) toward +Z,
  Principled-only materials (two small baked normal maps), no Draco/meshopt, no cameras or lights.
  One "Explode" animation (cushions, grilles and dots lift off, sliders extend, everything settles back),
  three colorways as KHR_materials_variants: Tomato (default), Cobalt, Mint.

Modelling units are millimetres (meshes written in metres). Blender is Z-up while building, front toward
-Y, wearer's left cup at +X. Everything is generated from an empty scene, so the script is idempotent.
The module can also be imported (the product spot does) and build(detail="hi") called directly.
"""
import bpy
import bmesh
import json
import math
import os
import struct
import sys

import numpy as np
from mathutils import Matrix, Vector
from mathutils.geometry import delaunay_2d_cdt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
RENDERS = os.path.join(HERE, "renders")
TEX_DIR = os.path.join(HERE, "tex")
GLB_PATH = os.path.join(ROOT, "public", "models", "headphones.glb")
POSTER_PATH = os.path.join(ROOT, "public", "models", "headphones.webp")
FONT_PATH = "C:/Windows/Fonts/GOTHICB.TTF"   # Century Gothic Bold, only rasterised into the wordmark mesh
MM = 0.001
TAU = math.tau

# --------------------------------------------------------------------------------------
# layout (mm)
# --------------------------------------------------------------------------------------
A_X = 83.0                    # x of the yoke plane, slider and cup pivot (left side; right side mirrored)
TILT = math.radians(4.0)      # cups hang slightly inward at the bottom (headband clamp)
ZC0 = 50.0                    # provisional cup-centre height; the model is dropped onto z = 0 at the end
R_YOKE = 48.6                 # halo yoke centre-line radius around the cup pivot
D_PIV = 68.5                  # housing bottom (= Arm origin) above the cup pivot
HOUSING_H = 12.0
BAND_B = 65.0                 # headband arch height above the band ends (centre-line)
BAND_T = 7.5                  # headband thickness
BAND_E = 0.82                 # superellipse exponent (< 1: flatter crown)
DOT_OFF = 8.5                 # dot offset from the cup axis, toward the front and up
DOT_ANG = math.radians(40.0)  # measured from +Z toward the front (-Y)
DOT_C = (-DOT_OFF * math.sin(DOT_ANG), DOT_OFF * math.cos(DOT_ANG))   # (y, z) in the cup frame
R_DOT = 16.65
R_GRILLE = 33.7
GRILLE_X0, GRILLE_DOME, GRILLE_T = 10.05, 0.0, 0.6   # flat plate: CDT triangles shade perfectly flat

DETAIL = {
    "web": dict(shell_seg=80, cush_seg=80, cush_step=3.0, cush_ang=0.4, crease_step=0.45, dot_seg=64, hole_seg=8,
                rim_seg=96, hole_walls=False, stitch_ring=4, stitch_rings=2, band_seg=76, band_cseg=3, halo_seg=40,
                eye_seg=28, small_seg=12, tex_leather=512, tex_plastic=256, hole_chamfer=False, pitch=3.05,
                wrinkle_hi=False),
    "hi": dict(shell_seg=200, cush_seg=224, cush_step=0.7, cush_ang=0.08, crease_step=0.15, dot_seg=160,
               hole_seg=16, rim_seg=280, hole_walls=True, stitch_ring=6, stitch_rings=3, band_seg=220, band_cseg=7,
               halo_seg=120, eye_seg=72, small_seg=32, tex_leather=1024, tex_plastic=512, hole_chamfer=True,
               pitch=3.05, wrinkle_hi=True),
}

# colorway palette (sRGB hex). Each colorway carries a dot in the next colorway's colour.
COLORWAYS = {
    "Tomato": dict(shell="#E03A20", anod="#A32616", leather="#4A1611", thread="#F2835E", dot="#72DAA8"),
    "Cobalt": dict(shell="#1F45D3", anod="#183092", leather="#101A45", thread="#86A0F6", dot="#F04A26"),
    "Mint": dict(shell="#86D9B3", anod="#3F9F7B", leather="#173F33", thread="#C6F2DC", dot="#1F4FE3"),
}
DEFAULT_CW = "Tomato"
CW_KEYS = {"shell": "Shell_SoftTouch", "anod": "Anodized_Aluminium", "leather": "Leatherette",
           "thread": "Stitch_Thread", "dot": "Accent_Dot"}

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


# --------------------------------------------------------------------------------------
# small math helpers
# --------------------------------------------------------------------------------------
def srgb_lin(h):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(((v + 0.055) / 1.055) ** 2.4 if v > 0.04045 else v / 12.92 for v in c)


def sp(v, e):
    return np.sign(v) * np.abs(v) ** e


def smoothstep(e0, e1, x):
    t = np.clip((np.asarray(x, float) - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def unit(v):
    v = np.asarray(v, float)
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-12)


def rrect(hx, hy, r, cseg=4, nside=1):
    """Rounded rectangle loop, CCW, starting on the +x side at the TR corner. Point count depends only
    on (cseg, nside), so rings of different sizes can be bridged."""
    r = min(r, hx - 1e-4, hy - 1e-4)
    cs = [(hx - r, hy - r, 0.0), (-(hx - r), hy - r, 90.0), (-(hx - r), -(hy - r), 180.0), (hx - r, -(hy - r), 270.0)]
    pts = []
    for k, (cx, cy, a0) in enumerate(cs):
        for j in range(cseg + 1):
            a = math.radians(a0 + 90.0 * j / cseg)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        ncx, ncy, na = cs[(k + 1) % 4]
        e = (ncx + r * math.cos(math.radians(na)), ncy + r * math.sin(math.radians(na)))
        s = pts[-1]
        for i in range(1, nside):
            t = i / nside
            pts.append((s[0] + (e[0] - s[0]) * t, s[1] + (e[1] - s[1]) * t))
    return np.array(pts, float)


def stadium(hl, hw, seg=8):
    """Pill outline (long axis = first coordinate), CCW."""
    pts = []
    for j in range(seg + 1):
        a = -math.pi / 2 + math.pi * j / seg
        pts.append((hl - hw + hw * math.cos(a), hw * math.sin(a)))
    for j in range(seg + 1):
        a = math.pi / 2 + math.pi * j / seg
        pts.append((-(hl - hw) + hw * math.cos(a), hw * math.sin(a)))
    return np.array(pts, float)


def circle2(r, n, c=(0.0, 0.0), a0=0.0):
    a = a0 + np.arange(n) * TAU / n
    return np.column_stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a)])


def rounded_polygon(pts, radii, seg_len):
    """Closed 2D polygon with a circular fillet of the given radius at every corner."""
    P = np.asarray(pts, float)
    n = len(P)
    out = []
    for i in range(n):
        p0, p1, p2 = P[i - 1], P[i], P[(i + 1) % n]
        d1, d2 = p0 - p1, p2 - p1
        l1, l2 = np.linalg.norm(d1), np.linalg.norm(d2)
        d1, d2 = d1 / l1, d2 / l2
        ang = math.acos(float(np.clip(np.dot(d1, d2), -1, 1)))
        r = radii[i]
        if r <= 1e-6 or ang > math.pi - 1e-3:
            out.append(p1)
            continue
        t = min(r / math.tan(ang / 2), 0.48 * l1, 0.48 * l2)
        r = t * math.tan(ang / 2)
        a, b = p1 + d1 * t, p1 + d2 * t
        bis = unit(d1 + d2)
        c = p1 + bis * (r / math.sin(ang / 2))
        a0 = math.atan2(*(a - c)[::-1])
        a1 = math.atan2(*(b - c)[::-1])
        sweep_ = math.pi - ang
        cr = (a - c)[0] * (b - c)[1] - (a - c)[1] * (b - c)[0]
        sgn = 1.0 if cr > 0 else -1.0
        nseg = max(2, int(math.ceil(r * sweep_ / seg_len)))
        for k in range(nseg + 1):
            an = a0 + sgn * sweep_ * k / nseg
            out.append(c + r * np.array([math.cos(an), math.sin(an)]))
    return np.array(out, float)


def subdivide(poly, max_len, closed=True):
    P = np.asarray(poly, float)
    n = len(P)
    out = []
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        a, b = P[i], P[(i + 1) % n]
        k = max(1, int(math.ceil(np.linalg.norm(b - a) / max_len)))
        for j in range(k):
            out.append(a + (b - a) * j / k)
    if not closed:
        out.append(P[-1])
    return np.array(out, float)


def resample_adaptive(poly, step, ang_step, closed=True):
    """Resample a dense polyline: one point per `step` mm of length plus one per `ang_step` rad of turning."""
    P = np.asarray(poly, float)
    Q = np.vstack([P, P[:1]]) if closed else P
    seg = np.linalg.norm(np.diff(Q, axis=0), axis=1)
    d = np.diff(Q, axis=0)
    ang = np.arctan2(d[:, 1], d[:, 0])
    turn = np.abs((np.diff(np.concatenate([ang, ang[:1]])) + np.pi) % TAU - np.pi)
    rad = seg / np.maximum(turn, 1e-6)                       # local bend radius: tight corners need fewer points
    turn = turn * np.minimum(1.0, np.sqrt(rad / 4.0))
    cost = seg / step + np.concatenate([[0.0], turn[:-1]]) / ang_step
    c = np.concatenate([[0.0], np.cumsum(cost)])
    n = max(8, int(round(c[-1])))
    ct = np.linspace(0, c[-1], n, endpoint=not closed)
    return np.column_stack([np.interp(ct, c, Q[:, k]) for k in range(2)])


def bezier(p0, p1, p2, p3, n):
    t = np.linspace(0, 1, n)[:, None]
    p0, p1, p2, p3 = (np.asarray(p, float) for p in (p0, p1, p2, p3))
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3 * p3


# --------------------------------------------------------------------------------------
# mesh builder
# --------------------------------------------------------------------------------------
class MB:
    """Faces with material slot, optional per-corner UVs, optional per-corner custom normals and an
    optional desired facing direction (faces with one are oriented to it instead of being recalculated)."""

    def __init__(self):
        self.V, self.F, self.M, self.UV, self.N, self.D = [], [], [], [], [], []

    def add(self, pts):
        s = len(self.V)
        self.V.extend([tuple(map(float, p)) for p in pts])
        return list(range(s, s + len(pts)))

    def face(self, idx, mat=0, uv=None, nrm=None, d=None):
        self.F.append(list(idx))
        self.M.append(mat)
        self.UV.append(uv)
        self.N.append(nrm)
        self.D.append(None if d is None else tuple(map(float, d)))

    def merge(self, o, mat=None):
        s = len(self.V)
        self.V.extend(o.V)
        for f, m, uv, n, d in zip(o.F, o.M, o.UV, o.N, o.D):
            self.F.append([i + s for i in f])
            self.M.append(m if mat is None else (mat[m] if isinstance(mat, (list, tuple, dict)) else mat))
            self.UV.append(uv)
            self.N.append(n)
            self.D.append(d)
        return self

    def xform(self, M):
        M = np.asarray(M, float)
        if self.V:
            V = np.asarray(self.V)
            self.V = [tuple(v) for v in (V @ M[:3, :3].T + M[:3, 3])]
        R = M[:3, :3]
        self.N = [None if n is None else [tuple(R @ np.asarray(v)) for v in n] for n in self.N]
        self.D = [None if d is None else tuple(R @ np.asarray(d)) for d in self.D]
        return self

    def mirror_x(self):
        self.V = [(-x, y, z) for x, y, z in self.V]
        self.F = [f[::-1] for f in self.F]
        self.UV = [None if uv is None else uv[::-1] for uv in self.UV]
        self.N = [None if n is None else [(-a, b, c) for a, b, c in n[::-1]] for n in self.N]
        self.D = [None if d is None else (-d[0], d[1], d[2]) for d in self.D]
        return self

    def tris(self):
        return sum(len(f) - 2 for f in self.F)

    def orient(self):
        """Reverse faces whose winding disagrees with their desired direction (keeps UV/normal lists aligned)."""
        V = np.asarray(self.V, float)
        for i, (f, d) in enumerate(zip(self.F, self.D)):
            if d is None:
                continue
            P = V[f]
            nrm = np.sum(np.cross(P, np.roll(P, -1, axis=0)), axis=0)   # Newell
            if np.dot(nrm, d) < 0:
                self.F[i] = f[::-1]
                if self.UV[i] is not None:
                    self.UV[i] = self.UV[i][::-1]
                if self.N[i] is not None:
                    self.N[i] = self.N[i][::-1]
        return self


def T4(t):
    m = np.eye(4)
    m[:3, 3] = t
    return m


def R4(axis, ang):
    c, s = math.cos(ang), math.sin(ang)
    m = np.eye(4)
    if axis == "x":
        m[1:3, 1:3] = [[c, -s], [s, c]]
    elif axis == "y":
        m[0, 0], m[0, 2], m[2, 0], m[2, 2] = c, s, -s, c
    else:
        m[0:2, 0:2] = [[c, -s], [s, c]]
    return m


def revolve(prof, segs, mats, axis="x", uv=None, theta0=0.0, center=(0.0, 0.0)):
    """Surface of revolution. prof: (K, 2) of (a, r) with a along the axis; r == 0 makes a pole.
    mats: material per profile edge. uv: (tiles_around, tile_mm) -> u = j/segs*tiles, v = arclength/tile."""
    prof = np.asarray(prof, float)
    K = len(prof)
    mb = MB()
    th = theta0 + np.arange(segs) * TAU / segs
    c0, c1 = center

    def pt(a, y, z):
        if axis == "x":
            return (a, c0 + y, c1 + z)
        if axis == "y":
            return (c0 + z, a, c1 + y)
        return (c0 + y, c1 + z, a)

    rings = []
    for a, r in prof:
        if r < 1e-9:
            rings.append(mb.add([pt(a, 0.0, 0.0)]))
        else:
            rings.append(mb.add([pt(a, r * math.cos(t), r * math.sin(t)) for t in th]))
    s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(prof, axis=0), axis=1))])
    nu, tile = (uv if uv else (1.0, 1.0))
    for i in range(K - 1):
        A, B = rings[i], rings[i + 1]
        m = mats[i] if isinstance(mats, (list, tuple, np.ndarray)) else mats
        va, vb = s[i] / tile, s[i + 1] / tile
        for j in range(segs):
            j2 = (j + 1) % segs
            u0, u1 = j / segs * nu, (j + 1) / segs * nu
            if len(A) == 1 and len(B) == 1:
                continue
            if len(A) == 1:
                mb.face((A[0], B[j2], B[j]), m, [((u0 + u1) / 2, va), (u1, vb), (u0, vb)] if uv else None)
            elif len(B) == 1:
                mb.face((A[j], A[j2], B[0]), m, [(u0, va), (u1, va), ((u0 + u1) / 2, vb)] if uv else None)
            else:
                mb.face((A[j], A[j2], B[j2], B[j]), m, [(u0, va), (u1, va), (u1, vb), (u0, vb)] if uv else None)
    return mb


def loft(rings, mats, closed_sec=True, cap0=True, cap1=True, cap_mat=None, uv=None):
    """Bridge consecutive rings (lists of 3D points, equal length). mats: per section edge (or int).
    uv: (u per ring, v per section point incl. closing point) arrays."""
    mb = MB()
    idx = [mb.add(r) for r in rings]
    M = len(rings[0])
    ne = M if closed_sec else M - 1
    for i in range(len(rings) - 1):
        A, B = idx[i], idx[i + 1]
        for k in range(ne):
            k2 = (k + 1) % M
            m = mats[k] if isinstance(mats, (list, tuple, np.ndarray)) else mats
            fuv = None
            if uv is not None:
                us, vs = uv
                fuv = [(us[i], vs[k]), (us[i], vs[k + 1]), (us[i + 1], vs[k + 1]), (us[i + 1], vs[k])]
            mb.face((A[k], A[k2], B[k2], B[k]), m, fuv)
    cm = cap_mat if cap_mat is not None else (mats if isinstance(mats, int) else mats[0])
    if cap0 and closed_sec:
        mb.face(idx[0][::-1], cm)
    if cap1 and closed_sec:
        mb.face(idx[-1], cm)
    return mb


def lens_stitch(p, t, n, length, rad, lift, ring_n, rings):
    """One thread stitch lying on a surface: pinched ends sunk into the material, raised middle."""
    p, t, n = (np.asarray(v, float) for v in (p, t, n))
    b = np.cross(t, n)
    mb = MB()
    ends = mb.add([p - t * length / 2 - n * 0.12, p + t * length / 2 - n * 0.12])
    if rings == 2:
        prof = [(-0.26, 0.88), (0.26, 0.88)]
    else:
        prof = [(-0.33, 0.8), (0.0, 1.0), (0.33, 0.8)]
    ring_idx = []
    for s, k in prof:
        c = p + t * s * length + n * lift * (1.0 - abs(s))
        pts = [c + rad * k * (math.cos(a) * n + math.sin(a) * b) for a in np.arange(ring_n) * TAU / ring_n]
        ring_idx.append(mb.add(pts))
    for j in range(ring_n):
        j2 = (j + 1) % ring_n
        mb.face((ends[0], ring_idx[0][j2], ring_idx[0][j]))
        for a_, b_ in zip(ring_idx[:-1], ring_idx[1:]):
            mb.face((a_[j], a_[j2], b_[j2], b_[j]))
        mb.face((ring_idx[-1][j], ring_idx[-1][j2], ends[1]))
    return mb


def text2d(body, size, font_path=None):
    """Flat triangulated text outline centred on the origin (Blender's FONT curve -> mesh)."""
    cu = bpy.data.curves.new("tmp_text", "FONT")
    cu.body = body
    cu.size = size
    if font_path and os.path.exists(font_path):
        cu.font = bpy.data.fonts.load(font_path, check_existing=True)
    cu.resolution_u = 4
    cu.align_x = "CENTER"
    cu.align_y = "CENTER"
    ob = bpy.data.objects.new("tmp_text", cu)
    bpy.context.scene.collection.objects.link(ob)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    V = np.array([v.co[:2] for v in bm.verts], float)
    F = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    ev.to_mesh_clear()
    bpy.data.objects.remove(ob)
    bpy.data.curves.remove(cu)
    if len(V):
        V -= (V.min(0) + V.max(0)) / 2
    return V, F


# --------------------------------------------------------------------------------------
# baked textures (numpy -> PNG, exported as small JPEGs)
# --------------------------------------------------------------------------------------
def _tile_noise(n, sigma_px, rng):
    f = np.fft.fft2(rng.standard_normal((n, n)))
    k = np.fft.fftfreq(n)
    kx, ky = np.meshgrid(k, k, indexing="xy")
    g = np.exp(-2 * (math.pi * sigma_px) ** 2 * (kx ** 2 + ky ** 2))
    out = np.real(np.fft.ifft2(f * g))
    return (out - out.mean()) / (out.std() + 1e-9)


def _normal_from_height(h, strength):
    dx = (np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1)) * 0.5
    dy = (np.roll(h, -1, axis=0) - np.roll(h, 1, axis=0)) * 0.5
    nrm = np.stack([-dx * strength, -dy * strength, np.ones_like(h)], -1)
    nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
    return nrm * 0.5 + 0.5


def leather_height(n, cells, seed=11):
    rng = np.random.default_rng(seed)
    g = cells
    jit = rng.uniform(0.1, 0.9, (g, g, 2))
    c = (np.arange(n) + 0.5) / n * g
    X, Y = np.meshgrid(c, c, indexing="xy")
    ci, cj = np.floor(X).astype(int), np.floor(Y).astype(int)
    F1 = np.full(X.shape, 1e9)
    F2 = np.full(X.shape, 1e9)
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            ii, jj = ci + di, cj + dj
            p = jit[ii % g, jj % g]
            d = np.hypot(ii + p[..., 0] - X, jj + p[..., 1] - Y)
            F2 = np.where(d < F1, F1, np.minimum(F2, d))
            F1 = np.minimum(F1, d)
    h = np.clip((F2 - F1) / 0.5, 0, 1) ** 0.55
    h += 0.12 * _tile_noise(n, n / (g * 5.0), rng)
    return h


def save_tex(name, rgb, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    n = rgb.shape[0]
    img = bpy.data.images.new(name + "_tmp", n, n, alpha=False)
    px = np.concatenate([rgb, np.ones(rgb.shape[:2] + (1,))], -1).astype(np.float32)
    img.pixels.foreach_set(px.ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)
    out = bpy.data.images.load(path, check_existing=False)
    out.name = name
    out.colorspace_settings.name = "Non-Color"
    return out


def make_textures(det):
    nl, npl = det["tex_leather"], det["tex_plastic"]
    leather = _normal_from_height(leather_height(nl, max(8, nl // 22)), strength=nl / 170.0)
    rng = np.random.default_rng(5)
    hp = 0.65 * _tile_noise(npl, npl / 110.0, rng) + 0.35 * _tile_noise(npl, npl / 40.0, rng)
    plastic = _normal_from_height(hp, strength=npl / 900.0)
    return (save_tex("Leather_Grain_N", leather, os.path.join(TEX_DIR, f"leather_grain_n_{nl}.png")),
            save_tex("SoftTouch_Stipple_N", plastic, os.path.join(TEX_DIR, f"softtouch_stipple_n_{npl}.png")))


# --------------------------------------------------------------------------------------
# materials (Principled only)
# --------------------------------------------------------------------------------------
def principled(name, hexcol, rough, metal=0.0, spec=0.5, coat=0.0, coat_rough=0.1, emit=None,
               strength=0.0, normal_img=None, normal_strength=1.0, sheen=0.0, sheen_rough=0.5, sheen_tint=None):
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*srgb_lin(hexcol), 1.0)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if "Specular IOR Level" in b.inputs:
        b.inputs["Specular IOR Level"].default_value = spec
    if coat:
        b.inputs["Coat Weight"].default_value = coat
        b.inputs["Coat Roughness"].default_value = coat_rough
    if sheen:
        b.inputs["Sheen Weight"].default_value = sheen
        b.inputs["Sheen Roughness"].default_value = sheen_rough
        if sheen_tint:
            b.inputs["Sheen Tint"].default_value = (*srgb_lin(sheen_tint), 1.0)
    if emit:
        b.inputs["Emission Color"].default_value = (*srgb_lin(emit), 1.0)
        b.inputs["Emission Strength"].default_value = strength
    if normal_img is not None:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = normal_img
        tex.interpolation = "Linear"
        tex.extension = "REPEAT"
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.inputs["Strength"].default_value = normal_strength
        nt.links.new(tex.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    m.diffuse_color = (*srgb_lin(hexcol), 1.0)
    return m


def make_materials(cw, leather_img, plastic_img):
    c = COLORWAYS[cw]
    return {
        "shell": principled(CW_KEYS["shell"], c["shell"], 0.62, spec=0.28, normal_img=plastic_img,
                            normal_strength=0.35),
        "anod": principled(CW_KEYS["anod"], c["anod"], 0.32, metal=1.0),
        "cut": principled("DiamondCut_Edge", "#dfe2e6", 0.12, metal=1.0),
        "steel": principled("Steel_Polished", "#c9ccd1", 0.2, metal=1.0),
        "leather": principled(CW_KEYS["leather"], c["leather"], 0.5, spec=0.38, normal_img=leather_img,
                              normal_strength=0.55),
        "thread": principled(CW_KEYS["thread"], c["thread"], 0.72, spec=0.3, sheen=0.4),
        "dot": principled(CW_KEYS["dot"], c["dot"], 0.3, spec=0.5, coat=1.0, coat_rough=0.06),
        "fabric": principled("Acoustic_Fabric", "#141416", 0.92, spec=0.3, sheen=0.4, sheen_rough=0.4,
                             sheen_tint="#4a4a50"),
        "dark": principled("Plastic_Dark", "#19191b", 0.5, spec=0.4),
        "led": principled("LED_Indicator", "#ffffff", 0.3, emit="#f4fff8", strength=3.0),
    }


def set_colorway(mats, cw):
    c = COLORWAYS[cw]
    for key in CW_KEYS:
        b = mats[key].node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (*srgb_lin(c[key]), 1.0)
        mats[key].diffuse_color = (*srgb_lin(c[key]), 1.0)


# --------------------------------------------------------------------------------------
# object creation
# --------------------------------------------------------------------------------------
def make_object(coll, name, mb, mats, parent=None, loc=(0, 0, 0), rot=None, sharp_deg=40.0,
                weighted=False, custom=False):
    mb.orient()
    V = np.asarray(mb.V, float) * MM
    me = bpy.data.meshes.new(name)
    me.from_pydata(V.tolist(), [], mb.F)
    for m in mats:
        me.materials.append(m)
    me.polygons.foreach_set("material_index", mb.M)
    if any(uv is not None for uv in mb.UV):
        uvl = me.uv_layers.new(name="UVMap")
        data = []
        for f, uv in zip(mb.F, mb.UV):
            data.extend(uv if uv is not None else [(0.0, 0.0)] * len(f))
        uvl.data.foreach_set("uv", np.asarray(data, np.float32).ravel())
    if not custom:
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        free = [f for f, d in zip(bm.faces, mb.D) if d is None]
        if free:
            bmesh.ops.recalc_face_normals(bm, faces=free)
        for f, d in zip(bm.faces, mb.D):
            if d is not None:
                f.normal_update()
                if f.normal.dot(Vector(d)) < 0:
                    f.normal_flip()
        bm.to_mesh(me)
        bm.free()
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    try:
        me.set_sharp_from_angle(angle=math.radians(sharp_deg))
    except Exception:
        pass
    if custom:
        ln = []
        for f, n in zip(mb.F, mb.N):
            ln.extend(n if n is not None else [(0.0, 0.0, 0.0)] * len(f))
        me.normals_split_custom_set([tuple(unit(v)) if np.linalg.norm(v) > 0 else (0.0, 0.0, 0.0) for v in ln])
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    if parent is not None:
        ob.parent = parent
    ob.location = Vector(loc) * MM
    if rot is not None:
        ob.rotation_euler = rot
    if weighted:
        mod = ob.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
        mod.keep_sharp = True
        mod.mode = "FACE_AREA"
    return ob


def make_empty(coll, name, parent=None, loc=(0, 0, 0), rot=None, size=0.02):
    ob = bpy.data.objects.new(name, None)
    ob.empty_display_size = size
    coll.objects.link(ob)
    if parent is not None:
        ob.parent = parent
    ob.location = Vector(loc) * MM
    if rot is not None:
        ob.rotation_euler = rot
    return ob


# --------------------------------------------------------------------------------------
# parts (cup frame: origin at the yoke pivot, +X = outward axis of the LEFT cup)
# --------------------------------------------------------------------------------------
S_SHELL, S_DARK, S_FABRIC, S_STEEL, S_LED = 0, 1, 2, 3, 4   # shell material slots


def shell_profile():
    pts, mats = [], []

    def add(p, m):
        pts.append(p)
        mats.append(m)

    for r in (0.0, 39.8):                             # baffle (cushion side, hidden at rest)
        add((-11.0, r), S_DARK)
    add((-11.0, 41.75), S_SHELL)
    side = bezier((-10.55, 42.3), (-6.0, 42.98), (-1.0, 43.02), (4.0, 42.35), 9)
    t_end = unit(np.array([7.5, -1.0]))
    over = bezier((4.0, 42.35), np.array((4.0, 42.35)) + t_end * 3.6, (10.45, 35.4 + 3.3), (10.45, 35.4), 10)
    for p in side:
        add(tuple(p), S_SHELL)
    for p in over[1:]:
        add(tuple(p), S_SHELL)
    add((10.5, 34.75), S_SHELL)                       # land ring
    add((10.25, 34.42), S_SHELL)                      # chamfer into the recess
    add((10.1, 34.3), S_DARK)                         # recess wall
    add((8.9, 34.2), S_DARK)
    add((8.8, 34.0), S_FABRIC)                        # dark acoustic floor seen through the perforations
    add((8.8, 0.0), S_FABRIC)
    return np.array(pts), mats[:-1]


SIDE_A0, SIDE_N = 2, 10      # index of the first side-wall point in shell_profile() and their count


def build_shell(det, right=False):
    prof, mats = shell_profile()
    mb = revolve(prof, det["shell_seg"], mats, uv=(round(TAU * 42 / 6.0), 6.0), theta0=TAU / det["shell_seg"] / 2)
    # steel pivot bushings (front and back) reaching into the yoke eyes
    for sy in (-1, 1):
        bos = revolve([(42.0, 0.0), (42.0, 3.0), (46.6, 3.0), (46.9, 2.7), (46.9, 0.0)], det["small_seg"] + 4,
                      S_STEEL, axis="y")
        if sy < 0:
            bos.xform(np.diag([1.0, -1.0, 1.0, 1.0]))
            bos.F = [f[::-1] for f in bos.F]
        mb.merge(bos)
    # magnets on the baffle that hold the cushion (seen when it pops off)
    for k in range(6):
        a = TAU * (k + 0.5) / 6
        mag = revolve([(-11.0, 0.0), (-11.0, 2.4), (-11.3, 2.4), (-11.45, 2.15), (-11.45, 0.0)], det["small_seg"],
                      S_STEEL, center=(35.0 * math.cos(a), 35.0 * math.sin(a)))
        mb.merge(mag)
    if right:
        mb.merge(controls(det))
    return mb


def side_r(a):
    """Radius of the shell side wall at axial position a (from the profile)."""
    prof, _ = shell_profile()
    seg = prof[SIDE_A0:SIDE_A0 + SIDE_N]
    return float(np.interp(a, seg[:, 0], seg[:, 1]))


def wall_pt(theta, a, q0, q1, h):
    """Point on the shell side wall: q0 along the circumference (mm), q1 along the axis, h above the wall."""
    r = side_r(a + q1)
    t = theta + q0 / r
    return np.array([a + q1, (r + h) * math.cos(t), (r + h) * math.sin(t)])


def wall_dir(theta):
    return np.array([0.0, math.cos(theta), math.sin(theta)])


def wall_button(outline, theta, a, h, mat):
    c = outline.mean(0)
    rings = []
    for z, k in ((-0.7, 1.0), (h - 0.32, 1.0), (h - 0.1, 0.9), (h, 0.68)):
        rings.append([wall_pt(theta, a, c[0] + (q[0] - c[0]) * k, c[1] + (q[1] - c[1]) * k, z) for q in outline])
    return loft(rings, mat)


def wall_decal(outline, theta, a, lift, mat, hole=None):
    mb = MB()
    n = wall_dir(theta)
    idx = mb.add([wall_pt(theta, a, q[0], q[1], lift) for q in outline])
    if hole is None:
        mb.face(idx, mat, d=n)
    else:
        jdx = mb.add([wall_pt(theta, a, q[0], q[1], lift) for q in hole])
        m = len(outline)
        for k in range(m):
            mb.face((idx[k], idx[(k + 1) % m], jdx[(k + 1) % m], jdx[k]), mat, d=n)
    return mb


def controls(det):
    """Right cup: power pill, ANC button, LED and USB-C port on the back-bottom of the side wall."""
    mb = MB()
    a = -3.4
    for theta, outline, h in ((math.radians(-30), stadium(4.0, 1.7, 8), 0.95),
                              (math.radians(-52), circle2(2.3, 20), 0.75)):
        mb.merge(wall_button(outline, theta, a, h, S_SHELL))
        gap = outline * (1.0 + 0.45 / max(np.abs(outline).max(), 1e-3))
        mb.merge(wall_decal(gap, theta, a, 0.03, S_DARK, hole=outline * 0.98))
    mb.merge(wall_decal(circle2(0.55, 12), math.radians(-15), a, 0.04, S_LED))
    th, ap = math.radians(-90), -1.2
    mb.merge(wall_decal(stadium(4.6, 1.7, 8), th, ap, 0.05, S_STEEL, hole=stadium(4.25, 1.38, 8)))
    mb.merge(wall_decal(stadium(4.25, 1.38, 8), th, ap, 0.06, S_DARK))
    mb.merge(wall_decal(stadium(3.2, 0.42, 4), th, ap, 0.075, S_STEEL))
    return mb


def grille_top_x(y, z):
    r2 = (np.asarray(y) ** 2 + np.asarray(z) ** 2) / R_GRILLE ** 2
    return GRILLE_X0 + GRILLE_DOME * (1.0 - r2)


def grille_normal(y, z):
    k = 2 * GRILLE_DOME / R_GRILLE ** 2
    return unit(np.array([1.0, k * y, k * z]))


def hole_centers(det):
    pitch = det["pitch"]
    cy, cz = DOT_C
    out = []
    k = 0
    while True:
        rho = R_DOT + 2.35 + k * pitch
        if rho > R_GRILLE + DOT_OFF:
            break
        n = max(6, int(round(TAU * rho / pitch)))
        off = 0.5 * (k % 2)
        for i in range(n):
            ang = (i + off) / n * TAU + 0.3
            y, z = cy + rho * math.cos(ang), cz + rho * math.sin(ang)
            if math.hypot(y, z) <= R_GRILLE - 1.75:
                out.append((y, z))
        k += 1
    return np.array(out)


def build_grille(det):
    """Perforated anodised plate: real holes (CDT), domed top with analytic custom normals."""
    hs, rim_n = det["hole_seg"], det["rim_seg"]
    hole_r = 0.78
    centers = hole_centers(det)
    pts2 = list(circle2(R_GRILLE, rim_n))
    edges = [(i, (i + 1) % rim_n) for i in range(rim_n)]
    loops = []
    for c in centers:
        base = len(pts2)
        pts2.extend(circle2(hole_r, hs, c, a0=TAU / hs / 2))
        loops.append(list(range(base, base + hs)))
        edges.extend((base + i, base + (i + 1) % hs) for i in range(hs))
    res = delaunay_2d_cdt([Vector(p) for p in pts2], edges, [], 0, 1e-7)
    vout, faces, orig = res[0], res[2], res[3]
    remap = {}
    for oi, olist in enumerate(orig):
        for ii in olist:
            remap[ii] = oi
    V2 = np.array([v[:] for v in vout], float)
    F = np.array([f for f in faces if len(f) == 3], int)
    cen = V2[F].mean(1)
    keep = np.hypot(cen[:, 0], cen[:, 1]) < R_GRILLE
    if len(centers):
        # a triangle lies inside a (convex, regular) hole polygon iff its centroid is inside the inscribed circle
        # here: rim "ear" triangles sit just inside it, plate triangles well outside
        d = np.min(np.linalg.norm(cen[:, None, :] - centers[None, :, :], axis=2), axis=1)
        keep &= d > hole_r * math.cos(math.pi / hs) * 0.999
    F = F[keep]
    mb = MB()
    top = mb.add([(grille_top_x(y, z), y, z) for y, z in V2])
    for f in F:
        nr = [tuple(grille_normal(*V2[i])) for i in f]
        mb.face([top[i] for i in f], 0, nrm=nr, d=(1.0, 0.0, 0.0))
    ch = 0.13 if det["hole_chamfer"] else 0.0
    for c, loop in zip(centers, loops if det["hole_walls"] else []):
        ring_top = [remap[i] for i in loop]
        P = V2[ring_top]
        xt = grille_top_x(P[:, 0], P[:, 1])
        radial = unit(P - c)
        levels = []
        if ch:
            Pc = c + radial * (hole_r - ch)
            levels.append((Pc, xt - ch, "ch"))
        levels.append(((c + radial * (hole_r - ch)) if ch else P, xt - GRILLE_T, "wall"))
        prev = [top[i] for i in ring_top]
        prev_xy = P
        prev_x = xt
        for Q, xq, kind in levels:
            cur = mb.add([(xq[i], Q[i, 0], Q[i, 1]) for i in range(hs)])
            for k in range(hs):
                k2 = (k + 1) % hs
                rin = [np.array([0.0, -radial[j, 0], -radial[j, 1]]) for j in (k, k2)]
                if kind == "ch":
                    nn = [unit(grille_normal(*prev_xy[j]) + rr) for j, rr in zip((k, k2), rin)]
                    nrm = [tuple(nn[0]), tuple(nn[1]), tuple(nn[1]), tuple(nn[0])]
                else:
                    nrm = [tuple(rin[0]), tuple(rin[1]), tuple(rin[1]), tuple(rin[0])]
                dc = unit(rin[0] + rin[1])
                mb.face((prev[k], prev[k2], cur[k2], cur[k]), 0, nrm=nrm, d=dc)
            prev, prev_xy, prev_x = cur, Q, xq
    # outer rim wall
    ring = [remap[i] for i in range(rim_n)]
    P = V2[ring]
    xt = grille_top_x(P[:, 0], P[:, 1])
    bot = mb.add([(xt[i] - GRILLE_T, P[i, 0], P[i, 1]) for i in range(rim_n)])
    for k in range(rim_n):
        k2 = (k + 1) % rim_n
        ro = [(0.0, P[j, 0] / R_GRILLE, P[j, 1] / R_GRILLE) for j in (k, k2)]
        mb.face((top[ring[k]], top[ring[k2]], bot[k2], bot[k]), 0, nrm=[ro[0], ro[1], ro[1], ro[0]],
                d=unit(np.add(ro[0], ro[1])))
    return mb, len(centers)


def build_dot(det):
    prof = [(13.5, 0.0), (13.44, 6.0), (13.3, 10.5), (13.12, 14.2), (12.95, 15.5), (12.62, 16.2), (12.2, 16.55),
            (11.6, 16.65), (10.2, 16.65), (9.9, 16.3), (9.9, 0.0)]   # (a, r): gently domed glossy touch pad
    return revolve(prof, det["dot_seg"], 0, center=DOT_C)


def cushion_profile(det):
    corners = [(-11.2, 28.4), (-11.2, 41.8), (-12.7, 41.8), (-12.9, 42.9), (-21.0, 45.2), (-35.0, 43.4),
               (-35.8, 33.5), (-34.2, 25.6), (-13.2, 27.3), (-12.7, 28.4)]
    radii = [0.25, 0.25, 0.2, 0.6, 9.0, 6.0, 12.0, 4.0, 1.5, 0.2]
    poly = subdivide(rounded_polygon(corners, radii, 0.2), 0.2)
    poly = resample_adaptive(poly, det["cush_step"], det["cush_ang"])
    # dense sampling around the seam crease on the outer side, then press the crease in
    xs = -29.6
    dense = []
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        dense.append(a)
        if a[1] > 40 and b[1] > 40 and min(a[0], b[0]) < xs + 1.3 and max(a[0], b[0]) > xs - 1.3:
            k = int(math.ceil(np.linalg.norm(b - a) / det["crease_step"]))
            for j in range(1, k):
                dense.append(a + (b - a) * j / k)
    poly = np.array(dense)
    # outward normals (polygon is CCW in (a, r)? decide by signed area)
    area = 0.5 * np.sum(poly[:, 0] * np.roll(poly[:, 1], -1) - np.roll(poly[:, 0], -1) * poly[:, 1])
    tang = np.roll(poly, -1, axis=0) - np.roll(poly, 1, axis=0)
    nrm = unit(np.column_stack([tang[:, 1], -tang[:, 0]]) * (1 if area > 0 else -1))
    crease = 0.42 * np.exp(-((poly[:, 0] - xs) / 0.42) ** 2) * (poly[:, 1] > 40)
    poly = poly - nrm * crease[:, None]
    mats = []
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        plate = (a[0] > -12.75 and b[0] > -12.75)
        mats.append(1 if plate else 0)
    return poly, nrm, mats, xs


def build_cushion(det):
    poly, nrm, mats, xs = cushion_profile(det)
    segs = det["cush_seg"]
    th = np.arange(segs) * TAU / segs
    # leather puckering toward the ear opening: irregular wrinkles that fade outward
    wr = 0.62 * np.sin(20 * th + 0.8 * np.sin(5 * th)) + 0.38 * np.sin(29 * th + 1.7)
    if det["wrinkle_hi"]:
        wr = 0.85 * wr + 0.18 * np.sin(61 * th + 0.4) + 0.1 * np.sin(83 * th + 2.1)
    mb = MB()
    rings = []
    for (a, r), (na, nr) in zip(poly, nrm):
        w_face = smoothstep(31.5, 26.5, r) * smoothstep(-31.0, -34.5, a)        # inner ear-face roll
        w_wall = smoothstep(27.6, 26.4, r) * smoothstep(-14.5, -20.0, a) * smoothstep(-36.0, -31.0, a)
        amp = 0.34 * w_face + 0.22 * w_wall
        off = amp * wr
        pts = []
        for t, o in zip(th, off):
            aa, rr = a + na * o, r + nr * o
            pts.append((aa, rr * math.cos(t), rr * math.sin(t)))
        rings.append(mb.add(pts))
    perim = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(np.vstack([poly, poly[:1]]), axis=0), axis=1))])
    tile = 14.0
    nu = round(TAU * 40.0 / tile)
    K = len(poly)
    for i in range(K):
        A, B = rings[i], rings[(i + 1) % K]
        va, vb = perim[i] / tile, perim[i + 1] / tile
        for j in range(segs):
            j2 = (j + 1) % segs
            u0, u1 = j / segs * nu, (j + 1) / segs * nu
            mb.face((A[j], A[j2], B[j2], B[j]), mats[i], [(u0, va), (u1, va), (u1, vb), (u0, vb)])
    # contrast stitching beside the crease, on the gusset
    a_s = xs + 1.35
    outer = [(i, p) for i, p in enumerate(poly) if p[1] > 40]
    seg_pts = np.array([p for _, p in outer])
    seg_n = np.array([nrm[i] for i, _ in outer])
    order = np.argsort(seg_pts[:, 0])
    r_s = float(np.interp(a_s, seg_pts[order, 0], seg_pts[order, 1]))
    na = float(np.interp(a_s, seg_pts[order, 0], seg_n[order, 0]))
    nr = float(np.interp(a_s, seg_pts[order, 0], seg_n[order, 1]))
    nn = unit([na, nr])
    count = int(round(TAU * r_s / 3.25))
    st = MB()
    for k in range(count):
        t = (k + 0.5) / count * TAU
        p = (a_s, r_s * math.cos(t), r_s * math.sin(t))
        tan = (0.0, -math.sin(t), math.cos(t))
        n3 = (nn[0], nn[1] * math.cos(t), nn[1] * math.sin(t))
        st.merge(lens_stitch(p, tan, n3, 2.35, 0.3, 0.1, det["stitch_ring"], det["stitch_rings"]))
    mb.merge(st, mat=2)
    return mb


def build_driver(det, side):
    """Acoustic fabric over the driver, with an L / R mark in the accent colour (never mirrored)."""
    prof = [(-13.1, 0.0), (-12.95, 9.0), (-12.6, 18.0), (-12.15, 24.0), (-11.85, 26.2), (-11.55, 26.7),
            (-11.3, 26.7), (-11.3, 0.0)]
    mb = revolve(prof, det["dot_seg"], 0)
    V2, F2 = text2d("L" if side == "L" else "R", 7.0, FONT_PATH)
    if len(V2):
        sgn = 1.0 if side == "L" else -1.0       # reading direction as seen from the head side
        yz = np.column_stack([-sgn * V2[:, 0], V2[:, 1] + 14.5])
        r = np.hypot(yz[:, 0], yz[:, 1])
        a = np.interp(r, [0, 9, 18, 24], [-13.1, -12.95, -12.6, -12.15]) - 0.05
        idx = mb.add(np.column_stack([a, yz]))
        for f in F2:
            mb.face([idx[i] for i in f], 1, d=(-1.0, 0.0, 0.0))
    if side == "R":
        mb.mirror_x()
    return mb


# --------------------------------------------------------------------------------------
# arm parts (Arm frame: origin at the housing bottom centre, cup pivot at (0, 0, -D_PIV))
# --------------------------------------------------------------------------------------
Y_ANOD, Y_CUT, Y_STEEL, Y_DARK = 0, 1, 2, 3


def build_yoke(det):
    mb = MB()
    zc = -D_PIV
    sec = np.array([(2.5, -2.95), (2.5, 2.95), (1.95, 3.5), (-1.95, 3.5), (-2.5, 2.95), (-2.5, -2.95),
                    (-1.95, -3.5), (1.95, -3.5)])
    smat = [Y_ANOD, Y_CUT, Y_ANOD, Y_CUT, Y_ANOD, Y_CUT, Y_ANOD, Y_CUT]
    d_end = 2.0 / R_YOKE
    betas = np.linspace(-(math.pi / 2 - d_end), math.pi / 2 - d_end, det["halo_seg"] + 1)
    rings = []
    for b in betas:
        c = np.array([0.0, -R_YOKE * math.sin(b), zc + R_YOKE * math.cos(b)])
        n = np.array([0.0, -math.sin(b), math.cos(b)])
        rings.append([c + n * s0 + np.array([s1, 0.0, 0.0]) for s0, s1 in sec])
    mb.merge(loft(rings, smat))
    # pivot eyes (axis Y) with polished caps
    eye = [(-45.9, 0.0), (-45.9, 5.6), (-46.45, 6.2), (-50.75, 6.2), (-51.3, 5.6), (-51.3, 3.05),
           (-51.3, 2.95), (-51.62, 2.6), (-51.78, 1.4), (-51.8, 0.0)]
    emat = [Y_ANOD, Y_CUT, Y_ANOD, Y_CUT, Y_ANOD, Y_DARK, Y_STEEL, Y_STEEL, Y_STEEL]
    for sy in (-1, 1):
        e = revolve(eye, det["eye_seg"], emat, axis="y")
        e.xform(T4((0, 0, zc)))
        if sy > 0:
            e.xform(np.diag([1.0, -1.0, 1.0, 1.0]))
            e.F = [f[::-1] for f in e.F]
        mb.merge(e)
    # swivel hub on top of the halo
    hub = [(-19.2, 0.0), (-19.2, 6.0), (-16.9, 6.0), (-16.8, 5.55), (-16.2, 5.55), (-16.1, 6.0),
           (-11.75, 6.0), (-11.2, 5.45), (-11.2, 0.0)]
    hmat = [Y_ANOD, Y_ANOD, Y_DARK, Y_DARK, Y_DARK, Y_ANOD, Y_CUT, Y_ANOD]
    mb.merge(revolve(hub, det["eye_seg"], hmat, axis="z"))
    return mb


def build_slider(det):
    mb = MB()
    sec = rrect(1.2, 4.5, 0.5, cseg=3)
    rings = [[(x, y, z) for x, y in sec] for z in (-12.2, 20.0)]
    mb.merge(loft(rings, 0))
    for k in range(13):
        z = -4.8 + 1.6 * k
        w = 2.5 if k % 4 else 4.4
        q = [(1.2 + 0.03, -w / 2, z - 0.16), (1.2 + 0.03, w / 2, z - 0.16), (1.2 + 0.03, w / 2, z + 0.16),
             (1.2 + 0.03, -w / 2, z + 0.16)]
        mb.face(mb.add(q), 1, d=(1.0, 0.0, 0.0))
    return mb


# --------------------------------------------------------------------------------------
# headband (root frame)
# --------------------------------------------------------------------------------------
H_SHELL, H_ANOD, H_CUT, H_DARK, H_DOT = 0, 1, 2, 3, 4


def band_path(zb, n):
    u = np.linspace(0, math.pi, 6001)
    x = A_X * sp(np.cos(u), BAND_E)
    z = zb + BAND_B * sp(np.sin(u), BAND_E)
    P = np.column_stack([x, np.zeros_like(x), z])
    s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
    L = s[-1]
    si = np.linspace(0, L, n + 1)
    Q = np.column_stack([np.interp(si, s, P[:, k]) for k in range(3)])
    T = np.gradient(Q, axis=0)
    T[0], T[-1] = (0, 0, 1), (0, 0, -1)
    T = unit(T)
    B = np.tile([0.0, 1.0, 0.0], (len(Q), 1))
    N = unit(np.cross(B, T))
    return Q, T, N, si, L


def build_headband(det, zb):
    n = det["band_seg"]
    Q, T, N, si, L = band_path(zb, n)
    cseg = det["band_cseg"]
    rings, Ws = [], []
    for q, nn, s in zip(Q, N, si):
        W = 20.0 + 10.0 * (1 - math.cos(TAU * s / L)) / 2
        Ws.append(W)
        sec = rrect(BAND_T / 2, W / 2, 3.2, cseg=cseg, nside=2)
        sec = np.roll(sec, -int(np.argmin(sec[:, 0] * 1000 + np.abs(sec[:, 1]))), axis=0)   # UV seam on the inner face
        rings.append([q + nn * a + np.array([0.0, 1.0, 0.0]) * b for a, b in sec])
    M = len(rings[0])
    perim = []
    for r in (rings[n // 2],):
        P = np.array(r + [r[0]])
        perim = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
    tile = 6.0
    us = si / tile
    vs = perim / tile
    mb = loft(rings, H_SHELL, uv=(us, vs))
    # anodised slider housings at both band ends
    for sx in (1, -1):
        mb.merge(build_housing(det, sx, zb - HOUSING_H + 0.5))
    # wordmark on the crown, printed in the accent colour
    V2, F2 = text2d("plip", 6.2, FONT_PATH)
    if len(V2):
        s0 = L / 2
        pts = []
        for u, v in V2:
            s = s0 - u
            q = np.array([np.interp(s, si, Q[:, k]) for k in range(3)])
            nn = unit([np.interp(s, si, N[:, k]) for k in range(3)])
            pts.append(q + nn * (BAND_T / 2 + 0.05) + np.array([0.0, v, 0.0]))
        idx = mb.add(pts)
        for f in F2:
            mb.face([idx[i] for i in f], H_DOT, d=(0.0, 0.0, 1.0))
    return mb, (Q, T, N, si, L, Ws)


def build_housing(det, sx, z0):
    cseg = 4
    hx, hy, r = 4.3, 10.45, 3.3
    outer = rrect(hx, hy, r, cseg=cseg, nside=2)
    ins = rrect(hx - 0.3, hy - 0.3, r - 0.3, cseg=cseg, nside=2)
    bot_in = rrect(hx - 0.6, hy - 0.6, r - 0.6, cseg=cseg, nside=2)
    slot = rrect(1.75, 5.0, 0.9, cseg=cseg, nside=2)
    slot_in = rrect(1.38, 4.62, 0.6, cseg=cseg, nside=2)
    zt = z0 + HOUSING_H
    lv = [(ins, zt), (outer, zt - 0.3), (outer, z0 + 0.6), (bot_in, z0), (slot, z0), (slot_in, z0 + 0.32)]
    mats = [H_ANOD, H_ANOD, H_CUT, H_ANOD, H_DARK]
    mb = MB()
    idx = [mb.add([(A_X * sx + x, y, z) for x, y in ring]) for ring, z in lv]
    M = len(outer)
    for i in range(len(lv) - 1):
        for k in range(M):
            k2 = (k + 1) % M
            mb.face((idx[i][k], idx[i][k2], idx[i + 1][k2], idx[i + 1][k]), mats[i])
    mb.face(idx[0], H_ANOD)
    mb.face(idx[-1][::-1], H_DARK)
    return mb


P_LEATHER, P_THREAD = 0, 1
PAD_T, PAD_W, PAD_HALF = 5.6, 24.0, 62.0


def build_pad(det, band):
    Q, T, N, si, L, Ws = band
    n = det["band_seg"]
    s_c = L / 2
    ss = np.linspace(s_c - PAD_HALF, s_c + PAD_HALF, max(24, int(n * 2 * PAD_HALF / L) + 1))
    rings, us = [], []
    cseg = det["band_cseg"] + 1

    def pad_wt(s):
        e = abs(s - s_c) / PAD_HALF
        f = math.sqrt(max(0.0, 1.0 - e ** 8))                 # blunt rounded ends
        return 12.0 + (PAD_W - 12.0) * f, 2.6 + (PAD_T - 2.6) * f

    for s in ss:
        q = np.array([np.interp(s, si, Q[:, k]) for k in range(3)])
        nn = unit([np.interp(s, si, N[:, k]) for k in range(3)])
        w, t = pad_wt(s)
        sec = rrect(t / 2, w / 2, min(2.5, t / 2 - 0.05), cseg=cseg, nside=2)
        sec = np.roll(sec, -int(np.argmax(sec[:, 0] * 1000 - np.abs(sec[:, 1]))), axis=0)   # seam on the hidden top
        nc = -BAND_T / 2 - t / 2 + 0.45
        rings.append([q + nn * (nc + a) + np.array([0.0, 1.0, 0.0]) * b for a, b in sec])
        us.append(s / 14.0)
    P = np.array(rings[len(rings) // 2] + [rings[len(rings) // 2][0]])
    perim = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
    mb = loft(rings, P_LEATHER, uv=(np.array(us), perim / 14.0))
    # stitching along both edges of the underside (follows the tapered ends)
    st = MB()
    s0, s1 = s_c - PAD_HALF + 7.0, s_c + PAD_HALF - 7.0
    count = int((s1 - s0) / 3.25)
    for side in (-1, 1):
        for k in range(count):
            s = s0 + (k + 0.5) * (s1 - s0) / count
            w, t = pad_wt(s)
            q = np.array([np.interp(s, si, Q[:, j]) for j in range(3)])
            nn = unit([np.interp(s, si, N[:, j]) for j in range(3)])
            tt = unit([np.interp(s, si, T[:, j]) for j in range(3)])
            p = q + nn * (-BAND_T / 2 - t + 0.45) + np.array([0.0, 1.0, 0.0]) * side * (w / 2 - 3.3)
            st.merge(lens_stitch(p, tt, -nn, 2.35, 0.3, 0.1, det["stitch_ring"], det["stitch_rings"]))
    mb.merge(st, mat=P_THREAD)
    return mb


# --------------------------------------------------------------------------------------
# assembly
# --------------------------------------------------------------------------------------
def build(detail="web", colorway=DEFAULT_CW, reset=True, coll=None):
    """Build the headphones into the current scene. Returns a dict of the main objects and materials."""
    if reset:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    coll = coll or scene.collection
    det = DETAIL[detail]
    leather_img, plastic_img = make_textures(det)
    mats = make_materials(colorway, leather_img, plastic_img)
    Mt = mats

    z_hb = ZC0 + D_PIV
    zb = z_hb + HOUSING_H - 0.5
    root = make_empty(coll, "Headphones", size=0.05)
    band_mb, band = build_headband(det, zb)
    headband = make_object(coll, "Headband", band_mb, [Mt["shell"], Mt["anod"], Mt["cut"], Mt["dark"], Mt["dot"]],
                           parent=root, sharp_deg=38.0, weighted=True)
    pad = make_object(coll, "Headband_Pad", build_pad(det, band), [Mt["leather"], Mt["thread"]], parent=root,
                      sharp_deg=60.0)
    grille_mb, n_holes = build_grille(det)
    objs = {"root": root, "Headband": headband, "Headband_Pad": pad}
    for side, sx in (("L", 1), ("R", -1)):
        arm = make_empty(coll, f"Arm_{side}", parent=root, loc=(A_X * sx, 0, z_hb))
        ymb = build_yoke(det)
        smb = build_slider(det)
        if sx < 0:
            ymb.mirror_x()
            smb.mirror_x()
        yoke = make_object(coll, f"Yoke_{side}", ymb, [Mt["anod"], Mt["cut"], Mt["steel"], Mt["dark"]],
                           parent=arm, sharp_deg=32.0, weighted=True)
        slider = make_object(coll, f"Slider_{side}", smb, [Mt["steel"], Mt["dark"]], parent=arm, sharp_deg=40.0,
                             weighted=True)
        cup = make_empty(coll, f"Cup_{side}", parent=arm, loc=(0, 0, -D_PIV), rot=(0.0, TILT * sx, 0.0))
        parts = {
            "Shell": (build_shell(det, right=(sx < 0)), [Mt["shell"], Mt["dark"], Mt["fabric"], Mt["steel"], Mt["led"]],
                      38.0, False),
            "Grille": (grille_mb, [Mt["anod"]], 30.0, False),   # hole chamfers (45 deg) stay crisp
            "Dot": (build_dot(det), [Mt["dot"]], 40.0, False),
            "Cushion": (build_cushion(det), [Mt["leather"], Mt["dark"], Mt["thread"]], 50.0, False),
            "Driver": (build_driver(det, side), [Mt["fabric"], Mt["dot"]], 40.0, False),
        }
        for pname, (pmb, pmats, sharp, custom) in parts.items():
            if sx < 0 and pname not in ("Driver",):
                pmb = mirror_copy(pmb)
            objs[f"{pname}_{side}"] = make_object(coll, f"{pname}_{side}", pmb, pmats, parent=cup, sharp_deg=sharp,
                                                  custom=custom)
        objs.update({f"Arm_{side}": arm, f"Yoke_{side}": yoke, f"Slider_{side}": slider, f"Cup_{side}": cup})
    bpy.context.view_layer.update()
    # drop onto z = 0 (origin = bottom centre)
    lo = np.full(3, 1e9)
    hi = np.full(3, -1e9)
    dg = bpy.context.evaluated_depsgraph_get()
    for ob in coll.all_objects if hasattr(coll, "all_objects") else coll.objects:
        if ob.type == "MESH":
            mw = np.array(ob.matrix_world)
            V = np.array([v.co for v in ob.data.vertices])
            W = V @ mw[:3, :3].T + mw[:3, 3]
            lo, hi = np.minimum(lo, W.min(0)), np.maximum(hi, W.max(0))
    dz = -lo[2]
    for nm in ("Headband", "Headband_Pad"):
        objs[nm].data.transform(Matrix.Translation((0, 0, dz)))
    for side in ("L", "R"):
        objs[f"Arm_{side}"].location.z += dz
    bpy.context.view_layer.update()
    dims = hi - lo
    info = dict(detail=detail, holes_per_cup=n_holes, dims_m=tuple(float(v) for v in dims),
                center_xy=(float((lo[0] + hi[0]) / 2), float((lo[1] + hi[1]) / 2)))
    print("HEADPHONES DIMS mm", [round(v * 1000, 1) for v in dims], "center xy mm",
          [round(v * 1000, 2) for v in info["center_xy"]], "holes/cup", n_holes)
    return dict(objs=objs, mats=mats, info=info, det=det)


def mirror_copy(mb):
    c = MB()
    c.merge(mb)
    return c.mirror_x()


# --------------------------------------------------------------------------------------
# Explode animation (one action, one slot per object)
# --------------------------------------------------------------------------------------
EXPLODE = {   # name: (offset mm in parent space, out start, out end, back start, back end)
    "Arm_L": ((0, 0, -15), 6, 24, 60, 80), "Arm_R": ((0, 0, -15), 6, 24, 60, 80),
    "Headband_Pad": ((0, 0, -9), 9, 27, 57, 75),
    "Cushion_L": ((-24, 0, 0), 12, 32, 54, 76), "Cushion_R": ((24, 0, 0), 12, 32, 54, 76),
    "Driver_L": ((-9, 0, 0), 15, 33, 54, 74), "Driver_R": ((9, 0, 0), 15, 33, 54, 74),
    "Grille_L": ((7, 0, 0), 12, 30, 57, 77), "Grille_R": ((-7, 0, 0), 12, 30, 57, 77),
    "Dot_L": ((15, 0, 0), 10, 30, 59, 80), "Dot_R": ((-15, 0, 0), 10, 30, 59, 80),
}
EXPLODE_END = 96


def add_explode(objs, fps=30):
    scene = bpy.context.scene
    scene.render.fps = fps
    scene.frame_start, scene.frame_end = 0, EXPLODE_END
    action = bpy.data.actions.new("Explode")
    for name, (off, o0, o1, b0, b1) in EXPLODE.items():
        ob = objs[name]
        ad = ob.animation_data_create()
        ad.action = action
        if getattr(ad, "action_slot", None) is None and hasattr(action, "slots"):
            ad.action_slot = action.slots.new(id_type="OBJECT", name=name)
        base = ob.location.copy()
        out = base + Vector(off) * MM
        over = base - Vector(off) * MM * 0.07                 # small overshoot when it snaps back
        keys = [(0, base), (o0, base), (o1, out), (b0, out), (b1, over), (min(b1 + 6, EXPLODE_END - 2), base),
                (EXPLODE_END, base)]
        for f, loc in keys:
            ob.location = loc
            ob.keyframe_insert("location", frame=f)
        ob.location = base
    scene.frame_set(0)
    return action


# --------------------------------------------------------------------------------------
# export + KHR_materials_variants post-process
# --------------------------------------------------------------------------------------
def export_glb(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.export_scene.gltf(
        filepath=path, export_format="GLB", export_apply=True, export_yup=True,
        export_cameras=False, export_lights=False, export_animations=True,
        export_animation_mode="ACTIONS", export_merge_animation="ACTION", export_force_sampling=True,
        export_frame_range=False, export_draco_mesh_compression_enable=False, export_materials="EXPORT",
        export_texcoords=True, export_normals=True, export_tangents=False, export_image_format="JPEG",
        export_jpeg_quality=88, export_extras=False,
    )
    add_variants(path)
    print("GLB SIZE:", os.path.getsize(path))


def _read_glb(path):
    with open(path, "rb") as fh:
        data = fh.read()
    jlen = struct.unpack_from("<I", data, 12)[0]
    gl = json.loads(data[20:20 + jlen])
    rest = data[20 + jlen:]
    return gl, rest


def _write_glb(path, gl, rest):
    js = json.dumps(gl, separators=(",", ":")).encode("utf-8")
    js += b" " * ((4 - len(js) % 4) % 4)
    total = 12 + 8 + len(js) + len(rest)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, total))
        fh.write(struct.pack("<I4s", len(js), b"JSON"))
        fh.write(js)
        fh.write(rest)


def add_variants(path):
    gl, rest = _read_glb(path)
    mats = gl["materials"]
    names = [m["name"] for m in mats]
    order = list(COLORWAYS)
    di = order.index(DEFAULT_CW)
    mapping = {}
    for key, mname in CW_KEYS.items():
        if mname not in names:
            continue
        base_i = names.index(mname)
        per = {}
        for vi, cw in enumerate(order):
            if cw == DEFAULT_CW:
                per[vi] = base_i
                continue
            m = json.loads(json.dumps(mats[base_i]))
            m["name"] = f"{mname}_{cw}"
            pbr = m.setdefault("pbrMetallicRoughness", {})
            alpha = pbr.get("baseColorFactor", [1, 1, 1, 1])[3]
            pbr["baseColorFactor"] = [*[round(v, 6) for v in srgb_lin(COLORWAYS[cw][key])], alpha]
            mats.append(m)
            per[vi] = len(mats) - 1
        mapping[base_i] = per
    gl.setdefault("extensions", {})["KHR_materials_variants"] = {"variants": [{"name": cw} for cw in order]}
    used = gl.setdefault("extensionsUsed", [])
    if "KHR_materials_variants" not in used:
        used.append("KHR_materials_variants")
    for mesh in gl["meshes"]:
        for prim in mesh["primitives"]:
            mi = prim.get("material")
            if mi in mapping:
                prim.setdefault("extensions", {})["KHR_materials_variants"] = {
                    "mappings": [{"material": mapping[mi][vi], "variants": [vi]} for vi in sorted(mapping[mi])]}
    _write_glb(path, gl, rest)


# --------------------------------------------------------------------------------------
# studio render (poster + QA), not exported
# --------------------------------------------------------------------------------------
def gpu_cycles(scene):
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dt in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
            try:
                prefs.compute_device_type = dt
                prefs.get_devices()
                if any(d.type == dt for d in prefs.devices):
                    for d in prefs.devices:
                        d.use = d.type == dt
                    scene.cycles.device = "GPU"
                    break
            except Exception:
                continue
    except Exception:
        pass
    print("RENDER DEVICE:", scene.cycles.device)


class Studio:
    def __init__(self, scene, height):
        self.scene = scene
        gpu_cycles(scene)
        scene.cycles.use_denoising = True
        scene.render.film_transparent = True
        # model-viewer 4.x tone-maps with three.js NeutralToneMapping (= Khronos PBR Neutral); rendering the poster
        # with the same transform keeps the colours from jumping when the poster swaps to the live model.
        scene.view_settings.view_transform = "Khronos PBR Neutral"
        scene.view_settings.look = "None"
        scene.view_settings.exposure = -0.5
        world = bpy.data.worlds.new("Studio")
        scene.world = world
        world.use_nodes = True
        wn = world.node_tree.nodes
        bg = wn.get("Background")
        tex = wn.new("ShaderNodeTexCoord")
        sep = wn.new("ShaderNodeSeparateXYZ")
        self.ramp = wn.new("ShaderNodeValToRGB")
        world.node_tree.links.new(tex.outputs["Generated"], sep.inputs[0])
        world.node_tree.links.new(sep.outputs["Z"], self.ramp.inputs["Fac"])
        world.node_tree.links.new(self.ramp.outputs["Color"], bg.inputs["Color"])
        self.ramp.color_ramp.elements[0].position = 0.45
        self.ramp.color_ramp.elements[0].color = (0.004, 0.004, 0.005, 1)
        self.ramp.color_ramp.elements[1].position = 0.92
        self.ramp.color_ramp.elements[1].color = (0.075, 0.075, 0.08, 1)
        bg.inputs["Strength"].default_value = 1.0
        self.center = Vector((0, 0, height * 0.5))
        self.lights = []
        c = self.center
        self.area("Key", c + Vector((0.34, -0.40, 0.40)), 4.6, 0.5)
        self.area("Fill", c + Vector((-0.50, -0.34, 0.12)), 2.2, 0.6, color=(0.92, 0.95, 1.0))
        self.area("Top_Strip", c + Vector((0.02, 0.06, 0.55)), 3.0, 0.7, size_y=0.12)
        self.area("Rim_Back_L", c + Vector((-0.40, 0.42, 0.10)), 22.0, 0.14, size_y=0.55, color=(0.9, 0.95, 1.0))
        self.area("Rim_Back_R", c + Vector((0.45, 0.36, 0.05)), 26.0, 0.14, size_y=0.55, color=(1.0, 0.95, 0.92))
        self.area("Kick_Front", c + Vector((0.05, -0.55, -0.10)), 1.2, 0.7, size_y=0.06)
        self.area("Rim_Low_R", c + Vector((0.55, 0.05, -0.08)), 6.0, 0.08, size_y=0.4)
        cd = bpy.data.cameras.new("Camera")
        cd.clip_start = 0.01
        self.cam = bpy.data.objects.new("Camera", cd)
        scene.collection.objects.link(self.cam)
        scene.camera = self.cam

    def area(self, name, loc, power, size, color=(1, 1, 1), size_y=None):
        ld = bpy.data.lights.new(name, "AREA")
        ld.energy = power
        ld.color = color
        if size_y:
            ld.shape = "RECTANGLE"
            ld.size, ld.size_y = size, size_y
        else:
            ld.size = size
        ob = bpy.data.objects.new(name, ld)
        ob.location = loc
        ob.rotation_euler = (self.center - ob.location).to_track_quat("-Z", "Y").to_euler()
        self.scene.collection.objects.link(ob)
        self.lights.append(ob)
        return ob

    def aim(self, loc, target=None, lens=70):
        target = self.center if target is None else Vector(target)
        self.cam.location = Vector(loc)
        self.cam.rotation_euler = (target - self.cam.location).to_track_quat("-Z", "Y").to_euler()
        self.cam.data.lens = lens

    def render(self, path, res, samples, fmt="PNG", res_y=None):
        sc = self.scene
        sc.render.resolution_x = res
        sc.render.resolution_y = res_y or res
        sc.render.resolution_percentage = 100
        sc.cycles.samples = samples
        sc.render.image_settings.file_format = fmt
        sc.render.image_settings.color_mode = "RGBA"
        if fmt == "WEBP":
            sc.render.image_settings.quality = 92
        sc.render.filepath = path
        bpy.ops.render.render(write_still=True)


def composite_dark(path):
    """QA helper: alpha-over the render onto the site's #0a0a0a background."""
    img = bpy.data.images.load(path)
    px = np.array(img.pixels[:], dtype=np.float32).reshape(-1, 4)
    bgc = np.full(3, 10 / 255, np.float32)
    a = px[:, 3:4]
    px[:, :3] = px[:, :3] * a + bgc * (1 - a)
    px[:, 3] = 1.0
    img.pixels[:] = px.ravel()
    img.filepath_raw = path.replace(".png", "_dark.png")
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def main():
    res = build("web", DEFAULT_CW)
    objs, info = res["objs"], res["info"]
    add_explode(objs)
    tri = {}
    for ob in bpy.context.scene.objects:
        if ob.type == "MESH":
            tri[ob.name] = sum(len(p.vertices) - 2 for p in ob.data.polygons)
    print("TRIS total", sum(tri.values()), sorted(tri.items(), key=lambda kv: -kv[1])[:8])
    export_glb(GLB_PATH)
    if "nopost" in ARGS and "preview" not in ARGS:
        print("DONE")
        return
    H = info["dims_m"][2]
    st = Studio(bpy.context.scene, H)
    HERO = ((0.43, -0.36, 0.205), Vector((0.006, 0.0, H * 0.47)), 80)
    if "nopost" not in ARGS:
        st.aim(*HERO)
        bpy.context.scene.frame_set(0)
        st.render(POSTER_PATH, 1200, 48 if "preview" in ARGS else 160, "WEBP")
        print("POSTER", POSTER_PATH, os.path.getsize(POSTER_PATH))
    if "preview" in ARGS:
        os.makedirs(RENDERS, exist_ok=True)
        c = Vector((0, 0, H * 0.5))
        views = {
            "hero": HERO,
            "front": ((0.0, -0.62, 0.12), c, 70),
            "side": ((0.62, -0.02, 0.11), c, 70),
            "back": ((-0.30, 0.52, 0.20), c, 70),
            "top": ((0.0, -0.08, 0.66), c, 60),
            "low": ((-0.36, -0.42, 0.02), c + Vector((0, 0, -0.01)), 70),
            "grille": ((0.30, -0.12, 0.10), Vector((0.10, -0.005, 0.055)), 90),
            "cushion": ((0.10, -0.24, 0.02), Vector((0.06, -0.01, 0.05)), 90),
        }
        only = [a for a in ARGS if a.startswith("views=")]
        names = only[0][6:].split(",") if only else list(views)
        if "clay" in ARGS:
            clay = principled("Clay", "#b9b6b0", 0.6)
            bpy.context.view_layer.material_override = clay
        tag = "_clay" if "clay" in ARGS else ""
        for nme in names:
            st.aim(*views[nme])
            p = os.path.join(RENDERS, f"{nme}{tag}.png")
            st.render(p, 720, 40)
            composite_dark(p)
        bpy.context.view_layer.material_override = None
        if "looks" in ARGS:   # colour-management comparison on the hero view
            vs = bpy.context.scene.view_settings
            for tag_, vt, lk, ex in (("mhc", "AgX", "AgX - Medium High Contrast", -0.45),
                                     ("punchy", "AgX", "AgX - Punchy", -0.6),
                                     ("neutral", "Khronos PBR Neutral", "None", -0.6)):
                vs.view_transform, vs.look, vs.exposure = vt, lk, ex
                st.aim(*HERO)
                p = os.path.join(RENDERS, f"look_{tag_}.png")
                st.render(p, 600, 32)
                composite_dark(p)
            vs.view_transform, vs.look, vs.exposure = "Khronos PBR Neutral", "None", -0.5
        if "explode" in ARGS:
            bpy.context.scene.frame_set(42)
            st.aim((0.40, -0.40, 0.20), c, 60)
            p = os.path.join(RENDERS, "exploded.png")
            st.render(p, 720, 40)
            composite_dark(p)
            bpy.context.scene.frame_set(0)
        if "ibl" in ARGS:   # rough stand-in for model-viewer's neutral environment: no lamps, soft grey world
            for ob in st.lights:
                ob.hide_render = True
            st.ramp.color_ramp.elements[0].color = (0.2, 0.2, 0.2, 1)
            st.ramp.color_ramp.elements[1].color = (0.85, 0.85, 0.85, 1)
            st.ramp.color_ramp.elements[0].position = 0.3
            bpy.context.scene.view_settings.exposure = 0.0
            st.aim(*HERO)
            p = os.path.join(RENDERS, "ibl.png")
            st.render(p, 720, 40)
            composite_dark(p)
    print("DONE")


if __name__ == "__main__":
    main()
