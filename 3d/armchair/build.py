"""Procedural 70s-revival lounge armchair for the portfolio viewer (furniture web/AR model).

Run from the repo root (renders and the AO bake use the GPU, so wrap it in the shared GPU slot):
  blender -b --factory-startup -P 3d/armchair/build.py              # build + AO bake + export + poster
  blender -b --factory-startup -P 3d/armchair/build.py -- preview    # + QA renders into 3d/armchair/renders/
  blender -b --factory-startup -P 3d/armchair/build.py -- nopost     # export only (no poster render)
  extra flags: nobake (skip the AO bake, fast look-dev), clay (clay QA render), views=hero,front,...

Design: a low horseshoe tub of channel-tufted terracotta wide-wale corduroy (14 chunky channels whose seams pull
the top line into a soft wave that rises from the arm fronts to the back), piped arm fronts, a loose box seat
cushion with a welt, all sitting in a solid oak tray with a bullnose rim on a recessed plinth.

Contract with the website / AR:
  real scale in metres (0.840 W x 0.829 D x 0.683 H, seat ~0.34 m), origin on the floor at the centre of the oak
  footprint, front toward -Y in Blender (+Z in glTF), Principled BSDF only (corduroy with KHR_materials_sheen,
  oiled oak), ambient occlusion baked to a second UV set (glTF occlusionTexture on TEXCOORD_1), single-sided
  materials with verified outward normals, no cameras or lights exported, no Draco/meshopt. Two meshes under the
  `Armchair` root: `Armchair_Upholstery` and `Armchair_OakBase`. The poster is rendered in Cycles with the
  Khronos PBR Neutral view transform (the tone mapping <model-viewer> uses) so it matches the live model.

Generators work in centimetres (meshes are written in metres). Blender is Z-up while building.
Everything is generated from an empty scene, so the script is idempotent.
"""
import bpy
import bmesh
import math
import os
import sys

import numpy as np
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
RENDERS = os.path.join(HERE, "renders")
TEXDIR = os.path.join(RENDERS, "textures")          # intermediate maps (embedded in the GLB; gitignored)
GLB_PATH = os.path.join(ROOT, "public", "models", "armchair.glb")
POSTER_PATH = os.path.join(ROOT, "public", "models", "armchair.webp")
BLEND_PATH = os.path.join(HERE, "armchair.blend")
CM = 0.01
os.makedirs(TEXDIR, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.name = "Armchair"
scene.unit_settings.system = "METRIC"
COL = scene.collection

# --------------------------------------------------------------------------------------------------
# dimensions (cm)
# --------------------------------------------------------------------------------------------------
A_T, B_T = 42.0, 41.0          # tray half width / half depth -> 84 x 82 cm footprint
NB_T, NF_T = 2.3, 4.2          # superellipse exponents: round back, squarer front
RIM_T = 2.75                   # oak rim wall thickness
RIM_TOP = 13.5                 # rim top height
FLOOR_Z = 9.0                  # tray floor (top face)
TRAY_BOT = 3.0                 # underside of the tray
PLINTH_IN = 5.5                # recessed plinth inset
CLEAR = 0.1                    # clearance between the rim and the upholstery base contour

Y_ARM = -31.0                  # the channelled shell ends here at the front of each arm
H_BACK, H_FRONT = 68.5, 48.5   # top line rises continuously from the arm fronts to the back centre
Z_BOT = 8.8                    # upholstery bottoms sit 2 mm into the tray floor
Z_SEAT = 33.0                  # reference level for the inner faces
Z_EDGE = 30.5                  # seat cushion top seam (welt) height -> low lounge seat (~34 cm)
N_SEAMS = 14                   # channel seams on the shell (even: a full channel sits on the centre line)
TILE = 4.0                     # corduroy texture repeat (cm)
D_WALL, D_TOP, D_IN = 2.7, 2.5, 2.2   # channel depth on the outer wall, over the top roll, on the inner face
GAMMA = 0.38                   # channel cross-section fullness (lower = rounder tubes, steeper seams)
NV = 60                        # rows along the shell profile
RNG = np.random.default_rng(1974)


def smoothstep(e0, e1, x):
    t = np.clip((np.asarray(x, float) - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def unit(v):
    v = np.asarray(v, float)
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def srgb_to_lin(c):
    c = np.asarray(c, float)
    return np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)


def lin_to_srgb(c):
    c = np.clip(np.asarray(c, float), 0.0, 1.0)
    return np.where(c > 0.0031308, 1.055 * c ** (1 / 2.4) - 0.055, 12.92 * c)


def hexlin(h):
    h = h.lstrip("#")
    return srgb_to_lin(np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]))


# --------------------------------------------------------------------------------------------------
# polylines
# --------------------------------------------------------------------------------------------------
class Polyline:
    def __init__(self, P, closed=False):
        P = np.asarray(P, float)
        self.closed = closed
        self.Q = np.vstack([P, P[:1]]) if closed else P
        d = np.linalg.norm(np.diff(self.Q, axis=0), axis=1)
        self.c = np.concatenate([[0.0], np.cumsum(d)])
        self.L = float(self.c[-1])

    def at(self, s):
        s = np.asarray(s, float)
        s = np.mod(s, self.L) if self.closed else np.clip(s, 0.0, self.L)
        i = np.clip(np.searchsorted(self.c, s, side="right") - 1, 0, len(self.c) - 2)
        f = (s - self.c[i]) / np.maximum(self.c[i + 1] - self.c[i], 1e-12)
        return self.Q[i] + f[..., None] * (self.Q[i + 1] - self.Q[i])

    def tangent(self, s, h=0.6):
        return unit(self.at(np.asarray(s) + h) - self.at(np.asarray(s) - h))


def resample(P, n, closed=False, weights=None):
    """Resample a polyline to n points by (optionally weighted per segment) arc length."""
    P = np.asarray(P, float)
    Q = np.vstack([P, P[:1]]) if closed else P
    seg = np.linalg.norm(np.diff(Q, axis=0), axis=1)
    if weights is not None:
        seg = seg * np.asarray(weights, float)
    c = np.concatenate([[0.0], np.cumsum(seg)])
    t = np.linspace(0.0, c[-1], n, endpoint=not closed)
    i = np.clip(np.searchsorted(c, t, side="right") - 1, 0, len(c) - 2)
    f = (t - c[i]) / np.maximum(c[i + 1] - c[i], 1e-12)
    return Q[i] + f[:, None] * (Q[i + 1] - Q[i])


def closed_normals(P):
    """Outward normals of a CCW closed 2D polyline."""
    T = unit(np.roll(P, -1, axis=0) - np.roll(P, 1, axis=0))
    return np.column_stack([T[:, 1], -T[:, 0]])


def superellipse(A, Bb, Bf, nb, nf, n_out=2400):
    th = np.linspace(0.0, 2 * np.pi, 20000, endpoint=False) + np.pi / 2   # start at the back centre, CCW
    c, s = np.cos(th), np.sin(th)
    n = np.where(s >= 0, nb, nf)
    B = np.where(s >= 0, Bb, Bf)
    x = A * np.sign(c) * np.abs(c) ** (2 / n)
    y = B * np.sign(s) * np.abs(s) ** (2 / n)
    return resample(np.column_stack([x, y]), n_out, closed=True)


def bezier(p0, p1, p2, p3, n=80):
    t = np.linspace(0.0, 1.0, n)[:, None]
    return ((1 - t) ** 3) * p0 + 3 * ((1 - t) ** 2) * t * p1 + 3 * (1 - t) * (t ** 2) * p2 + (t ** 3) * p3


def gauss_smooth_closed(P, sigma_pts):
    k = int(3 * sigma_pts) + 1
    w = np.exp(-0.5 * (np.arange(-k, k + 1) / sigma_pts) ** 2)
    w /= w.sum()
    out = np.zeros_like(P)
    for o, wi in zip(range(-k, k + 1), w):
        out += wi * np.roll(P, o, axis=0)
    return out


# --------------------------------------------------------------------------------------------------
# textures (numpy, tileable)
# --------------------------------------------------------------------------------------------------
def fft_noise(shape, sigma, rng, aniso=(1.0, 1.0)):
    """Tileable gaussian-filtered noise, zero mean / unit std. sigma in px, aniso scales (rows, cols)."""
    h, w = shape
    white = rng.standard_normal((h, w))
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.fftfreq(w)[None, :]
    filt = np.exp(-2 * np.pi ** 2 * ((fx * sigma * aniso[1]) ** 2 + (fy * sigma * aniso[0]) ** 2))
    out = np.real(np.fft.ifft2(np.fft.fft2(white) * filt))
    out -= out.mean()
    return out / (out.std() + 1e-9)


def save_jpeg(name, rgb, quality=90, non_color=False):
    """rgb: (h, w, 3) floats already encoded as they must be stored (sRGB for colour, raw for data).
    Row 0 is the bottom of the image (Blender order). Returns the loaded file image."""
    h, w = rgb.shape[:2]
    path = os.path.join(TEXDIR, name + ".jpg")
    tmp = bpy.data.images.new(name + "_tmp", w, h, alpha=False, float_buffer=False)
    px = np.ones((h, w, 4), np.float32)
    px[..., :3] = np.clip(rgb, 0.0, 1.0)
    tmp.pixels.foreach_set(px.ravel())
    tmp.filepath_raw = path
    tmp.file_format = "JPEG"
    tmp.save(quality=quality)
    bpy.data.images.remove(tmp)
    img = bpy.data.images.load(path, check_existing=False)
    img.name = name
    if non_color:
        img.colorspace_settings.name = "Non-Color"
    return img


CORD_RES, WALES = 512, 12          # 4 cm tile, 12 wales -> 3.3 mm wide wale
CORD_BASE = "#a04d31"              # terracotta (sRGB)


def corduroy_maps():
    rng = np.random.default_rng(11)
    r = CORD_RES
    x = (np.arange(r) + 0.5) / r
    X = np.broadcast_to(x[None, :], (r, r))          # across the wales (U)
    wob = 0.02 * fft_noise((r, r), 30, rng, aniso=(4.0, 0.25))
    ph = X * WALES + wob
    k = np.floor(ph).astype(int) % WALES
    f = ph - np.floor(ph)
    hv = 1.0 + 0.07 * rng.standard_normal(WALES)
    ridge = (np.sin(np.pi * f) ** 0.62) * hv[k]
    pile = fft_noise((r, r), 1.1, rng, aniso=(6.0, 0.7))           # fibres, long along the wale (V)
    mott = fft_noise((r, r), 60, rng)
    height = 0.5 * ridge + 0.035 * pile * (0.4 + ridge)             # mm
    px = 40.0 / r
    dx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) / (2 * px)
    dy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) / (2 * px)
    n = unit(np.stack([-dx, -dy, np.ones_like(dx)], axis=-1))
    nrm = n * 0.5 + 0.5
    base = hexlin(CORD_BASE)
    shade = (0.56 + 0.44 * np.clip(ridge, 0, 1) ** 0.8) * (1.0 + 0.035 * pile) * (1.0 + 0.025 * mott)
    col = lin_to_srgb(base[None, None, :] * shade[..., None])
    return save_jpeg("T_Corduroy_BaseColor", col, 90), save_jpeg("T_Corduroy_Normal", nrm, 88, non_color=True)


OAK_RES = (1024, 512)              # rows across the grain x columns along it (grain tolerates less along)
OAK_V_CM = 24.0                    # texture height across the grain (cm); along-grain length set per mesh


def oak_map():
    """Natural oiled white oak, rift-sawn look (the rim is bent, so the grain runs along it)."""
    rng = np.random.default_rng(23)
    r, c = OAK_RES
    an = c / r                                       # pixel aspect correction (columns span more wood)
    # growth rings of wandering width: integrate a random positive rate (keeps the tile periodic)
    rate = 1.0 + 0.5 * fft_noise((r, 1), 9, rng)[:, 0] + 0.35 * fft_noise((r, 1), 70, rng)[:, 0]
    rate = np.clip(rate, 0.3, None)
    cum = np.cumsum(rate)
    cum = np.concatenate([[0.0], cum[:-1]]) / cum[-1]          # row -> [0, 1): wraps to exactly one period
    rings = 70
    warp = 1.1 * fft_noise((r, c), 48, rng, aniso=(1.0, 6.0 * an)) + 0.3 * fft_noise((r, c), 10, rng, aniso=(1.0, 5.0 * an))
    ph = cum[:, None] * rings + warp
    fr = ph - np.floor(ph)
    late = smoothstep(0.5, 0.9, fr) * (1 - smoothstep(0.95, 1.0, fr))
    pores_n = fft_noise((r, c), 0.9, rng, aniso=(1.0, 7.0 * an))
    pores = (pores_n > 1.15) * (1 - smoothstep(0.0, 0.2, fr)) * 0.8 + (pores_n > 2.0) * 0.3
    fleck_n = fft_noise((r, c), 2.6, rng, aniso=(1.0, 4.0 * an))
    fleck = smoothstep(1.9, 2.5, fleck_n)
    big = fft_noise((r, c), 120, rng, aniso=(1.0, 3.0 * an))
    streak = fft_noise((r, c), 22, rng, aniso=(1.0, 8.0 * an))
    early = hexlin("#c49c70")
    latec = hexlin("#a07850")
    pore_c = hexlin("#765434")
    fleck_c = hexlin("#d6b78f")
    col = early[None, None] * (1 - late[..., None]) + latec[None, None] * late[..., None]
    pa = np.clip(pores, 0, 1)[..., None] * 0.5
    col = col * (1 - pa) + pore_c[None, None] * pa
    col = col * (1 - 0.3 * fleck[..., None]) + fleck_c[None, None] * 0.3 * fleck[..., None]
    col = col * (1.0 + 0.045 * big[..., None] + 0.025 * streak[..., None])
    return save_jpeg("T_Oak_BaseColor", lin_to_srgb(col), 87)


# --------------------------------------------------------------------------------------------------
# materials (Principled BSDF only)
# --------------------------------------------------------------------------------------------------
def gltf_output_group():
    name = "glTF Material Output"
    if name in bpy.data.node_groups:
        return bpy.data.node_groups[name]
    ng = bpy.data.node_groups.new(name, "ShaderNodeTree")
    ng.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    ng.nodes.new("NodeGroupOutput")
    ng.nodes.new("NodeGroupInput")
    return ng


def new_material(name):
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:
        pass
    m.use_backface_culling = True          # single-sided in glTF: normals must be (and are) outward
    return m, m.node_tree.nodes, m.node_tree.links, m.node_tree.nodes.get("Principled BSDF")


def corduroy_material(col_img, nrm_img):
    m, nodes, links, b = new_material("Corduroy_Terracotta")
    uv = nodes.new("ShaderNodeUVMap")
    uv.uv_map = "UV_Fabric"
    tc = nodes.new("ShaderNodeTexImage")
    tc.image = col_img
    tn = nodes.new("ShaderNodeTexImage")
    tn.image = nrm_img
    nm = nodes.new("ShaderNodeNormalMap")
    nm.uv_map = "UV_Fabric"
    nm.inputs["Strength"].default_value = 1.0
    links.new(uv.outputs["UV"], tc.inputs["Vector"])
    links.new(uv.outputs["UV"], tn.inputs["Vector"])
    links.new(tc.outputs["Color"], b.inputs["Base Color"])
    links.new(tn.outputs["Color"], nm.inputs["Color"])
    links.new(nm.outputs["Normal"], b.inputs["Normal"])
    b.inputs["Roughness"].default_value = 0.86
    b.inputs["Specular IOR Level"].default_value = 0.3
    b.inputs["Sheen Weight"].default_value = 1.0          # glTF: sheenColorFactor = Sheen Tint
    b.inputs["Sheen Roughness"].default_value = 0.55
    b.inputs["Sheen Tint"].default_value = (0.34, 0.18, 0.12, 1.0)
    m.diffuse_color = (*hexlin(CORD_BASE), 1.0)
    return m


def oak_material(col_img):
    m, nodes, links, b = new_material("Oak_Oiled")
    uv = nodes.new("ShaderNodeUVMap")
    uv.uv_map = "UV_Wood"
    tc = nodes.new("ShaderNodeTexImage")
    tc.image = col_img
    links.new(uv.outputs["UV"], tc.inputs["Vector"])
    links.new(tc.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.46
    b.inputs["Specular IOR Level"].default_value = 0.5
    m.diffuse_color = (*hexlin("#c8a074"), 1.0)
    return m


# --------------------------------------------------------------------------------------------------
# mesh assembly: grid patches with per-corner UVs, packed AO islands
# --------------------------------------------------------------------------------------------------
class Patch:
    """Structured grid P (nu, nv, 3) in cm. uv0 per vertex (nu, nv, 2) or per face corner (nu-1, nv-1, 4, 2),
    already divided by the texture tile. lu/lv: per-vertex local island coordinates (cm) for the AO atlas."""

    def __init__(self, P, uv0, lu, lv, ao_scale=1.0, flip=False, name=""):
        self.P, self.uv0, self.lu, self.lv = P, uv0, lu * ao_scale, lv * ao_scale
        self.flip, self.name = flip, name


class NGon:
    def __init__(self, pts, uv0, lu, lv, ao_scale=1.0, name=""):
        self.P, self.uv0, self.lu, self.lv = pts, uv0, lu * ao_scale, lv * ao_scale
        self.name = name


def arc_coords(P):
    """Average cumulative arc length along u and v of a grid (cm) -> per-vertex lu, lv."""
    du = np.linalg.norm(np.diff(P, axis=0), axis=2).mean(axis=1)
    dv = np.linalg.norm(np.diff(P, axis=1), axis=2).mean(axis=0)
    cu = np.concatenate([[0.0], np.cumsum(du)])
    cv = np.concatenate([[0.0], np.cumsum(dv)])
    return np.broadcast_to(cu[:, None], P.shape[:2]).copy(), np.broadcast_to(cv[None, :], P.shape[:2]).copy()


def corner_view(A):
    """Per-vertex grid array (nu, nv, ...) -> per-face corners (nu-1, nv-1, 4, ...) in quad order."""
    return np.stack([A[:-1, :-1], A[1:, :-1], A[1:, 1:], A[:-1, 1:]], axis=2)


def pack_atlas(islands, res, margin_px=6):
    """Shelf-pack rectangular islands [(w, h)] into a square atlas. Returns placements and atlas size S (cm)."""
    total = sum(w * h for w, h in islands)
    S = math.sqrt(total / 0.8)
    order = sorted(range(len(islands)), key=lambda i: -min(islands[i]))
    while True:
        m = margin_px / res * S
        place = [None] * len(islands)
        x = y = shelf_h = 0.0
        ok = True
        for i in order:
            w, h = islands[i]
            rot = w < h                        # lay islands flat (long side horizontal)
            if rot:
                w, h = h, w
            if w + 2 * m > S:
                ok = False
                break
            if x + w + 2 * m > S:
                x, y, shelf_h = 0.0, y + shelf_h, 0.0
            if y + h + 2 * m > S:
                ok = False
                break
            place[i] = (x + m, y + m, rot)
            x += w + 2 * m
            shelf_h = max(shelf_h, h + 2 * m)
        if ok:
            return place, S
        S *= 1.03


def build_object(name, parts, mat, ao_res, uv0_name):
    """Assemble patches into one mesh with UV0 (texture) and UV_AO (packed, unique) layers."""
    V, F, UV0, LU, LV, ISL = [], [], [], [], [], []
    islands = []
    nverts = 0
    # first pass: split long islands into chunks so the atlas packs well
    total = sum(float(p.lu.max() * p.lv.max()) for p in parts)
    s_guess = math.sqrt(total / 0.8)
    for p in parts:
        if isinstance(p, NGon):
            n = len(p.P)
            V.append(p.P)
            F.append([list(range(nverts, nverts + n))])
            UV0.append([p.uv0])
            LU.append([p.lu])
            LV.append([p.lv])
            islands.append((float(p.lu.max() - p.lu.min()) + 1e-3, float(p.lv.max() - p.lv.min()) + 1e-3))
            ISL.append([len(islands) - 1])
            LU[-1] = [p.lu - p.lu.min()]
            LV[-1] = [p.lv - p.lv.min()]
            nverts += n
            continue
        P = p.P
        nu, nv = P.shape[:2]
        idx = np.arange(nu * nv).reshape(nu, nv) + nverts
        quads = corner_view(idx)                                     # (nu-1, nv-1, 4)
        uv0c = p.uv0 if p.uv0.ndim == 4 else corner_view(p.uv0)
        luc, lvc = corner_view(p.lu), corner_view(p.lv)
        if p.flip:
            quads = quads[..., ::-1]
            uv0c = uv0c[:, :, ::-1]
            luc, lvc = luc[..., ::-1], lvc[..., ::-1]
        W = float(p.lu.max())
        H = float(p.lv.max())
        k = max(1, int(math.ceil(W / (0.96 * s_guess))))
        face_lu = luc.mean(axis=2)
        chunk = np.minimum((face_lu / (W / k)).astype(int), k - 1)
        base = len(islands)
        for c in range(k):
            islands.append((W / k + 1e-3, H + 1e-3))
        luc = luc - chunk[..., None] * (W / k)
        V.append(P.reshape(-1, 3))
        F.append(quads.reshape(-1, 4).tolist())
        UV0.append(list(uv0c.reshape(-1, 4, 2)))
        LU.append(list(luc.reshape(-1, 4)))
        LV.append(list(lvc.reshape(-1, 4)))
        ISL.append(list((base + chunk).reshape(-1)))
        nverts += nu * nv
    place, S = pack_atlas(islands, ao_res)
    verts = np.vstack(V) * CM
    faces, uv0_l, uv1_l = [], [], []
    for fl, ul, lul, lvl, il in zip(F, UV0, LU, LV, ISL):
        for f, u0, lu, lv, isl in zip(fl, ul, lul, lvl, il):
            x0, y0, rot = place[isl]
            lu = np.asarray(lu, float)
            lv = np.asarray(lv, float)
            if rot:
                lu, lv = lv, islands[isl][0] - lu
            faces.append(f)
            uv0_l.append(np.asarray(u0, float).reshape(-1, 2))
            uv1_l.append(np.column_stack([(x0 + lu) / S, (y0 + lv) / S]))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts.tolist(), [], faces)
    uv0 = me.uv_layers.new(name=uv0_name)
    uv1 = me.uv_layers.new(name="UV_AO")
    uv0.data.foreach_set("uv", np.vstack(uv0_l).ravel())
    uv1.data.foreach_set("uv", np.vstack(uv1_l).ravel())
    me.uv_layers.active = uv0
    try:
        me.uv_layers[uv0_name].active_render = True
    except Exception:
        pass
    me.materials.append(mat)
    # weld duplicated seam columns of closed sweeps (UVs stay split per corner)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=2e-6)
    bm.to_mesh(me)
    bm.free()
    me.shade_smooth()
    ob = bpy.data.objects.new(name, me)
    COL.objects.link(ob)
    tris = sum(len(p.vertices) - 2 for p in me.polygons)
    print(f"MESH {name}: verts {len(me.vertices)} faces {len(me.polygons)} tris {tris} atlas {S:.1f} cm")
    return ob


def oriented(P, ref, flip_if_neg=True):
    """True if the grid's u x v normals point along the per-vertex reference vectors ref (mostly)."""
    Pu = np.gradient(P, axis=0)
    Pv = np.gradient(P, axis=1)
    n = np.cross(Pu, Pv)
    return float(np.sum(n * ref)) > 0


# --------------------------------------------------------------------------------------------------
# plan contours
# --------------------------------------------------------------------------------------------------
TRAY = superellipse(A_T, B_T, B_T, NB_T, NF_T)
TRAY_N = closed_normals(TRAY)
SHELL_C = TRAY - (RIM_T + CLEAR) * TRAY_N
SHELL_C = resample(SHELL_C, 2400, closed=True)


def extract_back_arc(P, y_cut):
    """From a CCW contour starting at the back centre: the open arc right-front -> back -> left-front."""
    n = len(P)
    i = 0
    while P[(i - 1) % n][1] >= y_cut:
        i -= 1
    j = 0
    while P[(j + 1) % n][1] >= y_cut:
        j += 1
    pts = P[[k % n for k in range(i, j + 1)]]
    a, b = P[(i - 1) % n], P[i % n]
    start = a + (y_cut - a[1]) / (b[1] - a[1]) * (b - a)
    a, b = P[j % n], P[(j + 1) % n]
    end = a + (y_cut - a[1]) / (b[1] - a[1]) * (b - a)
    return np.vstack([start, pts, end])


PATH = Polyline(extract_back_arc(SHELL_C, Y_ARM))
L_PATH = PATH.L
W_CH = L_PATH / N_SEAMS
print(f"PATH length {L_PATH:.1f} cm, channel width {W_CH:.2f} cm")

# --------------------------------------------------------------------------------------------------
# shell (back + arms): profile swept along the path, channel seams pulled in along the normal
# --------------------------------------------------------------------------------------------------
T_FULL = np.array([0.0, 0.035, 0.11, 0.22, 0.36, 0.5, 0.64, 0.78, 0.89, 0.965])
cols = []
for t in T_FULL[T_FULL >= 0.5]:
    cols.append((W_CH * (t - 0.5), t, 0))
for k in range(1, N_SEAMS):
    s0 = W_CH * 0.5 + (k - 1) * W_CH
    for t in T_FULL:
        cols.append((s0 + t * W_CH, t, k))
s0 = W_CH * 0.5 + (N_SEAMS - 1) * W_CH
for t in T_FULL[T_FULL <= 0.5]:
    cols.append((s0 + t * W_CH, t, N_SEAMS))
COL_S = np.array([c[0] for c in cols])
COL_T = np.array([c[1] for c in cols])
COL_R = np.array([c[2] for c in cols])
NCOL = len(cols)
P2 = PATH.at(COL_S)
T2 = PATH.tangent(COL_S)
T2[0] = unit(PATH.at(0.8) - PATH.at(0.0))                    # one-sided at the arm-front ends
T2[-1] = unit(PATH.at(L_PATH) - PATH.at(L_PATH - 0.8))
N2 = np.column_stack([T2[:, 1], -T2[:, 0]])
BETA = smoothstep(-2.0, 37.0, P2[:, 1])
_tH = np.clip((P2[:, 1] - Y_ARM) / (P2[:, 1].max() - Y_ARM), 0.0, 1.0)
HC = H_FRONT + (H_BACK - H_FRONT) * _tH ** 1.7               # one continuous sweep, flat at the arm fronts
TT = 14.0 + 3.0 * BETA                  # thickness over the top roll
TB = 14.4 + 8.0 * BETA                  # thickness at seat level (recline of the back)
LEAN = 0.022 + 0.06 * BETA              # the back leans out over the tray like a reclined bucket
LUMBAR = 1.3 * BETA
BULGE = 1.1


def shell_profile(H, Tt, Tb, lean, lumbar):
    """Dense (n, z) polyline outer-bottom -> top roll -> inner-bottom, plus segment weights and key indices."""
    k = 0.62
    Rv = 0.52 * Tt
    z_sh = H - Rv
    n_o = lean * (z_sh - RIM_TOP) + 0.15
    n_c = n_o - Tt / 2
    n_i = n_o - Tt
    n_s = lean * (Z_SEAT - RIM_TOP) + 0.6 - Tb
    zb = 25.0
    K0 = np.array([-0.6, Z_BOT])
    K1 = np.array([lean * (zb - RIM_TOP) + BULGE, zb])
    K2 = np.array([n_o, z_sh])
    K3 = np.array([n_c, H])
    K4 = np.array([n_i, z_sh])
    K6 = np.array([n_s, Z_SEAT])
    K7 = np.array([n_s - 0.3, Z_BOT])
    t0 = unit([0.06, 1.0])
    t1 = unit([lean, 1.0])
    t2 = np.array([0.0, 1.0])
    t3 = np.array([-1.0, 0.0])
    t4 = unit(K6 - K4)
    t7 = unit([-0.02, -1.0])
    segs = []
    h = np.linalg.norm(K1 - K0) / 3
    segs.append(bezier(K0, K0 + t0 * h, K1 - t1 * h, K1))
    h = np.linalg.norm(K2 - K1) / 3
    segs.append(bezier(K1, K1 + t1 * h, K2 - t2 * h, K2))
    segs.append(bezier(K2, K2 + t2 * k * Rv, K3 - t3 * k * Tt / 2, K3))
    segs.append(bezier(K3, K3 + t3 * k * Tt / 2, K4 - t4 * k * Rv, K4))
    h = np.linalg.norm(K6 - K4) / 3
    off = np.array([-lumbar / 0.75, 0.0])
    segs.append(bezier(K4, K4 + t4 * h + off, K6 - t4 * h + off * 0.6, K6))
    h = np.linalg.norm(K7 - K6) / 3
    segs.append(bezier(K6, K6 + t4 * h, K7 - t7 * h, K7))
    dens = [0.85, 1.0, 1.9, 1.9, 1.05, 0.4]
    pts, wts, keys = [segs[0][:1]], [], [0]
    for sg, d in zip(segs, dens):
        pts.append(sg[1:])
        wts.extend([d] * (len(sg) - 1))
        keys.append(sum(len(p) for p in pts) - 1)
    return np.vstack(pts), np.array(wts), keys


def resample_profile(pts, wts, keys, n):
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1) * wts
    c = np.concatenate([[0.0], np.cumsum(seg)])
    t = np.linspace(0.0, c[-1], n)
    i = np.clip(np.searchsorted(c, t, side="right") - 1, 0, len(c) - 2)
    f = (t - c[i]) / np.maximum(c[i + 1] - c[i], 1e-12)
    out = pts[i] + f[:, None] * (pts[i + 1] - pts[i])
    key_rows = [int(round(c[k] / c[-1] * (n - 1))) for k in keys]
    return out, key_rows


BASE = np.zeros((NCOL, NV + 1, 3))
DEPTH = np.zeros((NCOL, NV + 1))
PROF = []
for ci in range(NCOL):
    pts, wts, keys = shell_profile(HC[ci], TT[ci], TB[ci], LEAN[ci], LUMBAR[ci])
    prof, krow = resample_profile(pts, wts, keys, NV + 1)
    PROF.append((pts, keys))
    BASE[ci] = np.column_stack([P2[ci, 0] + prof[:, 0] * N2[ci, 0], P2[ci, 1] + prof[:, 0] * N2[ci, 1], prof[:, 1]])
    z = prof[:, 1]
    crown = krow[3]
    z_sh = HC[ci] - 0.52 * TT[ci]
    roll = smoothstep(z_sh - 6.0, HC[ci], z)
    d = np.where(np.arange(NV + 1) <= crown, D_WALL + (D_TOP - D_WALL) * roll,
                 (D_IN + (D_TOP - D_IN) * roll) * smoothstep(Z_SEAT + 1.0, Z_SEAT + 7.0, z))
    DEPTH[ci] = d
    if ci == 0:
        KEYROWS = krow

# base surface normals (u x v points outward: checked against the path normal on the outer wall)
Pu = np.gradient(BASE, axis=0)
Pv = np.gradient(BASE, axis=1)
NRM = unit(np.cross(Pu, Pv))
_outer = NRM[:, 2:KEYROWS[2] - 2, :2]
SHELL_FLIP = float(np.sum(_outer * N2[:, None, :])) < 0
if SHELL_FLIP:
    NRM = -NRM
print("SHELL u x v outward:", not SHELL_FLIP)
# channel puff: per-channel fullness, per-seam depth variation (continuous across seams)
gam = GAMMA * (1.0 + 0.08 * RNG.standard_normal(N_SEAMS + 1))
extra = 0.22 * RNG.standard_normal(N_SEAMS + 1)
seam_f = 1.0 + 0.07 * RNG.standard_normal(N_SEAMS)
seam_s = W_CH * 0.5 + np.arange(N_SEAMS) * W_CH
depth_mul = np.interp(COL_S, seam_s, seam_f)
puff = (4.0 * COL_T * (1.0 - COL_T)) ** gam[COL_R]
disp = -DEPTH * depth_mul[:, None] * (1.0 - puff[:, None]) + extra[COL_R][:, None] * (puff[:, None] ** 2) * smoothstep(
    0.0, 1.0, DEPTH / D_WALL)
SHELL = BASE + disp[..., None] * NRM
SNRM = unit(np.cross(np.gradient(SHELL, axis=0), np.gradient(SHELL, axis=1))) * (-1.0 if SHELL_FLIP else 1.0)

# UV0: each channel is its own strip of corduroy (wales run along the channel), physical scale
du = np.linalg.norm(np.diff(SHELL, axis=0), axis=2)                       # (ncol-1, nv+1)
Su = np.vstack([np.zeros((1, NV + 1)), np.cumsum(du, axis=0)])
dv = np.linalg.norm(np.diff(SHELL, axis=1), axis=2)
Sv = np.hstack([np.zeros((NCOL, 1)), np.cumsum(dv, axis=1)])
center_col = {}
for r in range(N_SEAMS + 1):
    idxs = np.where(COL_R == r)[0]
    center_col[r] = idxs[np.argmin(np.abs(COL_T[idxs] - 0.5))]
ch_off = RNG.uniform(0, 1, N_SEAMS + 1) * TILE
face_r = COL_R[:-1]
uv_shell = np.zeros((NCOL - 1, NV, 4, 2))
for fi in range(NCOL - 1):
    r = face_r[fi]
    cc = center_col[r]
    for corner, (di, dj) in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
        i, j = fi + di, np.arange(NV) + dj
        uv_shell[fi, :, corner, 0] = (Su[i, j] - Su[cc, j] + ch_off[r]) / TILE
        uv_shell[fi, :, corner, 1] = Sv[i, j] / TILE
lu, lv = arc_coords(SHELL)
PARTS_U = [Patch(SHELL, uv_shell, lu, lv, flip=SHELL_FLIP, name="shell")]


# --------------------------------------------------------------------------------------------------
# arm front panels (Coons patch bulging forward) + welts
# --------------------------------------------------------------------------------------------------
def coons(top, bottom, left, right):
    na, nb = len(top), len(left)
    a = np.linspace(0, 1, na)[:, None, None]
    b = np.linspace(0, 1, nb)[None, :, None]
    Lc = (1 - b) * top[:, None, :] + b * bottom[:, None, :]
    Lr = (1 - a) * left[None, :, :] + a * right[None, :, :]
    Bc = ((1 - a) * (1 - b) * top[0] + a * (1 - b) * top[-1] + (1 - a) * b * bottom[0] + a * b * bottom[-1])
    return Lc + Lr - Bc


def rmf(C, closed=False):
    if closed:
        T = unit(np.roll(C, -1, 0) - np.roll(C, 1, 0))
    else:
        T = unit(np.gradient(C, axis=0))
    ref = np.array([0.0, 0.0, 1.0]) if abs(T[0, 2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    N = np.zeros_like(C)
    N[0] = unit(np.cross(np.cross(T[0], ref), T[0]))
    for i in range(1, len(C)):
        v = N[i - 1] - np.dot(N[i - 1], T[i]) * T[i]
        N[i] = unit(v)
    B = np.cross(T, N)
    if closed:   # distribute the closing twist
        v = N[-1] - np.dot(N[-1], T[0]) * T[0]
        ang = math.atan2(np.dot(np.cross(unit(v), N[0]), T[0]), np.dot(unit(v), N[0]))
        a = np.linspace(0, ang, len(C))[:, None]
        N, B = N * np.cos(a) + B * np.sin(a), B * np.cos(a) - N * np.sin(a)
    return T, N, B


def tube(C, radius, ring=8, closed=False, name="tube", ao_scale=1.0):
    if closed:
        C = np.vstack([C, C[:1]])
    T, N, B = rmf(C[:-1] if closed else C, closed)
    if closed:
        T, N, B = np.vstack([T, T[:1]]), np.vstack([N, N[:1]]), np.vstack([B, B[:1]])
    th = np.linspace(0, 2 * np.pi, ring + 1)
    P = C[:, None, :] + radius * (np.cos(th)[None, :, None] * N[:, None, :] + np.sin(th)[None, :, None] * B[:, None, :])
    a = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(C, axis=0), axis=1))])
    c = radius * th
    A_, Cc = np.meshgrid(a, c, indexing="ij")
    uv = np.stack([(A_ + Cc) / (math.sqrt(2) * TILE), (A_ - Cc) / (math.sqrt(2) * TILE)], axis=-1)
    radial = P - C[:, None, :]
    flip = not oriented(P, radial)
    return Patch(P, uv, A_, Cc, ao_scale, flip=flip, name=name)


NA_P, NB_P, B0_P = 14, 18, 4.4
ARM_PANELS = []
for end in (0, NCOL - 1):
    Q = SHELL[end]
    jo, js = KEYROWS[2], KEYROWS[4]
    top = resample(Q[jo:js + 1], NA_P)
    left = resample(Q[:jo + 1][::-1], NB_P)
    right = resample(Q[js:], NB_P)
    bottom = np.linspace(Q[0], Q[-1], NA_P)
    G = coons(top, bottom, left, right)
    tan = np.array([*T2[end], 0.0])
    F = -tan if end == 0 else tan                      # forward (toward -Y)
    a = np.linspace(0, 1, NA_P)[:, None]
    b = np.linspace(0, 1, NB_P)[None, :]
    g = np.sin(np.pi * a) ** 0.6
    h = smoothstep(0.0, 0.55, b) ** 0.75 * (1.0 - 0.3 * smoothstep(0.6, 1.0, b))   # grows gently under the roll
    G = G + F[None, None, :] * (B0_P * g * h)[..., None]
    Nend = np.array([*N2[end], 0.0])
    uv = np.stack([np.einsum("ijk,k->ij", G, Nend) / TILE, G[..., 2] / TILE], axis=-1)
    lu_, lv_ = arc_coords(G)
    flip = not oriented(G, np.broadcast_to(F, G.shape))
    PARTS_U.append(Patch(G, uv, lu_, lv_, flip=flip, name=f"arm_front_{end}"))
    # welt along the junction
    C = Q + F[None, :] * 0.32 + SNRM[end] * 0.18
    C = resample(C, 90)
    PARTS_U.append(tube(C, 0.55, 8, name=f"arm_welt_{end}"))
    ARM_PANELS.append(G)

# --------------------------------------------------------------------------------------------------
# seat cushion: top panel (Coons), boxing band, welt
# --------------------------------------------------------------------------------------------------
inner = []
for ci in range(NCOL):
    pts, keys = PROF[ci]
    seg = pts[keys[4]:]
    k = np.argmin(np.abs(seg[:, 1] - Z_EDGE))
    j = max(1, min(k, len(seg) - 1))
    p0, p1 = seg[j - 1], seg[j]
    f = (Z_EDGE - p0[1]) / (p1[1] - p0[1]) if abs(p1[1] - p0[1]) > 1e-9 else 0.0
    n_in = p0[0] + f * (p1[0] - p0[0])
    press = 0.35 + 0.75 * BETA[ci]
    inner.append(P2[ci] + (n_in + press) * N2[ci])
inner = np.array(inner)
RIM_IN = TRAY - (RIM_T + 0.65) * TRAY_N           # cushion front sits just behind the rim
xr, xl = inner[0, 0], inner[-1, 0]
front = RIM_IN[(RIM_IN[:, 1] < -20) & (np.abs(RIM_IN[:, 0]) < max(abs(xr), abs(xl)) - 1.0)]
front = front[np.argsort(front[:, 0])]
rough = np.vstack([inner, [[xl, Y_ARM - 3.0]], front, [[xr, Y_ARM - 3.0]]])
rough = resample(rough, 900, closed=True)
SEAT_C = gauss_smooth_closed(rough, 14.0)                    # ~3 cm: rounds the front corners
SEAT_C = resample(SEAT_C, 900, closed=True)
SEAT_N = closed_normals(SEAT_C)


def roll_to(P, i):
    return np.roll(P, -i, axis=0)


iFR = int(np.argmax(SEAT_C[:, 0] - SEAT_C[:, 1]))
SC = roll_to(SEAT_C, iFR)
SN = roll_to(SEAT_N, iFR)
iFL = int(np.argmax(-SC[:, 0] - SC[:, 1]))
right_side = np.where((SC[:, 0] > 0) & (np.arange(len(SC)) < iFL))[0]
iBR = int(right_side[np.argmin(np.abs(SC[right_side, 1] - 6.0))])
left_side = np.where((SC[:, 0] < 0) & (np.arange(len(SC)) < iFL))[0]
iBL = int(left_side[np.argmin(np.abs(SC[left_side, 1] - 6.0))])
NA_S, NB_S = 34, 36
s_right = resample(SC[0:iBR + 1], NB_S)                       # FR -> BR
s_back = resample(SC[iBR:iBL + 1], NA_S)[::-1]                # BL <- BR  => left -> right
s_left = resample(SC[iBL:iFL + 1], NB_S)[::-1]                # FL <- BL  => front -> back
s_front = resample(np.vstack([SC[iFL:], SC[:1]]), NA_S)       # FL -> FR
G = coons(np.column_stack([s_front, np.zeros(NA_S)]), np.column_stack([s_back, np.zeros(NA_S)]),
          np.column_stack([s_left, np.zeros(NB_S)]), np.column_stack([s_right, np.zeros(NB_S)]))
a = np.linspace(0, 1, NA_S)[:, None]
b = np.linspace(0, 1, NB_S)[None, :]
X, Yp = G[..., 0], G[..., 1]
crown = (np.sin(np.pi * a) * np.sin(np.pi * b)) ** 0.3
dip = 0.9 * np.exp(-((X / 17.0) ** 2 + ((Yp + 9.0) / 15.0) ** 2))
pucker = 0.13 * (1 - smoothstep(0.0, 0.13, b)) * np.sin(2 * np.pi * X / 3.7 + 0.6) * np.sin(np.pi * a) ** 0.5
G[..., 2] = Z_EDGE + 0.3 + 4.0 * crown - dip + pucker
uv = np.stack([G[..., 0] / TILE, G[..., 1] / TILE], axis=-1)
lu_, lv_ = arc_coords(G)
flip = not oriented(G, np.broadcast_to(np.array([0, 0, 1.0]), G.shape))
PARTS_U.append(Patch(G, uv, lu_, lv_, flip=flip, name="seat_top"))
SEAT_TOP = G

# boxing band, denser on the visible front
front_w = 1.0 + 1.8 * smoothstep(-10.0, -30.0, 0.5 * (SC[:, 1] + np.roll(SC[:, 1], -1)))
band_c = resample(SC, 150, closed=True, weights=front_w)
band_n = closed_normals(band_c)
band_c = np.vstack([band_c, band_c[:1]])
band_n = np.vstack([band_n, band_n[:1]])
NBR = 11
zz = np.linspace(Z_BOT, Z_EDGE - 0.25, NBR)
vf = (zz - Z_BOT) / (Z_EDGE - 0.25 - Z_BOT)
bulge = 2.3 * np.sin(np.pi * vf) ** 0.7
sarc = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(band_c, axis=0), axis=1))])
corner_w = np.exp(-((band_c[:, 1] + 33.5) / 3.0) ** 2) * (np.abs(band_c[:, 0]) > 15)
gather = 0.12 * np.sin(2 * np.pi * sarc / 2.4)[:, None] * corner_w[:, None] * np.sin(np.pi * vf)[None, :]
off = bulge[None, :] + gather
Pband = np.stack([band_c[:, None, 0] + off * band_n[:, None, 0], band_c[:, None, 1] + off * band_n[:, None, 1],
                  np.broadcast_to(zz[None, :], off.shape)], axis=-1)
uv = np.stack([np.broadcast_to(sarc[:, None], off.shape) / TILE, np.broadcast_to(zz[None, :], off.shape) / TILE], -1)
lu_, lv_ = arc_coords(Pband)
ref = np.concatenate([np.broadcast_to(band_n[:, None, :], off.shape + (2,)), np.zeros(off.shape + (1,))], -1)
PARTS_U.append(Patch(Pband, uv, lu_, lv_, flip=not oriented(Pband, ref), name="seat_band"))

welt_c = resample(SC, 260, closed=True)
welt_n = closed_normals(welt_c)
Cw = np.column_stack([welt_c + 0.25 * welt_n, np.full(len(welt_c), Z_EDGE + 0.02)])
PARTS_U.append(tube(Cw, 0.55, 8, closed=True, name="seat_welt"))

# --------------------------------------------------------------------------------------------------
# oak tray (bullnose rim) + recessed plinth
# --------------------------------------------------------------------------------------------------
def arc(cx, cz, r, a0, a1, n):
    t = np.radians(np.linspace(a0, a1, n))
    return np.column_stack([cx + r * np.cos(t), cz + r * np.sin(t)])


tray_prof = [np.array([[-7.5, TRAY_BOT], [-1.6, TRAY_BOT]])]
tray_prof.append(bezier(np.array([-1.6, TRAY_BOT]), np.array([-1.25, TRAY_BOT]), np.array([-1.04, TRAY_BOT + 0.25]),
                        np.array([-1.0, TRAY_BOT + 0.6]), 6)[1:])
tray_prof.append(bezier(np.array([-1.0, TRAY_BOT + 0.6]), np.array([-0.85, 6.5]), np.array([0.0, 9.5]),
                        np.array([0.0, 12.125]), 12)[1:])
tray_prof.append(arc(-RIM_T / 2, RIM_TOP - RIM_T / 2, RIM_T / 2, 0, 180, 17)[1:])
tray_prof.append(np.array([[-RIM_T, FLOOR_Z + 0.8]]))
tray_prof.append(arc(-RIM_T - 0.8, FLOOR_Z + 0.8, 0.8, 0, -90, 6)[1:])
tray_prof.append(np.array([[-7.5, FLOOR_Z]]))
TPROF = np.vstack(tray_prof)
# resample the rim profile: dense on the bullnose and the cove, sparse on hidden faces
_mid = 0.5 * (TPROF[1:] + TPROF[:-1])
_w = np.where(_mid[:, 1] < TRAY_BOT + 0.01, 0.25, 1.0)                       # underside
_w = np.where((_mid[:, 1] > RIM_TOP - RIM_T / 2 - 0.05), 2.2, _w)           # bullnose
_w = np.where((_mid[:, 1] < FLOOR_Z + 0.02) & (_mid[:, 1] > TRAY_BOT + 0.5), 0.35, _w)   # floor run
TPROF = resample(TPROF, 22, weights=_w)
tpl = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(TPROF, axis=0), axis=1))])

TRAY_P = resample(TRAY, 176, closed=True)
TRAY_PN = closed_normals(TRAY_P)
TRAY_P = np.vstack([TRAY_P, TRAY_P[:1]])
TRAY_PN = np.vstack([TRAY_PN, TRAY_PN[:1]])
P_tray = np.stack([TRAY_P[:, None, 0] + TPROF[None, :, 0] * TRAY_PN[:, None, 0],
                   TRAY_P[:, None, 1] + TPROF[None, :, 0] * TRAY_PN[:, None, 1],
                   np.broadcast_to(TPROF[None, :, 1], (len(TRAY_P), len(TPROF)))], axis=-1)
s_tr = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(TRAY_P, axis=0), axis=1))])
OAK_U_CM = s_tr[-1] / 3.0          # three grain repeats round the rim: no visible tile across the front
uv = np.stack([np.broadcast_to(s_tr[:, None], P_tray.shape[:2]) / OAK_U_CM,
               np.broadcast_to(tpl[None, :], P_tray.shape[:2]) / OAK_V_CM], axis=-1)
lu_, lv_ = arc_coords(P_tray)
PARTS_O = []
# the outer wall must face outward: compare on the outer-face rows of the profile
_rows = np.where((TPROF[:, 1] > TRAY_BOT + 1.0) & (TPROF[:, 1] < 11.5) & (TPROF[:, 0] > -1.2))[0]
outer_rows = slice(int(_rows.min()), int(_rows.max()) + 1)
_nr = outer_rows.stop - outer_rows.start
ref_out = np.concatenate([np.broadcast_to(TRAY_PN[:, None, :], (len(TRAY_P), _nr, 2)), np.zeros((len(TRAY_P), _nr, 1))], -1)
PARTS_O.append(Patch(P_tray, uv, lu_, lv_, flip=not oriented(P_tray[:, outer_rows], ref_out), name="tray"))
floor_ring = P_tray[:-1, -1]
bot_ring = P_tray[:-1, 0]
PARTS_O.append(NGon(floor_ring, np.column_stack([floor_ring[:, 0] / OAK_U_CM, floor_ring[:, 1] / OAK_V_CM]),
                    floor_ring[:, 0], floor_ring[:, 1], ao_scale=0.45, name="tray_floor"))
PARTS_O.append(NGon(bot_ring[::-1], np.column_stack([bot_ring[::-1, 0] / OAK_U_CM, bot_ring[::-1, 1] / OAK_V_CM]),
                    bot_ring[::-1, 0], bot_ring[::-1, 1], ao_scale=0.06, name="tray_bottom"))

PL = resample(TRAY - PLINTH_IN * TRAY_N, 160, closed=True)
PLN = closed_normals(PL)
PL = np.vstack([PL, PL[:1]])
PLN = np.vstack([PLN, PLN[:1]])
pprof = np.vstack([[[-3.0, 0.0], [-0.45, 0.0]], arc(-0.45, 0.45, 0.45, -90, 0, 6)[1:], [[0.0, TRAY_BOT + 0.6]],
                   [[-2.0, TRAY_BOT + 0.6]]])
ppl = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pprof, axis=0), axis=1))])
P_pl = np.stack([PL[:, None, 0] + pprof[None, :, 0] * PLN[:, None, 0],
                 PL[:, None, 1] + pprof[None, :, 0] * PLN[:, None, 1],
                 np.broadcast_to(pprof[None, :, 1], (len(PL), len(pprof)))], axis=-1)
s_pl = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(PL, axis=0), axis=1))])
uv = np.stack([np.broadcast_to(s_pl[:, None], P_pl.shape[:2]) / (s_pl[-1] / 3.0),
               np.broadcast_to(ppl[None, :], P_pl.shape[:2]) / OAK_V_CM + 0.37], axis=-1)
lu_, lv_ = arc_coords(P_pl)
ref_pl = np.concatenate([np.broadcast_to(PLN[:, None, :], (len(PL), 2, 2)), np.zeros((len(PL), 2, 1))], -1)
PARTS_O.append(Patch(P_pl, uv, lu_, lv_, flip=not oriented(P_pl[:, 6:8], ref_pl), name="plinth"))
pb = P_pl[:-1, 0][::-1]
PARTS_O.append(NGon(pb, np.column_stack([pb[:, 0] / OAK_U_CM, pb[:, 1] / OAK_V_CM]), pb[:, 0], pb[:, 1],
                    ao_scale=0.06, name="plinth_bottom"))

# --------------------------------------------------------------------------------------------------
# build objects
# --------------------------------------------------------------------------------------------------
img_cc, img_cn = corduroy_maps()
img_oak = oak_map()
MAT_C = corduroy_material(img_cc, img_cn)
MAT_O = oak_material(img_oak)
UPH = build_object("Armchair_Upholstery", PARTS_U, MAT_C, 1024, "UV_Fabric")
OAK = build_object("Armchair_OakBase", PARTS_O, MAT_O, 512, "UV_Wood")

# origin = centre of the oak footprint, on the floor (the back may lean slightly past the tray)
bpy.context.view_layer.update()
allv = np.vstack([np.array([v.co[:] for v in o.data.vertices]) for o in (UPH, OAK)])
oakv = np.array([v.co[:] for v in OAK.data.vertices])
lo, hi = allv.min(0), allv.max(0)
olo, ohi = oakv.min(0), oakv.max(0)
shift = Vector((-(olo[0] + ohi[0]) / 2, -(olo[1] + ohi[1]) / 2, -lo[2]))
for o in (UPH, OAK):
    o.data.transform(__import__("mathutils").Matrix.Translation(shift))
lo = lo + np.array(shift)
hi = hi + np.array(shift)
DIMS = hi - lo
print("DIMS cm", [round(v * 100, 1) for v in DIMS], "min", [round(v * 100, 2) for v in lo])

root = bpy.data.objects.new("Armchair", None)
root.empty_display_size = 0.3
COL.objects.link(root)
for o in (UPH, OAK):
    o.parent = root
EXPORT_OBS = [root, UPH, OAK]

# --------------------------------------------------------------------------------------------------
# render device / world
# --------------------------------------------------------------------------------------------------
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

world = bpy.data.worlds.new("Studio")
scene.world = world
try:
    world.use_nodes = True
except Exception:
    pass
WBG = world.node_tree.nodes.get("Background")
WBG.inputs["Color"].default_value = (0.05, 0.048, 0.046, 1.0)
WBG.inputs["Strength"].default_value = 1.0

# floor: occluder for the AO bake, shadow catcher for renders (never exported)
fme = bpy.data.meshes.new("Floor")
fme.from_pydata([(-4, -4, 0), (4, -4, 0), (4, 4, 0), (-4, 4, 0)], [], [(0, 1, 2, 3)])
FLOOR = bpy.data.objects.new("Floor", fme)
COL.objects.link(FLOOR)
fmat, _, _, fb = new_material("Floor_Grey")
fb.inputs["Base Color"].default_value = (0.5, 0.5, 0.5, 1.0)
fb.inputs["Roughness"].default_value = 0.9
fme.materials.append(fmat)


# --------------------------------------------------------------------------------------------------
# ambient occlusion bake -> glTF occlusionTexture (UV_AO / TEXCOORD_1)
# --------------------------------------------------------------------------------------------------
def bake_ao(ob, mat, res, name, samples):
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    img = bpy.data.images.new(name + "_bake", res, res, alpha=False, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = img
    uvn = nodes.new("ShaderNodeUVMap")
    uvn.uv_map = "UV_AO"
    links.new(uvn.outputs["UV"], tex.inputs["Vector"])
    nodes.active = tex
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    scene.cycles.samples = samples
    bpy.ops.object.bake(type="AO", margin=10, margin_type="EXTEND", use_clear=True, uv_layer="UV_AO",
                        target="IMAGE_TEXTURES")
    px = np.empty(res * res * 4, np.float32)
    img.pixels.foreach_get(px)
    ao = px.reshape(res, res, 4)[..., 0].astype(float)
    # light 3x3 blur against residual noise, then soften the contrast a touch
    k = np.array([1, 2, 1], float) / 4
    ao = sum(w * np.roll(ao, o, 0) for o, w in zip((-1, 0, 1), k))
    ao = sum(w * np.roll(ao, o, 1) for o, w in zip((-1, 0, 1), k))
    ao = np.clip(ao, 0.0, 1.0) ** 0.85
    out = save_jpeg(name, np.repeat(ao[..., None], 3, axis=2), 86, non_color=True)
    tex.image = out
    bpy.data.images.remove(img)
    grp = nodes.new("ShaderNodeGroup")
    grp.node_tree = gltf_output_group()
    links.new(tex.outputs["Color"], grp.inputs["Occlusion"])
    return out


if "nobake" not in ARGS:
    world.light_settings.distance = 0.22
    scene.render.bake.use_selected_to_active = False
    bake_ao(UPH, MAT_C, 1024, "T_Upholstery_AO", 320)
    bake_ao(OAK, MAT_O, 512, "T_OakBase_AO", 320)
    print("AO BAKED")

# --------------------------------------------------------------------------------------------------
# export
# --------------------------------------------------------------------------------------------------
os.makedirs(os.path.dirname(GLB_PATH), exist_ok=True)
for o in bpy.context.view_layer.objects:
    o.select_set(o in EXPORT_OBS)
bpy.context.view_layer.objects.active = root
bpy.ops.export_scene.gltf(
    filepath=GLB_PATH,
    export_format="GLB",
    use_selection=True,
    export_apply=True,
    export_yup=True,
    export_cameras=False,
    export_lights=False,
    export_animations=False,
    export_draco_mesh_compression_enable=False,
    export_materials="EXPORT",
    export_image_format="AUTO",
    export_texcoords=True,
    export_normals=True,
    export_tangents=False,
    export_extras=False,
)
print("GLB SIZE:", os.path.getsize(GLB_PATH))

# --------------------------------------------------------------------------------------------------
# studio (not exported)
# --------------------------------------------------------------------------------------------------
scene.cycles.use_denoising = True
scene.render.film_transparent = True
# Khronos PBR Neutral: the tone mapping <model-viewer> uses, built for faithful product colour, so the poster
# matches the live model it fades into (falls back to AgX on builds without it)
try:
    scene.view_settings.view_transform = "Khronos PBR Neutral"
    scene.view_settings.look = "None"
except TypeError:
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
scene.view_settings.exposure = 0.0
print("VIEW TRANSFORM:", scene.view_settings.view_transform)
FLOOR.hide_render = True          # the floor only occludes the AO bake; posters are clean cut-outs like the others
CENTER = Vector((0.0, 0.0, DIMS[2] * 0.45))
LIGHTS = []


def area_light(name, loc, power, size, color=(1, 1, 1), size_y=None, target=None):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy = power
    ld.color = color
    if size_y:
        ld.shape = "RECTANGLE"
        ld.size = size
        ld.size_y = size_y
    else:
        ld.size = size
    ob = bpy.data.objects.new(name, ld)
    ob.location = Vector(loc)
    tgt = Vector(target) if target is not None else CENTER
    ob.rotation_euler = (tgt - ob.location).to_track_quat("-Z", "Y").to_euler()
    COL.objects.link(ob)
    LIGHTS.append(ob)
    return ob


area_light("Key", (-2.3, -2.5, 2.6), 285.0, 1.9, (1.0, 0.96, 0.92))
area_light("Fill", (2.9, -1.6, 1.1), 38.0, 2.6, (0.93, 0.96, 1.0))
area_light("Rim_L", (-2.5, 2.1, 1.5), 150.0, 0.9, (1.0, 0.95, 0.9), size_y=2.0)
area_light("Rim_R", (2.3, 2.4, 1.8), 120.0, 0.9, (0.95, 0.97, 1.0), size_y=2.0)
area_light("Top", (0.2, 0.4, 3.2), 60.0, 2.2)

cam_data = bpy.data.cameras.new("Camera")
cam = bpy.data.objects.new("Camera", cam_data)
COL.objects.link(cam)
scene.camera = cam
cam_data.clip_start = 0.02
cam_data.sensor_fit = "AUTO"
SAMPLE_PTS = [Vector(v) for o in (UPH, OAK) for v in np.array([vv.co[:] for vv in o.data.vertices])[::5]]


def frame(az, el, lens, fill=0.84, target=None, res=(1, 1)):
    """Camera on a sphere around the target (az 0 = front/-Y, az<0 = toward -X), fitted so the chair fills `fill`."""
    tgt = Vector(target) if target is not None else CENTER
    d = Vector((math.cos(math.radians(el)) * math.sin(math.radians(az)),
                -math.cos(math.radians(el)) * math.cos(math.radians(az)), math.sin(math.radians(el))))
    cam_data.lens = lens
    cam_data.shift_x = cam_data.shift_y = 0.0
    dist = 3.0
    scene.render.resolution_x, scene.render.resolution_y = res
    for _ in range(6):
        cam.location = tgt + d * dist
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        bpy.context.view_layer.update()
        pts = [world_to_camera_view(scene, cam, p) for p in SAMPLE_PTS]
        xs = [p.x for p in pts]
        ys = [p.y for p in pts]
        ext = max(max(xs) - min(xs), max(ys) - min(ys))
        cam_data.shift_x += ((max(xs) + min(xs)) / 2 - 0.5)
        cam_data.shift_y += ((max(ys) + min(ys)) / 2 - 0.5)
        dist *= ext / fill
    cam.location = tgt + d * dist


def aim(loc, target, lens):
    cam.location = Vector(loc)
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam_data.lens = lens
    cam_data.shift_x = cam_data.shift_y = 0.0


def render(path, res, samples, fmt="PNG"):
    scene.render.resolution_x = res
    scene.render.resolution_y = res
    scene.render.resolution_percentage = 100
    scene.cycles.samples = samples
    scene.render.image_settings.file_format = fmt
    scene.render.image_settings.color_mode = "RGBA"
    if fmt == "WEBP":
        scene.render.image_settings.quality = 92
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)


def composite_dark(path):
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


HERO = dict(az=-34.0, el=17.0, lens=85.0, fill=0.86)

if "nopost" not in ARGS:
    frame(**HERO)
    render(POSTER_PATH, 1200, 64 if "preview" in ARGS else 192, "WEBP")
    print("POSTER:", POSTER_PATH, os.path.getsize(POSTER_PATH))

if "preview" in ARGS:
    os.makedirs(RENDERS, exist_ok=True)
    views = {
        "hero": ("frame", HERO),
        "front": ("frame", dict(az=0.0, el=7.0, lens=85.0, fill=0.86)),
        "side": ("frame", dict(az=90.0, el=5.0, lens=85.0, fill=0.86)),
        "back": ("frame", dict(az=145.0, el=20.0, lens=85.0, fill=0.86)),
        "top": ("frame", dict(az=-15.0, el=68.0, lens=85.0, fill=0.86)),
        "close": ("aim", ((-0.62, -1.02, 0.86), (-0.2, -0.22, 0.47), 70.0)),
        "tray": ("aim", ((-0.55, -1.05, 0.26), (-0.28, -0.33, 0.12), 85.0)),
    }
    only = [a for a in ARGS if a.startswith("views=")]
    names = only[0][6:].split(",") if only else list(views)
    quick = "quick" in ARGS
    for nme in names:
        kind, v = views[nme]
        if kind == "frame":
            frame(**v)
        else:
            aim(*v)
        render(os.path.join(RENDERS, f"{nme}.png"), 560 if quick else 900, 20 if quick else 48)
        composite_dark(os.path.join(RENDERS, f"{nme}.png"))
    if "clay" in ARGS:
        clay, _, _, cb = new_material("Clay")
        cb.inputs["Base Color"].default_value = (0.55, 0.55, 0.55, 1.0)
        cb.inputs["Roughness"].default_value = 0.7
        bpy.context.view_layer.material_override = clay
        for nme in ("hero", "close"):
            kind, v = views[nme]
            frame(**v) if kind == "frame" else aim(*v)
            render(os.path.join(RENDERS, f"clay_{nme}.png"), 900, 32)
            composite_dark(os.path.join(RENDERS, f"clay_{nme}.png"))
        bpy.context.view_layer.material_override = None
    if "ibl" in ARGS:
        for ob in LIGHTS:
            ob.hide_render = True
        WBG.inputs["Color"].default_value = (0.7, 0.7, 0.7, 1.0)
        frame(**HERO)
        render(os.path.join(RENDERS, "ibl.png"), 900, 48)
        composite_dark(os.path.join(RENDERS, "ibl.png"))
        for ob in LIGHTS:
            ob.hide_render = False
        WBG.inputs["Color"].default_value = (0.05, 0.048, 0.046, 1.0)

try:
    bpy.ops.wm.save_as_mainfile(filepath=BLEND_PATH)
except Exception as exc:
    print("BLEND SAVE FAILED", exc)
print("DONE")
