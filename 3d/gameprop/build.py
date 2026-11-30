"""Hand-painted low-poly game prop for the portfolio: a travelling apothecary's potion cart.

Run from the repo root (on the portfolio laptop always inside the shared GPU turn, see the brief):
  blender -b --factory-startup -P 3d/gameprop/build.py                 # build, bake + paint atlas, export, poster
  blender -b --factory-startup -P 3d/gameprop/build.py -- preview       # + QA renders (and *_dark.png) in renders/
  blender -b --factory-startup -P 3d/gameprop/build.py -- clay          # geometry check only (clay renders)
  blender -b --factory-startup -P 3d/gameprop/build.py -- uvtest        # UVs only, no rendering (CPU)
  blender -b --factory-startup -P 3d/gameprop/build.py -- nopost        # skip the poster
  blender -b --factory-startup -P 3d/gameprop/build.py -- cache=<dir>   # keep/reuse the baked data maps (+ UVs)
  ... -- nobake nopost cache=<dir>    repaint + re-export from the cache without touching the GPU
  ... -- debugmaps                    also save the occlusion/curvature maps to renders/

Pipeline: every part is generated in its own local frame (local X = grain / length axis) and merged into one
mesh carrying per-face recipe ids and per-vertex local coordinates. UVs: boxes are unrolled analytically (one
exact strip + two caps), revolved, tube and cloth parts get seams + ABF, then a small skyline packer (islands
rotated to their minimum rectangle, common scale found by binary search) fills a single 2048 atlas. Cycles bakes
data maps only (occlusion, edge curvature, ids, local coordinates, normals, world position); the hand-painted
look (top-down light, saturated occlusion, worn edges, grain strokes, chipped paint, painted icons) is
composited per texel in numpy from those maps, so the painting is continuous across UV seams.

Contract with the website (same as keyboard / robot):
  public/models/gameprop.glb   <= 12k triangles, one embedded 2048 JPEG atlas, Principled materials (rough,
                               non-metal; the lantern glass also emits through the same atlas), no Draco/meshopt,
                               no cameras/lights, metres, origin at the ground centre, front toward +Z, animation
                               "Idle" (hanging sign, lantern and herb bundles sway; 6 s seamless loop).
  public/models/gameprop.webp  1200x1200 transparent poster, same 3/4 front-left framing as the other posters.

Blender is Z-up while building with the customer side toward -Y; the glTF exporter converts to Y-up (+Z front).
Everything is generated from an empty scene, so the script is idempotent.
"""
import bpy
import bmesh
import hashlib
import math
import os
import sys
import time

import numpy as np
from mathutils import Matrix, Vector
from mathutils import noise as mnoise
from bpy_extras.bmesh_utils import bmesh_linked_uv_islands
from bpy_extras.object_utils import world_to_camera_view

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
RENDERS = os.path.join(HERE, "renders")
GLB_PATH = os.path.join(ROOT, "public", "models", "gameprop.glb")
POSTER_PATH = os.path.join(ROOT, "public", "models", "gameprop.webp")
BLEND_PATH = os.path.join(HERE, "gameprop.blend")
ATLAS = 2048
FPS = 30
LOOP_S = 6.0
T_START = time.time()


def arg(name, default=None):
    for a in ARGS:
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return default


def log(*a):
    print(f"[gameprop {time.time() - T_START:6.1f}s]", *a, flush=True)


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.name = "PotionCart"
scene.unit_settings.system = "METRIC"
scene.render.fps = FPS
COL = scene.collection
RNG = np.random.default_rng(11)
os.makedirs(RENDERS, exist_ok=True)


def T(x, y, z):
    return Matrix.Translation((x, y, z))


def Rx(d):
    return Matrix.Rotation(math.radians(d), 4, "X")


def Ry(d):
    return Matrix.Rotation(math.radians(d), 4, "Y")


def Rz(d):
    return Matrix.Rotation(math.radians(d), 4, "Z")


def basis(xa, ya, loc=(0, 0, 0)):
    """Matrix whose local X / Y axes map to xa / ya (Z = X x Y, right handed), placed at loc."""
    x, y = Vector(xa).normalized(), Vector(ya).normalized()
    z = x.cross(y)
    m = Matrix((x, y, z)).transposed().to_4x4()
    m.translation = Vector(loc)
    return m


# --------------------------------------------------------------------------------------------------
# recipes (paint ids) and animated groups
# --------------------------------------------------------------------------------------------------
(WOOD, PINE, PAINT, IRON, BRASS, CLOTH, CLOTH_UNDER, GLASS, CORK, ROPE, STRAW, BURLAP, SLATE, LEATHER,
 HERBS, FLAME, HUB, TREAD, SIGN, WOOD_DARK) = range(1, 21)
G_STATIC, G_SIGN, G_LANTERN, G_HERB_A, G_HERB_B = range(5)
GROUP_NAMES = {G_STATIC: "Cart", G_SIGN: "Sign", G_LANTERN: "Lantern", G_HERB_A: "HerbsA", G_HERB_B: "HerbsB"}
PIVOTS = {}

# --------------------------------------------------------------------------------------------------
# assembly: one bmesh, per-face recipe data, per-vertex local coordinates
# --------------------------------------------------------------------------------------------------


class Assembly:
    def __init__(self):
        self.bm = bmesh.new()
        f, v = self.bm.faces.layers, self.bm.verts.layers
        self.rid = f.float.new("rid")
        self.prand = f.float.new("prand")
        self.aux = f.float.new("aux")
        self.grp = f.float.new("grp")
        self.uvm = f.float.new("uvmode")
        self.tw = f.float.new("tw")
        self.lnrm = f.float_vector.new("lnrm")
        self.lc = v.float_vector.new("lc")
        self.ln = v.float_vector.new("ln")
        self.uv = self.bm.loops.layers.uv.new("Atlas")
        self.parts = 0

    def add(self, src, M=None, rid=WOOD, grp=G_STATIC, aux=0.0, uvm=1, tw=1.0, sharp=40.0, prand=None,
            rid_fn=None, axis="x", tw_fn=None):
        """Copy a part (local-frame bmesh) into the assembly through matrix M."""
        M = Matrix.Identity(4) if M is None else M
        src.normal_update()
        lcc = src.verts.layers.float_vector.get("lcc")
        lnc = src.verts.layers.float_vector.get("lnc")
        fnc = src.faces.layers.float_vector.get("lnrmc")
        suv = src.loops.layers.uv.active
        if suv is not None:
            uvm = 2
        loc = []
        for v in src.verts:
            c = Vector(v[lcc]) if lcc is not None else v.co.copy()
            if axis == "z":
                c = Vector((c.z, c.x, c.y))
            elif axis == "y":
                c = Vector((c.y, c.z, c.x))
            loc.append(c)
        if not loc:
            return
        arr = np.array([tuple(c) for c in loc], float)
        lo, hi = arr.min(0), arr.max(0)
        size = np.maximum(hi - lo, 1e-6)
        pr = float(RNG.random()) if prand is None else prand
        vmap = {}
        for v, c in zip(src.verts, loc):
            nv = self.bm.verts.new(M @ v.co)
            nv[self.lc] = c
            nv[self.ln] = Vector(v[lnc]) if lnc is not None else Vector(tuple((np.array(tuple(c)) - lo) / size))
            vmap[v] = nv
        for f in src.faces:
            try:
                nf = self.bm.faces.new([vmap[v] for v in f.verts])
            except ValueError:
                continue
            nf.smooth = True
            if suv is not None:
                for sl, nl in zip(f.loops, nf.loops):
                    nl[self.uv].uv = sl[suv].uv
            nf[self.rid] = float(rid_fn(f) if rid_fn else rid)
            nf[self.prand] = pr
            nf[self.aux] = float(aux)
            nf[self.grp] = float(grp)
            nf[self.uvm] = float(uvm)
            nf[self.tw] = float(tw_fn(f) if tw_fn else tw)
            if fnc is not None:
                n = Vector(f[fnc])
            else:
                n = f.normal.copy()
                if axis == "z":
                    n = Vector((n.z, n.x, n.y))
                elif axis == "y":
                    n = Vector((n.y, n.z, n.x))
            nf[self.lnrm] = n
        lim = math.radians(sharp)
        for e in src.edges:
            ne = self.bm.edges.get([vmap[e.verts[0]], vmap[e.verts[1]]])
            if ne is None:
                continue
            ne.seam = e.seam
            if len(e.link_faces) == 2:
                ne.smooth = e.calc_face_angle(0.0) < lim
        self.parts += 1
        src.free()


A = Assembly()

# --------------------------------------------------------------------------------------------------
# primitive builders (all return bmesh in a local frame)
# --------------------------------------------------------------------------------------------------


def nvec(p):
    """Deterministic vector noise from three scalar Perlin lookups."""
    return Vector((mnoise.noise(p), mnoise.noise(p + Vector((17.1, 3.3, 9.7))),
                   mnoise.noise(p + Vector((5.9, 23.4, 1.3)))))


def wobble(bm, amp, freq=3.0, seed=0.0):
    off = Vector((seed * 1.31, seed * 2.17, seed * 0.73))
    for v in bm.verts:
        v.co += nvec(v.co * freq + off) * amp


def strip_seams(bm, axis=0):
    """Seams for one clean strip around the given local axis plus its two end caps."""
    bm.normal_update()
    for e in bm.edges:
        if len(e.link_faces) == 2:
            f1, f2 = e.link_faces
            if (abs(f1.normal[axis]) > 0.9) != (abs(f2.normal[axis]) > 0.9):
                e.seam = True
    o1, o2 = (axis + 1) % 3, (axis + 2) % 3
    best = None
    for e in bm.edges:
        d = e.verts[1].co - e.verts[0].co
        if d.length < 1e-9 or abs(d.normalized()[axis]) < 0.95:
            continue
        m = (e.verts[0].co + e.verts[1].co) / 2
        score = m[o1] - m[o2]
        if best is None or score > best[0]:
            best = (score, e)
    if best:
        best[1].seam = True


def box_unroll(bm, axis, dims, ch):
    """Exact UVs for a box chamfered along its long edges: one strip (u = along the axis, v = perimeter)
    plus two planar end caps. Every strip vertex lies on the chamfered cross-section, so there is no stretch."""
    o1, o2 = (axis + 1) % 3, (axis + 2) % 3
    h1, h2 = dims[o1] / 2, dims[o2] / 2
    c = min(ch, h1 * 0.45, h2 * 0.45)
    if c > 1e-6:
        outline = [(h1, -h2 + c), (h1, h2 - c), (h1 - c, h2), (-h1 + c, h2), (-h1, h2 - c), (-h1, -h2 + c),
                   (-h1 + c, -h2), (h1 - c, -h2)]
    else:
        outline = [(h1, -h2), (h1, h2), (-h1, h2), (-h1, -h2)]
    segs, acc = [], 0.0
    for i in range(len(outline)):
        a, b = Vector(outline[i]), Vector(outline[(i + 1) % len(outline)])
        segs.append((a, b, acc))
        acc += (b - a).length
    per = acc

    def param(q):
        best = None
        for a, b, s0 in segs:
            ab = b - a
            t = max(0.0, min(1.0, (q - a).dot(ab) / ab.length_squared))
            d = (a + ab * t - q).length
            if best is None or d < best[0]:
                best = (d, s0 + t * ab.length)
        return best[1]

    uv = bm.loops.layers.uv.verify()
    bm.normal_update()
    for f in bm.faces:
        if abs(f.normal[axis]) > 0.9:
            off = 10.0 if f.normal[axis] > 0 else 20.0
            for lp in f.loops:
                lp[uv].uv = (lp.vert.co[o1] + off, lp.vert.co[o2])
            for e in f.edges:
                e.seam = True
            continue
        cc = f.calc_center_median()
        vc = param(Vector((cc[o1], cc[o2])))
        for lp in f.loops:
            v = param(Vector((lp.vert.co[o1], lp.vert.co[o2])))
            if v - vc > per / 2:
                v -= per
            elif vc - v > per / 2:
                v += per
            lp[uv].uv = (lp.vert.co[axis], v)
    start = Vector(outline[0])
    for e in bm.edges:
        d = e.verts[1].co - e.verts[0].co
        if d.length > 1e-9 and abs(d.normalized()[axis]) > 0.9:
            if all((Vector((v.co[o1], v.co[o2])) - start).length < 1e-5 for v in e.verts):
                e.seam = True


def mk_box(sx, sy, sz, ch=0.0, wob=0.0, seed=0.0, taper=0.0):
    dims = (sx, sy, sz)
    axis = int(np.argmax(dims))
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * sx, v.co.y * sy, v.co.z * sz))
    if ch > 0:
        long_edges = [e for e in bm.edges if abs((e.verts[1].co - e.verts[0].co).normalized()[axis]) > 0.9]
        bmesh.ops.bevel(bm, geom=long_edges, offset=ch, segments=1, affect="EDGES", clamp_overlap=True,
                        profile=0.5)
    box_unroll(bm, axis, dims, ch)
    if wob > 0:
        wobble(bm, wob, 2.5, seed)
    return bm


def _seam_ring(bm, ring):
    n = len(ring)
    for i in range(n):
        e = bm.edges.get((ring[i], ring[(i + 1) % n]))
        if e:
            e.seam = True


def mk_lathe(prof, segs, phase=0.0, cap0=True, cap1=True, seam_deg=65.0, jag=None, seam_phase=0, merid=1):
    """Revolve profile [(r, z), ...] around local Z (faces outward). r == 0 makes a pole vertex."""
    if prof[0][1] > prof[-1][1]:   # written top -> bottom: flip so the winding stays outward
        prof = prof[::-1]
        cap0, cap1 = cap1, cap0
    bm = bmesh.new()
    rings = []
    for (r, z) in prof:
        if r <= 1e-7:
            rings.append([bm.verts.new((0.0, 0.0, z))])
            continue
        ring = []
        for i in range(segs):
            a = phase + 2.0 * math.pi * i / segs
            k = jag[i % len(jag)] if jag else 1.0
            ring.append(bm.verts.new((r * k * math.cos(a), r * k * math.sin(a), z)))
        rings.append(ring)
    seams = []
    cuts = sorted({(seam_phase + round(k * segs / merid)) % segs for k in range(merid)})
    for k in range(len(rings) - 1):
        a_, b_ = rings[k], rings[k + 1]
        if len(a_) == 1 and len(b_) == 1:
            continue
        if len(a_) == 1:
            for i in range(segs):
                bm.faces.new((a_[0], b_[(i + 1) % segs], b_[i]))
            seams += [(a_[0], b_[s0]) for s0 in cuts]
        elif len(b_) == 1:
            for i in range(segs):
                bm.faces.new((a_[i], a_[(i + 1) % segs], b_[0]))
            seams += [(a_[s0], b_[0]) for s0 in cuts]
        else:
            for i in range(segs):
                bm.faces.new((a_[i], a_[(i + 1) % segs], b_[(i + 1) % segs], b_[i]))
            seams += [(a_[s0], b_[s0]) for s0 in cuts]
    if cap0 and len(rings[0]) > 1:
        bm.faces.new(rings[0][::-1])
        _seam_ring(bm, rings[0])
    if cap1 and len(rings[-1]) > 1:
        bm.faces.new(rings[-1])
        _seam_ring(bm, rings[-1])
    for k in range(1, len(prof) - 1):
        if len(rings[k]) == 1:
            continue
        d0 = Vector((prof[k][0] - prof[k - 1][0], prof[k][1] - prof[k - 1][1]))
        d1 = Vector((prof[k + 1][0] - prof[k][0], prof[k + 1][1] - prof[k][1]))
        if d0.length > 1e-9 and d1.length > 1e-9 and math.degrees(d0.angle(d1)) > seam_deg:
            _seam_ring(bm, rings[k])
    for a_, b_ in seams:
        e = bm.edges.get((a_, b_))
        if e:
            e.seam = True
    return bm


def mk_revolve_closed(loop, segs, seam_idx=(), merid=1):
    """Revolve a closed (r, a) loop around local Z (a = axial). Local coords stay Cartesian (no wrap)."""
    bm = bmesh.new()
    grid = []
    for i in range(segs):
        phi = 2.0 * math.pi * i / segs
        row = []
        for (r, a) in loop:
            row.append(bm.verts.new((r * math.cos(phi), r * math.sin(phi), a)))
        grid.append(row)
    n = len(loop)
    for i in range(segs):
        for j in range(n):
            bm.faces.new((grid[i][j], grid[(i + 1) % segs][j], grid[(i + 1) % segs][(j + 1) % n],
                          grid[i][(j + 1) % n]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for c in range(merid):  # meridian cuts
        i0 = round(c * segs / merid) % segs
        for j in range(n):
            e = bm.edges.get((grid[i0][j], grid[i0][(j + 1) % n]))
            if e:
                e.seam = True
    for j in seam_idx:  # cuts along the revolution at profile corners
        for i in range(segs):
            e = bm.edges.get((grid[i][j], grid[(i + 1) % segs][j]))
            if e:
                e.seam = True
    return bm


def mk_tube(pts, radii, segs=6, cap0=True, cap1=True, phase=0.0):
    """Tube along a polyline. lcc = (arc length, cross-section x, cross-section y)."""
    pts = [Vector(p) for p in pts]
    n = len(pts)
    if not hasattr(radii, "__len__"):
        radii = [radii] * n
    tans = []
    for i in range(n):
        if i == 0:
            t = pts[1] - pts[0]
        elif i == n - 1:
            t = pts[-1] - pts[-2]
        else:
            t = (pts[i + 1] - pts[i]).normalized() + (pts[i] - pts[i - 1]).normalized()
        tans.append(t.normalized())
    up = Vector((0, 0, 1)) if abs(tans[0].z) < 0.9 else Vector((1, 0, 0))
    nrm = (up - tans[0] * up.dot(tans[0])).normalized()
    frames = []
    for i in range(n):
        if i > 0:
            nrm = tans[i - 1].rotation_difference(tans[i]) @ nrm
            nrm = (nrm - tans[i] * nrm.dot(tans[i])).normalized()
        frames.append((nrm.copy(), tans[i].cross(nrm).normalized()))
    bm = bmesh.new()
    lcc = bm.verts.layers.float_vector.new("lcc")
    fn = bm.faces.layers.float_vector.new("lnrmc")   # normal in the tube frame (x = along the tube)
    rings = []
    s = 0.0
    for i in range(n):
        if i:
            s += (pts[i] - pts[i - 1]).length
        nr, bi = frames[i]
        ring = []
        for k in range(segs):
            a = phase + 2.0 * math.pi * k / segs
            v = bm.verts.new(pts[i] + (nr * math.cos(a) + bi * math.sin(a)) * radii[i])
            v[lcc] = Vector((s, math.cos(a) * radii[i], math.sin(a) * radii[i]))
            ring.append(v)
        rings.append(ring)
    for i in range(n - 1):
        a_, b_ = rings[i], rings[i + 1]
        for k in range(segs):
            f = bm.faces.new((a_[k], a_[(k + 1) % segs], b_[(k + 1) % segs], b_[k]))
            am = phase + 2.0 * math.pi * (k + 0.5) / segs
            f[fn] = Vector((0.0, math.cos(am), math.sin(am)))
        e = bm.edges.get((a_[0], b_[0]))
        if e:
            e.seam = True
    if cap0:
        f = bm.faces.new(rings[0][::-1])
        f[fn] = Vector((-1.0, 0.0, 0.0))
        _seam_ring(bm, rings[0])
    if cap1:
        f = bm.faces.new(rings[-1])
        f[fn] = Vector((1.0, 0.0, 0.0))
        _seam_ring(bm, rings[-1])
    return bm


def mk_torus(R, r, segs=12, rsegs=6):
    """Ring around local Z, seamed into one strip. Wrap-free local coords:
    lc = (R cos phi, R sin phi, r sin th), ln = (0.5 + 0.5 cos th, 0.5 + 0.5 sin th, 0.5)."""
    bm = bmesh.new()
    lcc = bm.verts.layers.float_vector.new("lcc")
    lnc = bm.verts.layers.float_vector.new("lnc")
    grid = []
    for i in range(segs):
        phi = 2.0 * math.pi * i / segs
        row = []
        for j in range(rsegs):
            th = 2.0 * math.pi * j / rsegs
            rr = R + r * math.cos(th)
            v = bm.verts.new((rr * math.cos(phi), rr * math.sin(phi), r * math.sin(th)))
            v[lcc] = Vector((R * math.cos(phi), R * math.sin(phi), r * math.sin(th)))
            v[lnc] = Vector((0.5 + 0.5 * math.cos(th), 0.5 + 0.5 * math.sin(th), 0.5))
            row.append(v)
        grid.append(row)
    for i in range(segs):
        for j in range(rsegs):
            bm.faces.new((grid[i][j], grid[(i + 1) % segs][j], grid[(i + 1) % segs][(j + 1) % rsegs],
                          grid[i][(j + 1) % rsegs]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for j in range(rsegs):
        e = bm.edges.get((grid[0][j], grid[0][(j + 1) % rsegs]))
        if e:
            e.seam = True
    for i in range(segs):
        e = bm.edges.get((grid[i][rsegs // 2], grid[(i + 1) % segs][rsegs // 2]))
        if e:
            e.seam = True
    return bm


def mk_extrude(poly, depth, ch=0.0):
    """Polygon in the local XZ plane (CCW seen from -Y) extruded along Y, centred."""
    bm = bmesh.new()
    fr = [bm.verts.new((x, -depth / 2, z)) for x, z in poly]
    bk = [bm.verts.new((x, depth / 2, z)) for x, z in poly]
    bm.faces.new(fr)
    bm.faces.new(bk[::-1])
    n = len(poly)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((fr[j], fr[i], bk[i], bk[j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if ch > 0:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=ch, segments=1, affect="EDGES", clamp_overlap=True,
                        profile=0.5)
    strip_seams(bm, axis=1)
    return bm


# --------------------------------------------------------------------------------------------------
# layout (metres). Bed spans x [BX0, BX1], customer side toward -Y, handles toward +X
# --------------------------------------------------------------------------------------------------
BX0, BX1 = -0.66, 0.64
BW = 0.39                      # inner half width (board inner faces)
BT = 0.036                     # board thickness
Z_SH0, Z_SH1 = 0.46, 0.54      # shafts (frame beams)
Z_FL = 0.58                    # floor top
XW, RW, YW = -0.32, 0.41, 0.535  # wheel centre x, radius, |y| (left of centre: the board's right half stays visible)
PX0, PX1, PY = BX0 + 0.014, BX1 - 0.014, BW + 0.03    # corner poles
FRONT_TOP, BACK_TOP = 1.55, 1.79
CL_TH = 0.018                  # awning cloth thickness
AW_X0, AW_X1 = PX0 - 0.10, PX1 + 0.10
AW_Y0, AW_Y1 = -PY - 0.2, PY + 0.07
STRIPE_W = 0.148


def aw_z(x, y):
    """Top surface height of the awning cloth."""
    t = (min(max(y, -PY), PY) + PY) / (2 * PY)
    z = FRONT_TOP + 0.043 + t * (BACK_TOP - FRONT_TOP)
    xc, hw = (PX0 + PX1) / 2, (PX1 - PX0) / 2
    dx = abs(x - xc)
    if dx < hw:
        z -= 0.04 * (1 - (dx / hw) ** 2) * math.sin(math.pi * t) ** 0.7
    else:
        z -= 0.42 * (dx - hw) + 0.6 * (dx - hw) ** 2
    if y < -PY:
        d = -PY - y
        z -= 0.36 * d + 0.8 * d * d
        z += 0.008 * math.sin(2 * math.pi * (x - AW_X0) / (STRIPE_W * 2)) * (d / 0.2)
    elif y > PY:
        z -= 0.30 * (y - PY)
    return z


# ---------------------------------------------------------------- frame: shafts, axle, legs, floor
for sy in (-1, 1):
    y = sy * 0.30
    pts = [(BX0 - 0.05, y, 0.50), (BX1 - 0.05, y, 0.50), (BX1 + 0.32, y, 0.512), (1.12, y, 0.535),
           (1.24, y, 0.556), (1.31, y, 0.566)]
    A.add(mk_tube(pts, [0.043, 0.043, 0.039, 0.033, 0.031, 0.03], segs=8), rid=WOOD, sharp=50, tw=0.9)
# crossbar handle with a worn leather wrap
A.add(mk_tube([(1.25, -0.30, 0.562), (1.25, 0.30, 0.562)], 0.026, segs=8, cap0=False, cap1=False), rid=WOOD,
      sharp=50)
A.add(mk_tube([(1.25, -0.13, 0.562), (1.25, -0.04, 0.562), (1.25, 0.05, 0.562), (1.25, 0.13, 0.562)],
              0.032, segs=8), rid=LEATHER, sharp=50, tw=1.1)
# axle beam (along Y) and legs at the handle end
A.add(mk_box(0.94, 0.082, 0.10, ch=0.008, wob=0.002, seed=3), T(XW, 0, 0.41) @ Rz(90), rid=WOOD_DARK,
      tw=0.6, sharp=30)
for sy in (-1, 1):   # no wobble: the feet must sit exactly on the ground plane
    A.add(mk_box(0.475, 0.064, 0.064, ch=0.008), T(BX1 - 0.09, sy * 0.31, 0.23885) @ Rx(-sy * 3.0) @ Ry(90),
          rid=WOOD, tw=0.8, sharp=30)
# floor planks (mostly hidden)
for i in range(5):
    w = (2 * BW - 4 * 0.004) / 5
    y = -BW + w / 2 + i * (w + 0.004)
    A.add(mk_box(BX1 - BX0 - 2 * BT, w, 0.04, ch=0.005, wob=0.0015, seed=10 + i), T((BX0 + BX1) / 2, y, Z_FL - 0.02)
          @ Rz(RNG.normal(0, 0.25)), rid=WOOD, tw=0.55, sharp=30)

# ---------------------------------------------------------------- boards (painted), front lower than back
BOARD_ROWS = {"front": [(Z_SH1 + 0.015, 0.646), (0.650, 0.742)],
              "back": [(Z_SH1 + 0.015, 0.660), (0.664, 0.770), (0.774, 0.868)],
              "end": [(Z_SH1 + 0.015, 0.662), (0.666, 0.800)]}
for side, sy in (("front", -1), ("back", 1)):
    for k, (z0, z1) in enumerate(BOARD_ROWS[side]):
        L = BX1 - BX0 + 0.004 + RNG.normal(0, 0.004)
        bm = mk_box(L, BT, z1 - z0, ch=0.007, wob=0.0025, seed=20 + k + (10 if sy > 0 else 0))
        A.add(bm, T((BX0 + BX1) / 2 + RNG.normal(0, 0.004), sy * (BW + BT / 2), (z0 + z1) / 2) @ Rx(RNG.normal(0, 0.6)),
              rid=PAINT, aux=1.0 if side == "front" else 0.0, tw=1.25 if side == "front" else 0.9, sharp=30)
for sx, x in ((-1, BX0 + BT / 2), (1, BX1 - BT / 2)):
    for k, (z0, z1) in enumerate(BOARD_ROWS["end"]):
        bm = mk_box(2 * BW + 0.002, BT, z1 - z0, ch=0.007, wob=0.0025, seed=40 + k + sx)
        A.add(bm, T(x, 0, (z0 + z1) / 2) @ Rz(90) @ Rx(RNG.normal(0, 0.6)), rid=PAINT, tw=1.0, sharp=30)
# iron corner straps with rivets (aux = rivet spacing class: 1 front, 2 end, 3 back)
for x, sxn in ((BX0 + 0.075, -1), (BX1 - 0.075, 1)):
    for sy, rows, cls in ((-1, BOARD_ROWS["front"], 1), (1, BOARD_ROWS["back"], 3)):
        z0, z1 = rows[0][0] + 0.01, rows[-1][1] - 0.012
        A.add(mk_box(z1 - z0, 0.05, 0.006, ch=0.0015),
              basis((0, 0, 1), (1, 0, 0), (x, sy * (BW + BT + 0.003), (z0 + z1) / 2)),
              rid=IRON, aux=float(cls), tw=1.2 if sy < 0 else 0.9, sharp=30)
    zs = BOARD_ROWS["end"]
    z0, z1 = zs[0][0] + 0.01, zs[-1][1] - 0.012
    for sy in (-1, 1):
        A.add(mk_box(z1 - z0, 0.05, 0.006, ch=0.0015),
              basis((0, 0, 1), (0, 1, 0), (BX0 - 0.003 if sxn < 0 else BX1 + 0.003, sy * (BW - 0.07), (z0 + z1) / 2)),
              rid=IRON, aux=2.0, tw=1.0, sharp=30)

# ---------------------------------------------------------------- corner poles, rails, rope ties
POLES = {(-1, -1): FRONT_TOP, (1, -1): FRONT_TOP, (-1, 1): BACK_TOP, (1, 1): BACK_TOP}
for (sx, sy), top in POLES.items():
    x = PX0 if sx < 0 else PX1
    y = sy * PY
    lean = Vector((RNG.normal(0, 0.006), RNG.normal(0, 0.006), 0))
    pts = [Vector((x, y, Z_SH0)), Vector((x, y, 0.95)) + lean * 0.5, Vector((x, y, top)) + lean]
    A.add(mk_tube(pts, [0.037, 0.035, 0.032], segs=8, cap1=False), rid=WOOD, sharp=50, tw=1.0)
    # rope lashing just under the rail (aux 5 = ring rope)
    A.add(mk_torus(0.037, 0.009, 10, 5), T(*(Vector((x, y, top - 0.05)) + lean)), rid=ROPE, aux=5.0, sharp=60)
    A.add(mk_torus(0.037, 0.009, 10, 5), T(*(Vector((x, y, top - 0.072)) + lean)) @ Rz(17), rid=ROPE, aux=5.0,
          sharp=60)
# rails end at the poles (the cloth droops beyond them)
for sy, z in ((-1, FRONT_TOP), (1, BACK_TOP)):
    A.add(mk_tube([(PX0, sy * PY, z), ((PX0 + PX1) / 2, sy * PY, z - 0.004), (PX1, sy * PY, z)], 0.024, segs=6,
                  cap0=False, cap1=False),
          rid=WOOD, sharp=50, tw=0.6)
for sx in (-1, 1):
    x = PX0 if sx < 0 else PX1
    A.add(mk_tube([(x, -PY, FRONT_TOP - 0.004), (x, PY, BACK_TOP - 0.004)], 0.021, segs=6, cap0=False, cap1=False),
          rid=WOOD, sharp=50,
          tw=0.5)

# ---------------------------------------------------------------- awning cloth + scalloped valances


def mk_awning(nu=24, nv=10):
    bm = bmesh.new()
    lcc = bm.verts.layers.float_vector.new("lcc")
    top = [[None] * (nv + 1) for _ in range(nu + 1)]
    bot = [[None] * (nv + 1) for _ in range(nu + 1)]
    for i in range(nu + 1):
        x = AW_X0 + (AW_X1 - AW_X0) * i / nu
        for j in range(nv + 1):
            fy = j / nv
            fy = fy if j == 0 or j == nv else fy + 0.0
            y = AW_Y0 + (AW_Y1 - AW_Y0) * fy
            z = aw_z(x, y)
            vt = bm.verts.new((x, y, z))
            vt[lcc] = Vector((x, y, 0.0))
            vb = bm.verts.new((x, y, z - CL_TH))
            vb[lcc] = Vector((x, y, -CL_TH))
            top[i][j], bot[i][j] = vt, vb
    for i in range(nu):
        for j in range(nv):
            bm.faces.new((top[i][j], top[i + 1][j], top[i + 1][j + 1], top[i][j + 1]))
            bm.faces.new((bot[i][j], bot[i][j + 1], bot[i + 1][j + 1], bot[i + 1][j]))
    ring = [(i, 0) for i in range(nu)] + [(nu, j) for j in range(nv)] + \
           [(i, nv) for i in range(nu, 0, -1)] + [(0, j) for j in range(nv, 0, -1)]
    for k in range(len(ring)):
        (i0, j0), (i1, j1) = ring[k], ring[(k + 1) % len(ring)]
        bm.faces.new((top[i0][j0], bot[i0][j0], bot[i1][j1], top[i1][j1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for k in range(len(ring)):
        (i0, j0), (i1, j1) = ring[k], ring[(k + 1) % len(ring)]
        for g in (top, bot):
            e = bm.edges.get((g[i0][j0], g[i1][j1]))
            if e:
                e.seam = True
    for (i, j) in ((0, 0), (nu, 0), (nu, nv), (0, nv)):   # cut the rim band into four strips
        e = bm.edges.get((top[i][j], bot[i][j]))
        if e:
            e.seam = True
    return bm


def cloth_rid(f):
    return CLOTH_UNDER if f.normal.z < -0.5 else CLOTH


A.add(mk_awning(), rid=CLOTH, rid_fn=cloth_rid, sharp=70,
      tw_fn=lambda f: 1.15 if f.normal.z > 0.5 else (0.55 if f.normal.z < -0.5 else 0.8))


def mk_valance(p0, p1, n_sc, H0=0.09, D=0.062, th=0.011, inward=Vector((0, 1, 0)), sub=6):
    """Scalloped strip hanging under the cloth edge from p0 to p1 (top edge follows the cloth).
    lcc = (along, height above the scalloped bottom edge, 0)."""
    bm = bmesh.new()
    lcc = bm.verts.layers.float_vector.new("lcc")
    p0, p1 = Vector(p0), Vector(p1)
    L = (p1 - p0).length
    n = n_sc * sub
    cols = []
    for i in range(n + 1):
        f = i / n
        p = p0.lerp(p1, f)
        ztop = aw_z(p.x, p.y) - CL_TH + 0.004
        sc = math.sin(math.pi * ((i % sub) / sub)) if i % sub else 0.0
        h = H0 + D * sc ** 0.8
        s_al = f * L + (p0.x if abs(p1.x - p0.x) > 1e-6 else p0.y)
        vt = bm.verts.new((p.x, p.y, ztop))
        vb = bm.verts.new((p.x, p.y, ztop - h))
        it = bm.verts.new(Vector((p.x, p.y, ztop)) + inward * th)
        ib = bm.verts.new(Vector((p.x, p.y, ztop - h)) + inward * th)
        for v, hh in ((vt, h), (vb, 0.0), (it, h), (ib, 0.0)):
            v[lcc] = Vector((s_al, hh, 0.0))
        cols.append((vt, vb, it, ib))
    for i in range(n):
        a, b = cols[i], cols[i + 1]
        bm.faces.new((a[0], a[1], b[1], b[0]))
        bm.faces.new((a[2], b[2], b[3], a[3]))
        bm.faces.new((a[1], a[3], b[3], b[1]))
    for c in (cols[0], cols[-1]):
        bm.faces.new((c[0], c[2], c[3], c[1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for i in range(n):  # seams between front / back / rim
        a, b = cols[i], cols[i + 1]
        for e in (bm.edges.get((a[1], b[1])), bm.edges.get((a[3], b[3]))):
            if e:
                e.seam = True
    for c in (cols[0], cols[-1]):
        for e in (bm.edges.get((c[0], c[1])), bm.edges.get((c[2], c[3]))):
            if e:
                e.seam = True
    # outward normals: flip if the strip faces inward
    return bm


for p0, p1, n_sc, inw, w_out in (((AW_X0, AW_Y0, 0), (AW_X1, AW_Y0, 0), 8, Vector((0, 1, 0)), 1.2),
                                 ((AW_X0, AW_Y0 + 0.004, 0), (AW_X0, AW_Y1, 0), 6, Vector((1, 0, 0)), 1.0),
                                 ((AW_X1, AW_Y0 + 0.004, 0), (AW_X1, AW_Y1, 0), 6, Vector((-1, 0, 0)), 0.9)):
    A.add(mk_valance(p0, p1, n_sc, inward=inw), rid=CLOTH, aux=2.0, sharp=60,
          tw_fn=lambda f, inw=inw, w=w_out: 0.6 if f.normal.dot(inw) > 0.5 else w)

# ---------------------------------------------------------------- wheels
FELLOE = [(0.322, -0.040), (0.398, -0.043), (RW, -0.031), (RW, 0.031), (0.398, 0.043), (0.322, 0.040)]


def tread_rid(f):
    c = f.calc_center_median()
    return TREAD if math.hypot(c.x, c.y) > 0.402 else WOOD


for side in (-1, 1):
    W = T(XW, side * YW, RW) @ Rx(90 if side < 0 else -90)   # wheel local Z -> outward; a rim vertex at the bottom
    A.add(mk_revolve_closed(FELLOE, 24, seam_idx=(1, 4, 0, 5), merid=6), W, rid=WOOD, rid_fn=tread_rid, sharp=40,
          tw=1.0)
    hub = [(0.060, -0.10), (0.070, -0.086), (0.079, -0.045), (0.083, 0.0), (0.078, 0.04), (0.068, 0.072),
           (0.064, 0.084), (0.055, 0.098), (0.031, 0.11), (0.0, 0.115)]
    A.add(mk_lathe(hub, 10, cap0=False, seam_deg=50, merid=2), W, rid=HUB, sharp=55, axis="z", tw=1.1)
    for k in range(8):
        ang = 2 * math.pi * k / 8 + math.radians(11 * side)
        d = Vector((math.cos(ang), math.sin(ang), 0))
        p0 = d * 0.06 + Vector((0, 0, -0.012))
        p1 = d * 0.335 + Vector((0, 0, 0.012))
        newer = side < 0 and k == 2
        A.add(mk_tube([p0, p0.lerp(p1, 0.5), p1], [0.027, 0.024, 0.021], segs=6, cap0=False, cap1=False), W, rid=WOOD,
              aux=1.0 if newer else 0.0, sharp=55, tw=0.9)
        if newer:   # replaced spoke, lashed with rope
            mid = p0.lerp(p1, 0.56)
            for dd in (-0.021, 0.0, 0.021):
                q = mid + d * dd
                rot = Vector((0, 0, 1)).rotation_difference(d).to_matrix().to_4x4()
                A.add(mk_torus(0.029, 0.0075, 8, 4), W @ T(*q) @ rot, rid=ROPE, aux=5.0, sharp=60, tw=1.2)
# wheel chock under the front wheel (tangent to the tyre)
A.add(mk_extrude([(0.0, 0.0), (0.16, 0.0), (0.16, 0.058), (0.12, 0.075)], 0.10, ch=0.006),
      T(XW + 0.119, -YW, 0.0), rid=WOOD_DARK, sharp=30, tw=0.9)

# ---------------------------------------------------------------- crate with straw and flask tops (left)
CRATE = T(BX0 + 0.245, 0.075, Z_FL) @ Rz(6.0)
CW, CD, CH = 0.37, 0.33, 0.25
for k, (sx, sy, x, y) in enumerate(((CW, 0.024, 0, -CD / 2 + 0.012), (CW, 0.024, 0, CD / 2 - 0.012))):
    A.add(mk_box(sx, sy, CH, ch=0.006, wob=0.002, seed=60 + k), CRATE @ T(x, y, CH / 2), rid=PINE,
          aux=1.0 if k == 0 else 0.0, tw=1.15 if k == 0 else 0.8, sharp=30)
for k, x in enumerate((-CW / 2 + 0.012, CW / 2 - 0.012)):
    A.add(mk_box(CD - 0.048, 0.024, CH - 0.004, ch=0.006, wob=0.002, seed=63 + k), CRATE @ T(x, 0, CH / 2) @ Rz(90),
          rid=PINE, tw=0.9, sharp=30)
for sx in (-1, 1):   # corner battens on the front
    A.add(mk_box(CH + 0.006, 0.032, 0.03, ch=0.005), CRATE @ T(sx * (CW / 2 - 0.022), -CD / 2 - 0.007, CH / 2 + 0.002)
          @ Ry(90), rid=PINE, tw=0.9, sharp=30)


def mk_straw(w, d, nx=8, ny=7, seed=1.0):
    bm = bmesh.new()
    vs = []
    for i in range(nx + 1):
        row = []
        for j in range(ny + 1):
            x = -w / 2 + w * i / nx
            y = -d / 2 + d * j / ny
            edge = min(i, nx - i, j, ny - j)
            h = 0.012 + 0.018 * mnoise.noise(Vector((x * 9 + seed, y * 9, 0))) + (0.008 if edge > 0 else -0.004)
            if edge > 0 and (i * 7 + j * 3) % 5 == 0:
                h += 0.03
            row.append(bm.verts.new((x + 0.004 * mnoise.noise(Vector((y * 30, x * 30, 1))), y, h)))
        vs.append(row)
    for i in range(nx):
        for j in range(ny):
            bm.faces.new((vs[i][j], vs[i + 1][j], vs[i + 1][j + 1], vs[i][j + 1]))
    return bm


A.add(mk_straw(CW - 0.05, CD - 0.05), CRATE @ T(0, 0, CH - 0.035), rid=STRAW, sharp=80, tw=0.8)
FLASK_TOP = [(0.032, -0.02), (0.05, 0.0), (0.055, 0.03), (0.045, 0.062), (0.024, 0.08), (0.015, 0.088),
             (0.0145, 0.12), (0.0185, 0.124), (0.0185, 0.13)]
for k, (x, y, col, tilt) in enumerate(((-0.09, -0.055, 3, 8), (0.025, -0.07, 1, -6), (0.10, 0.055, 0, 5),
                                       (-0.065, 0.07, 2, -9))):
    M = CRATE @ T(x, y, CH - 0.03) @ Rx(tilt) @ Ry(tilt * 0.6)
    A.add(mk_lathe(FLASK_TOP, 8, cap0=False, phase=0.3 * k, merid=2), M, rid=GLASS, aux=float(col),
          prand=0.55 + 0.1 * k, sharp=55, tw=1.0)
    A.add(mk_lathe([(0.0195, 0.0), (0.021, 0.004), (0.021, 0.022), (0.016, 0.03), (0.0, 0.032)], 6, cap0=False),
          M @ T(0, 0, 0.123), rid=CORK, aux=1.0 if k % 2 else 0.0, sharp=50, tw=1.0)

# ---------------------------------------------------------------- display riser with bottles (middle)
RX0, RX1 = -0.20, 0.315
A.add(mk_box(RX1 - RX0, 0.30, 0.28, ch=0.008, wob=0.002, seed=70), T((RX0 + RX1) / 2, 0.215, Z_FL + 0.14),
      rid=WOOD, tw=0.8, sharp=30)
A.add(mk_box(RX1 - RX0, 0.27, 0.14, ch=0.008, wob=0.002, seed=71), T((RX0 + RX1) / 2, -0.07, Z_FL + 0.07),
      rid=WOOD, tw=0.8, sharp=30)
Z_STEP_F, Z_STEP_B = Z_FL + 0.14, Z_FL + 0.28

BOTTLES = {
    "square": [(0.0, 0.0), (0.041, 0.0), (0.046, 0.008), (0.046, 0.15), (0.04, 0.168), (0.016, 0.19),
               (0.0145, 0.215), (0.018, 0.219), (0.018, 0.226)],
    "round": [(0.0, 0.0), (0.03, 0.002), (0.055, 0.022), (0.064, 0.058), (0.056, 0.094), (0.036, 0.114),
              (0.0165, 0.124), (0.0155, 0.162), (0.0195, 0.166), (0.0195, 0.173)],
    "cone": [(0.0, 0.0), (0.06, 0.0), (0.063, 0.008), (0.046, 0.07), (0.019, 0.118), (0.0175, 0.148),
             (0.0215, 0.152), (0.0215, 0.159)],
    "vial": [(0.0, 0.0), (0.018, 0.0), (0.021, 0.008), (0.021, 0.108), (0.015, 0.118), (0.0135, 0.128),
             (0.0165, 0.132), (0.0165, 0.138)],
    "jar": [(0.0, 0.0), (0.05, 0.0), (0.056, 0.01), (0.057, 0.072), (0.047, 0.088), (0.036, 0.094),
            (0.0365, 0.106), (0.04, 0.109), (0.04, 0.114)],
    "hero": [(0.0, 0.0), (0.05, 0.004), (0.088, 0.035), (0.104, 0.085), (0.095, 0.135), (0.066, 0.168),
             (0.030, 0.186), (0.0265, 0.25), (0.0325, 0.256), (0.0325, 0.266)],
}
# (shape, x, y, z0, colour 0 green 1 red 2 amber 3 teal, icon 0 none 1 heart 2 drop 3 leaf 4 flame, segs, yaw)
HERO_X, HERO_Y = 0.075, 0.195
SHELF = [("square", -0.11, 0.205, Z_STEP_B, 0, 3, 4, 8), ("hero", HERO_X, HERO_Y, Z_STEP_B + 0.012, 0, 0, 12, 0),
         ("jar", 0.247, 0.215, Z_STEP_B, 3, 2, 10, -12), ("round", -0.11, -0.10, Z_STEP_F, 1, 1, 10, 10),
         ("vial", 0.0, -0.125, Z_STEP_F, 1, 0, 8, 0), ("vial", 0.055, -0.07, Z_STEP_F, 3, 0, 8, 20),
         ("cone", 0.205, -0.11, Z_STEP_F, 2, 4, 8, -15)]
for k, (shape, x, y, z0, colr, icon, segs, yaw) in enumerate(SHELF):
    sc = 1.0 if shape == "hero" else 1.15   # stylised: the goods are a little oversized so they read
    prof = [(r * sc, z * sc) for r, z in BOTTLES[shape] if r > 0.0]   # open bottom: it sits on the shelf
    M = T(x, y, z0) @ Rz(yaw)
    tw = 1.35 if shape == "hero" else 1.25
    A.add(mk_lathe(prof, segs, phase=math.radians(45) if shape == "square" else 0.0, cap0=False, seam_deg=72,
                   seam_phase=segs // 4, merid=2 if segs >= 8 else 1), M, rid=GLASS, aux=float(colr + 10 * icon),
          prand=0.15 + 0.11 * k, sharp=50 if shape != "square" else 40, tw=tw)
    rn, top = prof[-1][0], prof[-1][1]
    cork = [(rn - 0.001, 0.0), (rn + 0.0028, 0.0045), (rn + 0.0028, 0.024), (rn - 0.002, 0.032), (0.0, 0.034)]
    A.add(mk_lathe(cork, 8 if rn > 0.02 else 6, cap0=False), M @ T(0, 0, top - 0.004), rid=CORK,
          aux=1.0 if k in (0, 3, 6) else 0.0, sharp=50, tw=1.1)
# ring stand under the hero flask
A.add(mk_torus(0.062, 0.014, 12, 5), T(HERO_X, HERO_Y, Z_STEP_B + 0.012), rid=WOOD_DARK, sharp=60, tw=1.0)

# ---------------------------------------------------------------- burlap sack leaning on the end board
SACK = [(0.0, 0.0), (0.11, 0.004), (0.145, 0.04), (0.152, 0.12), (0.138, 0.2), (0.1, 0.255), (0.058, 0.288),
        (0.052, 0.3), (0.064, 0.318), (0.066, 0.332), (0.045, 0.342), (0.0, 0.35)]
SACK = [(r * 0.84, z * 0.9) for r, z in SACK]
bm = mk_lathe(SACK, 10, cap0=False, seam_deg=60, seam_phase=3, merid=2)
for v in bm.verts:   # slump: squash, lean toward the end board, lumpy cloth
    z = v.co.z
    n = mnoise.noise(v.co * 7.0 + Vector((3, 1, 2)))
    r = 1.0 + 0.09 * n + (0.06 * math.sin(3 * math.atan2(v.co.y, v.co.x) + z * 9) if z > 0.02 else 0)
    if z > 0.27:   # ruffled mouth above the tie
        r *= 1.0 + 0.14 * math.sin(7 * math.atan2(v.co.y, v.co.x) + 1.3)
    v.co.x *= r * 1.05
    v.co.y *= r * 0.93
    v.co.x += 0.06 * (z / 0.31) ** 1.6
    v.co.z = z * (0.96 - 0.04 * math.cos(math.atan2(v.co.y, v.co.x)))
SACK_M = T(BX1 - 0.178, -0.13, Z_FL) @ Rz(-12)
A.add(bm, SACK_M, rid=BURLAP, aux=1.0, sharp=70, tw=1.0)
A.add(mk_torus(0.05, 0.009, 10, 5), SACK_M @ T(0.051, 0, 0.262) @ Ry(13), rid=ROPE, aux=5.0, sharp=60)

# ---------------------------------------------------------------- slate price board on the front board
SLATE_X = 0.49
A.add(mk_box(0.20, 0.016, 0.15, ch=0.005), T(SLATE_X, -(BW + BT + 0.013), 0.668) @ Rx(-6), rid=SLATE, 
      tw=1.35, sharp=30)
A.add(mk_lathe([(0.0055, 0.0), (0.0055, 0.006), (0.0, 0.008)], 6, cap0=False),
      T(SLATE_X, -(BW + BT + 0.002), 0.737) @ Rx(90), rid=IRON, sharp=50, tw=0.6)

# ---------------------------------------------------------------- sign arm (front-left) + hanging sign
SIGN_Z = 1.345
A.add(mk_box(0.47, 0.055, 0.06, ch=0.008, wob=0.002, seed=90), T(PX0 - 0.215, -PY, SIGN_Z) @ Ry(-1.5), rid=WOOD,
      tw=0.9, sharp=30)
A.add(mk_tube([(PX0 - 0.01, -PY, 1.09), (PX0 - 0.21, -PY, SIGN_Z - 0.035)], 0.019, segs=6, cap0=False, cap1=False),
      rid=WOOD, sharp=50, tw=0.8)
SIGN_X = PX0 - 0.245
for dx in (-0.115, 0.115):   # iron eyes under the arm
    A.add(mk_torus(0.012, 0.0036, 8, 4), T(SIGN_X + dx, -PY, SIGN_Z - 0.036) @ Rx(90), rid=IRON, sharp=60, tw=0.8)
PIVOTS[G_SIGN] = Vector((SIGN_X, -PY, SIGN_Z - 0.036))
SBOARD = [(-0.14, -0.065), (0.14, -0.065), (0.14, -0.19)] + \
         [(0.1625 * math.sin(a), -0.1075 - 0.1625 * math.cos(a))
          for a in np.linspace(math.radians(59.5), -math.radians(59.5), 9)[1:-1]] + [(-0.14, -0.19)]
sign_m = T(*PIVOTS[G_SIGN])
A.add(mk_extrude([(x, z) for x, z in SBOARD], 0.04, ch=0.007), sign_m, rid=SIGN, grp=G_SIGN, tw=1.6,
      sharp=30)
for dx in (-0.115, 0.115):
    A.add(mk_tube([(dx, 0, -0.004), (dx * 1.02, 0, -0.035), (dx * 1.05, 0, -0.07)], 0.0065, segs=5, cap0=False,
                  cap1=False), sign_m, rid=ROPE, grp=G_SIGN, sharp=60, tw=1.0)

# ---------------------------------------------------------------- crooked lantern arm (front-right) + lantern
ARM = [(PX1 + 0.005, -PY, 1.20), (PX1 + 0.13, -PY - 0.02, 1.28), (PX1 + 0.25, -PY - 0.035, 1.335),
       (PX1 + 0.33, -PY - 0.04, 1.355), (PX1 + 0.40, -PY - 0.042, 1.358)]
A.add(mk_tube(ARM, [0.031, 0.027, 0.024, 0.022, 0.021], segs=7, cap0=False), rid=WOOD, sharp=50, tw=0.9)
A.add(mk_tube([(PX1 + 0.005, -PY, 1.04), (PX1 + 0.12, -PY - 0.018, 1.268)], 0.017, segs=6, cap0=False, cap1=False),
      rid=WOOD, sharp=50, tw=0.7)
HOOK = Vector((PX1 + 0.385, -PY - 0.042, 1.338))
A.add(mk_tube([HOOK + Vector((0, 0, 0.022)), HOOK, HOOK + Vector((0.013, 0, -0.013)), HOOK + Vector((0.022, 0, 0.0))],
              0.0042, segs=5, cap0=False, cap1=False), rid=IRON, sharp=60, tw=0.8)
PIVOTS[G_LANTERN] = HOOK + Vector((0.007, 0, -0.013))
lm = T(*PIVOTS[G_LANTERN]) @ Matrix.Scale(1.22, 4)
A.add(mk_torus(0.016, 0.0042, 10, 4), lm @ T(0, 0, -0.016) @ Rx(90), rid=BRASS, grp=G_LANTERN, sharp=60, tw=1.0)
A.add(mk_lathe([(0.0, -0.03), (0.011, -0.034), (0.013, -0.046), (0.074, -0.098), (0.078, -0.106), (0.07, -0.112),
                (0.07, -0.124)], 6, cap1=False, phase=math.radians(30), seam_deg=30), lm, rid=BRASS, grp=G_LANTERN,
      sharp=40, tw=1.25)
A.add(mk_lathe([(0.061, -0.258), (0.061, -0.124)], 6, cap0=False, cap1=False, phase=math.radians(30)), lm,
      rid=FLAME, grp=G_LANTERN, sharp=40, tw=1.4)
for k in range(6):
    a_ = math.radians(30 + 60 * k)
    A.add(mk_box(0.0115, 0.0115, 0.138), lm @ T(0.064 * math.cos(a_), 0.064 * math.sin(a_), -0.191)
          @ Rz(math.degrees(a_)), rid=BRASS, grp=G_LANTERN, tw=1.0, sharp=30)
A.add(mk_lathe([(0.07, -0.256), (0.077, -0.264), (0.071, -0.278), (0.042, -0.29), (0.0, -0.294)], 6,
               cap0=False, phase=math.radians(30), seam_deg=30), lm, rid=BRASS, grp=G_LANTERN, sharp=40, tw=1.1)

# ---------------------------------------------------------------- drying herb bundles under the front rail
for g, x, drop, rot in ((G_HERB_A, PX1 - 0.30, 0.15, 20.0), (G_HERB_B, PX1 - 0.17, 0.105, 55.0)):
    piv = Vector((x, -PY, FRONT_TOP - 0.024))
    PIVOTS[g] = piv
    hm = T(*piv)
    A.add(mk_tube([(0, 0, 0), (0.002, 0, -drop * 0.5), (0, 0, -drop)], 0.0035, segs=4, cap0=False, cap1=False), hm,
          rid=ROPE, grp=g, sharp=60, tw=0.6)
    prof = [(0.0, -drop + 0.03), (0.016, -drop + 0.026), (0.02, -drop + 0.004), (0.012, -drop - 0.012),
            (0.034, -drop - 0.045), (0.056, -drop - 0.1), (0.06, -drop - 0.155), (0.045, -drop - 0.2),
            (0.022, -drop - 0.235), (0.0, -drop - 0.25)]
    jag = [1.0, 0.5, 0.86, 0.46, 0.97, 0.56, 0.8, 0.44, 0.93, 0.52, 0.88, 0.48, 1.0, 0.55]
    hb = mk_lathe(prof, 14, jag=jag, phase=0.4 * g, seam_deg=70, merid=2)
    for v in hb.verts:
        rr = math.hypot(v.co.x, v.co.y)
        z = v.co.z
        if z > -drop + 0.002:          # twig tuft above the tie: thin, spiky
            if rr > 1e-6:
                k = 0.55 + 0.6 * (0.5 + 0.5 * mnoise.noise(v.co * 90.0 + Vector((g, 2.0, 0.0))))
                v.co.x *= k
                v.co.y *= k
            continue
        if rr > 1e-6:
            k = 1.0 + 0.16 * mnoise.noise(v.co * 40.0 + Vector((g * 3.1, 0.0, 0.0)))
            v.co.x *= k
            v.co.y *= k
            a = math.atan2(v.co.y, v.co.x)
            if z < -drop - 0.17:      # ragged leaf tips: every lobe ends at its own length
                v.co.z -= 0.03 * (0.5 + 0.5 * math.sin(a * 5.0 + g * 1.7)) * (-(z + drop + 0.17) / 0.08)
    A.add(hb, hm @ Rz(rot), rid=HERBS, grp=g, sharp=55, tw=1.1)
    A.add(mk_torus(0.0145, 0.0048, 8, 4), hm @ T(0, 0, -drop - 0.012), rid=ROPE, aux=5.0, grp=g, sharp=60, tw=0.8)

log("parts", A.parts)

# --------------------------------------------------------------------------------------------------
# mesh object, recentre (origin at the ground centre of the bounding box)
# --------------------------------------------------------------------------------------------------
ME = bpy.data.meshes.new("PotionCart")
A.bm.to_mesh(ME)
A.bm.free()
OB = bpy.data.objects.new("PotionCart_All", ME)
COL.objects.link(OB)
co = np.empty(len(ME.vertices) * 3, np.float32)
ME.vertices.foreach_get("co", co)
co = co.reshape(-1, 3)
lo, hi = co.min(0), co.max(0)
OFF = Vector(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]))
ME.transform(Matrix.Translation(-OFF))
for g in PIVOTS:
    PIVOTS[g] = PIVOTS[g] - OFF
DIMS = Vector(tuple(hi - lo))
ME.update()
TRIS = sum(len(p.vertices) - 2 for p in ME.polygons)
log("verts", len(ME.vertices), "faces", len(ME.polygons), "tris", TRIS, "dims m", [round(v, 3) for v in DIMS],
    "offset", [round(v, 3) for v in OFF])

# --------------------------------------------------------------------------------------------------
# UVs: seams + ABF, smart projection for boxes, texel weighting, one CONCAVE pack
# --------------------------------------------------------------------------------------------------


def _hull(pts):
    pts = sorted(set(pts))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo_, hi_ = [], []
    for q in pts:
        while len(lo_) >= 2 and cross(lo_[-2], lo_[-1], q) <= 0:
            lo_.pop()
        lo_.append(q)
    for q in reversed(pts):
        while len(hi_) >= 2 and cross(hi_[-2], hi_[-1], q) <= 0:
            hi_.pop()
        hi_.append(q)
    return lo_[:-1] + hi_[:-1]


def _min_rect_angle(pts):
    """Rotation (radians) that minimises the axis-aligned bounding box of a point set (rotating calipers)."""
    h = np.array(_hull([(round(float(x), 7), round(float(y), 7)) for x, y in pts]))
    if len(h) < 3:
        return 0.0
    best = (1e30, 0.0)
    for i in range(len(h)):
        e = h[(i + 1) % len(h)] - h[i]
        a = -math.atan2(e[1], e[0])
        c, s_ = math.cos(a), math.sin(a)
        r = h @ np.array([[c, s_], [-s_, c]])
        area = np.ptp(r[:, 0]) * np.ptp(r[:, 1])
        if area < best[0]:
            best = (area, a)
    return best[1]


def _skyline(rects, gap):
    """Bottom-left skyline packing in the unit square. rects: [(w, h)]. Returns [(x, y, rotated)] or None."""
    order = sorted(range(len(rects)), key=lambda i: -max(rects[i]))
    sky = [[0.0, 0.0, 1.0]]
    out = [None] * len(rects)
    for i in order:
        best = None
        for w, h, rot in ((rects[i][0] + gap, rects[i][1] + gap, False), (rects[i][1] + gap, rects[i][0] + gap, True)):
            if w > 1.0:
                continue
            for k in range(len(sky)):
                x = sky[k][0]
                if x + w > 1.0 + 1e-12:
                    break
                y, waste, rem, j = 0.0, 0.0, w, k
                segs = []
                while rem > 1e-12 and j < len(sky):
                    take = min(rem, sky[j][2])
                    segs.append((sky[j][1], take))
                    y = max(y, sky[j][1])
                    rem -= take
                    j += 1
                if y + h > 1.0 + 1e-12:
                    continue
                waste = sum((y - sy_) * tw_ for sy_, tw_ in segs)
                score = (round(y + h, 6), waste, x)
                if best is None or score < best[0]:
                    best = (score, k, x, y, w, h, rot)
        if best is None:
            return None
        _, k, x, y, w, h, rot = best
        out[i] = (x, y, rot)
        new_sky, x1 = [], x + w
        for seg in sky:
            sx0, sx1 = seg[0], seg[0] + seg[2]
            if sx1 <= x + 1e-12 or sx0 >= x1 - 1e-12:
                new_sky.append(seg)
                continue
            if sx0 < x:
                new_sky.append([sx0, seg[1], x - sx0])
            if sx1 > x1:
                new_sky.append([x1, seg[1], sx1 - x1])
        new_sky.append([x, y + h, w])
        new_sky.sort(key=lambda q: q[0])
        merged = []
        for seg in new_sky:
            if merged and abs(merged[-1][1] - seg[1]) < 1e-12 and abs(merged[-1][0] + merged[-1][2] - seg[0]) < 1e-9:
                merged[-1][2] += seg[2]
            else:
                merged.append(seg)
        sky = merged
    return out


def pack_skyline(bm, uv, islands, gap):
    """Rotate every island to its minimum-area rectangle, then binary-search the largest common scale
    that still packs all rectangles (plus a fixed pixel gap) into the 0..1 square."""
    data = []
    for isl in islands:
        loops = [lp for f in isl for lp in f.loops]
        pts = np.array([tuple(lp[uv].uv) for lp in loops], float)
        a = _min_rect_angle(pts)
        c, s_ = math.cos(a), math.sin(a)
        r = pts @ np.array([[c, s_], [-s_, c]])
        mn = r.min(0)
        data.append((loops, r - mn, np.ptp(r, axis=0)))
    total = sum(float(d[2][0] * d[2][1]) for d in data)
    lo_, hi_ = 0.0, 1.5 / math.sqrt(max(total, 1e-12))
    best = None
    for _ in range(22):
        mid = (lo_ + hi_) / 2
        res = _skyline([(float(d[2][0]) * mid, float(d[2][1]) * mid) for d in data], gap)
        if res is None:
            hi_ = mid
        else:
            lo_, best = mid, (mid, res)
    sc, res = best
    for (loops, local, size), (x, y, rot) in zip(data, res):
        q = local * sc
        if rot:
            q = np.column_stack([q[:, 1], size[0] * sc - q[:, 0]])
        q += np.array([x + gap / 2, y + gap / 2])
        for lp, (u, v) in zip(loops, q):
            lp[uv].uv = (float(u), float(v))
    return sc


def unwrap(ob):
    bpy.context.view_layer.objects.active = ob
    for o in scene.objects:
        o.select_set(o == ob)
    scene.tool_settings.use_uv_select_sync = True
    bpy.ops.object.mode_set(mode="EDIT")
    me = ob.data
    bm = bmesh.from_edit_mesh(me)
    uvm = bm.faces.layers.float["uvmode"]
    for f in bm.faces:
        f.select_set(0.5 < f[uvm] < 1.5)
    bmesh.update_edit_mesh(me)
    bpy.ops.uv.unwrap(method="ANGLE_BASED", fill_holes=True, correct_aspect=True, margin=0.001)
    bm = bmesh.from_edit_mesh(me)
    uvm = bm.faces.layers.float["uvmode"]
    smart = [f for f in bm.faces if f[uvm] < 0.5]
    for f in bm.faces:
        f.select_set(f[uvm] < 0.5)
    bmesh.update_edit_mesh(me)
    if smart:
        bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.001, area_weight=0.0,
                                 correct_aspect=True, scale_to_bounds=False)
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.average_islands_scale()
    bm = bmesh.from_edit_mesh(me)
    uv = bm.loops.layers.uv.active
    tw = bm.faces.layers.float["tw"]
    islands = bmesh_linked_uv_islands(bm, uv)
    for isl in islands:
        w = sum(f[tw] for f in isl) / len(isl)
        if abs(w - 1.0) < 1e-3:
            continue
        loops = [lp for f in isl for lp in f.loops]
        c = sum((lp[uv].uv for lp in loops), Vector((0, 0))) / len(loops)
        for lp in loops:
            lp[uv].uv = c + (lp[uv].uv - c) * w
    if arg("packer", "skyline") == "blender":
        bmesh.update_edit_mesh(me)
        bpy.ops.uv.pack_islands(rotate=True, rotate_method=arg("pack_rot", "AXIS_ALIGNED"), scale=True,
                                margin_method="FRACTION", margin=float(arg("pack_margin", 0.0025)),
                                shape_method=arg("pack_shape", "CONCAVE"))
    else:
        islands = bmesh_linked_uv_islands(bm, uv)
        pack_skyline(bm, uv, islands, float(arg("pack_margin", 0.0025)))
        bmesh.update_edit_mesh(me)
    bpy.ops.object.mode_set(mode="OBJECT")
    me.uv_layers.active.name = "Atlas"
    return len(islands)


N_ISL = unwrap(OB)
UVS = np.empty(len(ME.loops) * 2, np.float32)
ME.uv_layers.active.data.foreach_get("uv", UVS)
UVS = UVS.reshape(-1, 2)
area = 0.0
for p in ME.polygons:
    idx = list(p.loop_indices)
    a = UVS[idx[0]]
    for i in range(1, len(idx) - 1):
        b, c = UVS[idx[i]], UVS[idx[i + 1]]
        area += abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2
UV_UTIL = area
log("uv islands", N_ISL, "utilisation %.1f%%" % (100 * area), "uv range", UVS.min(0), UVS.max(0))

# --------------------------------------------------------------------------------------------------
# render device helpers
# --------------------------------------------------------------------------------------------------


def use_cycles(samples, denoise=False):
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
    scene.cycles.samples = samples
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = denoise
    return scene.cycles.device


# --------------------------------------------------------------------------------------------------
# clay check mode (geometry and UV only)
# --------------------------------------------------------------------------------------------------
CLAY = "clay" in ARGS
UVTEST = "uvtest" in ARGS

# --------------------------------------------------------------------------------------------------
# bake data maps (Cycles, EMIT) -> numpy
# --------------------------------------------------------------------------------------------------
LAYERS = ["occ", "ids", "lc", "ln", "nrm", "pos", "misc", "lnrm"]


def geometry_hash():
    h = hashlib.md5()
    c = np.empty(len(ME.vertices) * 3, np.float32)
    ME.vertices.foreach_get("co", c)
    h.update(np.round(c, 5).tobytes())
    for nm in ("rid", "aux", "prand"):
        a = np.empty(len(ME.polygons), np.float32)
        ME.attributes[nm].data.foreach_get("value", a)
        h.update(a.tobytes())
    h.update(b"v4" + str(arg("pack_margin", 0.0025)).encode())
    return h.hexdigest()[:12]


def bake_maps():
    dev = use_cycles(1)
    log("bake device", dev)
    scene.render.bake.margin = 16
    scene.render.bake.margin_type = "ADJACENT_FACES"
    scene.render.bake.use_clear = True
    scene.render.bake.target = "IMAGE_TEXTURES"
    m = bpy.data.materials.new("Bake_Data")
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    N, L = nt.nodes, nt.links
    N.clear()
    out = N.new("ShaderNodeOutputMaterial")
    em = N.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 1.0
    L.new(em.outputs[0], out.inputs["Surface"])
    img_node = N.new("ShaderNodeTexImage")
    N.active = img_node
    geo = N.new("ShaderNodeNewGeometry")

    def attr(name):
        a = N.new("ShaderNodeAttribute")
        a.attribute_name = name
        return a

    def math_node(op, a, b=None, c=None, vec=False):
        n_ = N.new("ShaderNodeVectorMath" if vec else "ShaderNodeMath")
        n_.operation = op
        for i, v in enumerate((a, b, c)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                if vec:
                    n_.inputs[i].default_value = (v, v, v)
                else:
                    n_.inputs[i].default_value = v
            else:
                L.new(v, n_.inputs[i])
        return n_.outputs[1 if (vec and op == "DOT_PRODUCT") else 0]

    def comb(a, b, c):
        n_ = N.new("ShaderNodeCombineXYZ")
        for i, v in enumerate((a, b, c)):
            if isinstance(v, (int, float)):
                n_.inputs[i].default_value = v
            else:
                L.new(v, n_.inputs[i])
        return n_.outputs[0]

    def enc(v, scale=0.0625):   # [-8, 8] -> [0, 1]
        return math_node("MULTIPLY_ADD", v, scale, 0.5, vec=True)

    ao_s = N.new("ShaderNodeAmbientOcclusion")
    ao_s.samples = 16
    ao_s.inputs["Distance"].default_value = 0.035
    ao_l = N.new("ShaderNodeAmbientOcclusion")
    ao_l.samples = 16
    ao_l.inputs["Distance"].default_value = 0.30
    bev = N.new("ShaderNodeBevel")
    bev.samples = 16
    bev.inputs["Radius"].default_value = 0.010
    bev2 = N.new("ShaderNodeBevel")
    bev2.samples = 16
    bev2.inputs["Radius"].default_value = 0.03
    edge = math_node("SUBTRACT", 1.0, math_node("DOT_PRODUCT", bev.outputs["Normal"], geo.outputs["Normal"], vec=True))
    edge2 = math_node("SUBTRACT", 1.0, math_node("DOT_PRODUCT", bev2.outputs["Normal"], geo.outputs["Normal"],
                                                  vec=True))
    a_rid, a_pr, a_aux = attr("rid"), attr("prand"), attr("aux")
    a_lc, a_ln, a_ln2, a_grp = attr("lc"), attr("ln"), attr("lnrm"), attr("grp")
    sockets = {
        "occ": comb(ao_s.outputs["AO"], ao_l.outputs["AO"], edge),
        "ids": comb(math_node("DIVIDE", a_rid.outputs["Fac"], 64.0), a_pr.outputs["Fac"],
                    math_node("DIVIDE", a_aux.outputs["Fac"], 64.0)),
        "lc": enc(a_lc.outputs["Vector"]),
        "ln": a_ln.outputs["Vector"],
        "nrm": enc(geo.outputs["Normal"], 0.5),
        "pos": enc(geo.outputs["Position"]),
        "misc": comb(geo.outputs["Pointiness"], edge2, math_node("DIVIDE", a_grp.outputs["Fac"], 16.0)),
        "lnrm": enc(a_ln2.outputs["Vector"], 0.5),
    }
    ME.materials.clear()
    ME.materials.append(m)
    # temporary ground so wheels and legs get contact occlusion
    gme = bpy.data.meshes.new("BakeGround")
    gme.from_pydata([(-4, -4, 0), (4, -4, 0), (4, 4, 0), (-4, 4, 0)], [], [(0, 1, 2, 3)])
    gob = bpy.data.objects.new("BakeGround", gme)
    COL.objects.link(gob)
    gob.data.materials.append(m)
    bpy.context.view_layer.objects.active = OB
    for o in scene.objects:
        o.select_set(o == OB)
    maps = {}
    for name in LAYERS:
        img = bpy.data.images.new("bake_" + name, ATLAS, ATLAS, alpha=True, float_buffer=True)
        img.colorspace_settings.name = "Non-Color"
        img_node.image = img
        for lk in list(em.inputs["Color"].links):
            L.remove(lk)
        L.new(sockets[name], em.inputs["Color"])
        scene.cycles.samples = 64 if name in ("occ", "misc") else 2
        t0 = time.time()
        bpy.ops.object.bake(type="EMIT", margin=16, margin_type="ADJACENT_FACES", use_clear=True)
        px = np.empty(ATLAS * ATLAS * 4, np.float32)
        img.pixels.foreach_get(px)
        maps[name] = px.reshape(ATLAS, ATLAS, 4)[..., :3].copy()
        bpy.data.images.remove(img)
        log("baked", name, "%.1fs" % (time.time() - t0))
    bpy.data.objects.remove(gob)
    bpy.data.meshes.remove(gme)
    ME.materials.clear()
    bpy.data.materials.remove(m)
    return maps


# --------------------------------------------------------------------------------------------------
# numpy painting toolkit
# --------------------------------------------------------------------------------------------------
_P = np.random.RandomState(2024).permutation(256).astype(np.int32)
_P = np.concatenate([_P, _P])
_G = np.array([[1, 1, 0], [-1, 1, 0], [1, -1, 0], [-1, -1, 0], [1, 0, 1], [-1, 0, 1], [1, 0, -1], [-1, 0, -1],
               [0, 1, 1], [0, -1, 1], [0, 1, -1], [0, -1, -1], [1, 1, 0], [-1, 1, 0], [0, -1, 1], [0, -1, -1]],
              np.float32)


def perlin(p):
    p = np.asarray(p, np.float32)
    fl = np.floor(p)
    f = p - fl
    i = fl.astype(np.int64) & 255
    u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0)
    x0, y0, z0 = i[:, 0], i[:, 1], i[:, 2]
    x1, y1, z1 = (x0 + 1) & 255, (y0 + 1) & 255, (z0 + 1) & 255
    fx, fy, fz = f[:, 0], f[:, 1], f[:, 2]

    def g(xi, yi, zi, dx, dy, dz):
        h = _P[_P[_P[xi] + yi] + zi] & 15
        gr = _G[h]
        return gr[:, 0] * (fx - dx) + gr[:, 1] * (fy - dy) + gr[:, 2] * (fz - dz)

    ux, uy, uz = u[:, 0], u[:, 1], u[:, 2]
    x00 = g(x0, y0, z0, 0, 0, 0) * (1 - ux) + g(x1, y0, z0, 1, 0, 0) * ux
    x10 = g(x0, y1, z0, 0, 1, 0) * (1 - ux) + g(x1, y1, z0, 1, 1, 0) * ux
    x01 = g(x0, y0, z1, 0, 0, 1) * (1 - ux) + g(x1, y0, z1, 1, 0, 1) * ux
    x11 = g(x0, y1, z1, 0, 1, 1) * (1 - ux) + g(x1, y1, z1, 1, 1, 1) * ux
    y_0 = x00 * (1 - uy) + x10 * uy
    y_1 = x01 * (1 - uy) + x11 * uy
    return (y_0 * (1 - uz) + y_1 * uz) * 1.15


def fbm(p, octaves=3, lac=2.03, gain=0.5):
    p = np.asarray(p, np.float32)
    tot = np.zeros(len(p), np.float32)
    amp, norm = 1.0, 0.0
    for o in range(octaves):
        tot += amp * perlin(p * (lac ** o) + np.float32(17.17 * o))
        norm += amp
        amp *= gain
    return tot / norm


def sst(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def mix(a, b, t):
    t = np.asarray(t, np.float32)
    if t.ndim == 1:
        t = t[:, None]
    return a + (b - a) * t


def hx(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], np.float32)


def poster(x, k=4, amt=0.6):
    return x + (np.round(x * k) / k - x) * amt


def rgb2hsv(c):
    r, g, b = c[:, 0], c[:, 1], c[:, 2]
    mx = c.max(1)
    mn = c.min(1)
    d = mx - mn
    h = np.zeros_like(mx)
    m = d > 1e-6
    rc = m & (mx == r)
    gc = m & (mx == g) & ~rc
    bc = m & ~rc & ~gc
    h[rc] = ((g - b)[rc] / d[rc]) % 6.0
    h[gc] = (b - r)[gc] / d[gc] + 2.0
    h[bc] = (r - g)[bc] / d[bc] + 4.0
    h = h / 6.0
    s = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0.0)
    return h, s, mx


def hsv2rgb(h, s, v):
    h = h % 1.0
    i = np.floor(h * 6.0).astype(np.int32) % 6
    f = h * 6.0 - np.floor(h * 6.0)
    p = v * (1 - s)
    q = v * (1 - f * s)
    t = v * (1 - (1 - f) * s)
    out = np.empty((len(h), 3), np.float32)
    for k, (a, b, c) in enumerate(((v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q))):
        m = i == k
        out[m, 0], out[m, 1], out[m, 2] = a[m], b[m], c[m]
    return out


WARM_LIGHT = hx("#fff0cc")


def vshift(col, v, sat_gain=0.5, hue_shift=0.02):
    """Painterly value change: darker -> more saturated and slightly redder; lighter -> toward warm cream."""
    v = np.broadcast_to(np.asarray(v, np.float32), (len(col),))
    h, s, val = rgb2hsv(np.clip(col, 0, 1))
    k = np.clip(1.0 - v, 0.0, 1.0)
    out = hsv2rgb(h - hue_shift * k, np.clip(s * (1 + sat_gain * k), 0, 1), val * np.minimum(v, 1.0))
    lt = np.clip(v - 1.0, 0.0, 1.0)
    return out + (WARM_LIGHT - out) * lt[:, None]


def lighten(col, amt):
    return vshift(col, 1.0 + amt)


class Px:
    """Data maps restricted to one recipe's texels."""

    def __init__(self, M, idx):
        self.n = M["n"][idx]
        self.p = M["p"][idx]
        self.lc = M["lc"][idx]
        self.ln = M["ln"][idx]
        self.lnrm = M["lnrm"][idx]
        self.ao_s = M["ao_s"][idx]
        self.ao_l = M["ao_l"][idx]
        self.edge = M["edge"][idx]
        self.edge2 = M["edge2"][idx]
        self.pt = M["pt"][idx]
        self.prand = M["prand"][idx]
        self.aux = M["aux"][idx]
        self.N = len(idx)
        self.lcs = self.lc + self.prand[:, None] * np.array([17.3, 11.1, 7.9], np.float32)

    def sub(self, m):
        o = Px.__new__(Px)
        for k, v in self.__dict__.items():
            o.__dict__[k] = v[m] if isinstance(v, np.ndarray) else v
        o.N = int(np.count_nonzero(m))
        return o


def shade(col, D, top=0.42, low=0.64, ao=1.0, height=0.2):
    """Top-down painted light, height gradient and saturated contact occlusion."""
    nz = D.n[:, 2]
    tl = sst(-0.85, 0.95, nz)
    hg = sst(0.0, 1.85, D.p[:, 2])
    v = (low + top * tl) * (1.0 - height + height * hg)
    col = vshift(col, v)
    occ = np.clip(D.ao_s, 0, 1) ** 1.25 * (0.62 + 0.38 * np.clip(D.ao_l, 0, 1) ** 0.8)
    dark = vshift(col, np.full(D.N, 0.42, np.float32), sat_gain=0.7, hue_shift=0.03)
    return mix(dark, col, 1.0 - ao * (1.0 - occ))


def edge_mask(D, lo=0.10, hi=0.40, brk=0.6, sc=24.0, seed=0.0, wide=0.0):
    e = np.clip(D.edge / 0.27, 0, 1)
    if wide:
        e = np.maximum(e, np.clip(D.edge2 / 0.27, 0, 1) * wide)
    convex = sst(0.55, 0.85, D.ao_s)
    nz = fbm(D.lcs * sc + seed, 2)
    return sst(lo, hi, e * (1.0 + brk * nz)) * convex


def ground_dirt(col, D, h=0.32, amt=0.35):
    d = (1.0 - sst(0.0, h, D.p[:, 2])) * amt
    return mix(col, col * hx("#7a6655") * 1.05, d)


# ---------------------------------------------------------------- 2D signed distance icons
def sd_circle(x, y, cx, cy, r):
    return np.hypot(x - cx, y - cy) - r


def sd_box(x, y, cx, cy, hx_, hy, r=0.0):
    qx = np.abs(x - cx) - hx_ + r
    qy = np.abs(y - cy) - hy + r
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r


def sd_seg(x, y, ax, ay, bx, by, r):
    px, py = x - ax, y - ay
    dx, dy = bx - ax, by - ay
    h = np.clip((px * dx + py * dy) / (dx * dx + dy * dy), 0, 1)
    return np.hypot(px - dx * h, py - dy * h) - r


def sd_heart(x, y):
    # unit heart roughly in [-0.5, 0.5]^2 (after iq)
    x = np.abs(x)
    y = y + 0.42
    s1 = np.hypot(x - 0.25, y - 0.75) - np.sqrt(2.0) / 4.0
    t = np.maximum(x + y, 0.0) * 0.5
    s2 = np.sqrt(np.minimum((x - 0.0) ** 2 + (y - 1.0) ** 2, (x - t) ** 2 + (y - t) ** 2)) * np.sign(x - y)
    return np.where(y + x > 1.0, s1, s2) * 0.62


def sd_leaf(x, y, ang=0.6):
    c, s = math.cos(ang), math.sin(ang)
    u, v = c * x + s * y, -s * x + c * y
    return np.maximum(sd_circle(u, v, 0.0, -0.22, 0.34), sd_circle(u, v, 0.0, 0.22, 0.34)), u, v


def sd_drop(x, y):
    c = sd_circle(x, y, 0.0, -0.12, 0.26)
    k = np.clip((y + 0.12) / 0.5, 0, 1)
    cone = np.abs(x) - 0.26 * (1 - k) ** 1.4 - 0.004
    cone = np.maximum(cone, -(y + 0.12))
    cone = np.maximum(cone, y - 0.38)
    return np.minimum(c, cone)


def sd_flask(x, y):
    body = sd_circle(x, y, 0.0, -0.13, 0.27)
    neck = sd_box(x, y, 0.0, 0.2, 0.085, 0.16)
    lip = sd_box(x, y, 0.0, 0.37, 0.13, 0.04, 0.02)
    return np.minimum(np.minimum(body, neck), lip)


def fill(sd, aa):
    return 1.0 - sst(-aa, aa, sd)


def ring(sd, w, aa):
    return 1.0 - sst(w - aa, w + aa, np.abs(sd))


def icon_paint(col, x, y, kind, ink, aa=0.03, liquid=None):
    """Paint an icon in unit coordinates (x, y roughly in [-0.5, 0.5])."""
    if kind == 1:
        sd = sd_heart(x, y)
        col = mix(col, liquid if liquid is not None else hx("#c4323f"), fill(sd, aa))
    elif kind == 2:
        sd = sd_drop(x, y)
        col = mix(col, liquid if liquid is not None else hx("#3a9cc0"), fill(sd, aa))
    elif kind == 3:
        sd, u, v = sd_leaf(x, y)
        col = mix(col, liquid if liquid is not None else hx("#5aa04a"), fill(sd, aa))
        col = mix(col, ink, fill(np.abs(u) - 0.012, aa) * fill(sd + 0.03, aa) * 0.8)
    elif kind == 4:
        sd = sd_drop(x * 1.05, y + 0.02)
        sd = sd + 0.03 * np.sin(y * 14 + x * 4)
        col = mix(col, liquid if liquid is not None else hx("#e8902a"), fill(sd, aa))
        col = mix(col, hx("#ffd77a"), fill(sd_drop(x * 2.2, (y + 0.16) * 2.0), aa * 2))
    else:
        return col
    return mix(col, ink, ring(sd, 0.022, aa))


# --------------------------------------------------------------------------------------------------
# recipes
# --------------------------------------------------------------------------------------------------
PAL_WOOD = [hx("#9c6638"), hx("#ad7943"), hx("#8f5f37")]
PAL_WOOD_DARK = [hx("#6e4428"), hx("#7a4c2c"), hx("#664026")]
PAL_PINE = [hx("#c79c5f"), hx("#d2aa6c"), hx("#bc9157")]
PAL_SIGN = [hx("#704227"), hx("#7a4a2c"), hx("#6a3f25")]
PAL_PAINT = [hx("#3c6a62"), hx("#43726a"), hx("#386058")]
CREAM_PAINT = hx("#e7d3a2")
C_IRON = hx("#3d3f47")
C_IRON_HI = hx("#a3abb6")
RUST = hx("#7c4526")
C_BRASS = hx("#b5832e")
C_BRASS_HI = hx("#f7dc8b")
WINE = hx("#7e2531")
CREAM = hx("#e9d6ab")
PATCH = hx("#2f5f52")
INK = hx("#3a2315")
PARCH = hx("#e9d8ae")
LIQ = {0: (hx("#46ad55"), hx("#1d6337"), hx("#b9ef8e")), 1: (hx("#c42c3c"), hx("#6c0f20"), hx("#ff9a8a")),
       2: (hx("#e3922a"), hx("#8a4812"), hx("#ffd98a")), 3: (hx("#2f9cb8"), hx("#145670"), hx("#a6e9f2"))}


def mix3(pal, t):
    t = np.asarray(t, np.float32)
    a = mix(np.broadcast_to(pal[0], (len(t), 3)), pal[1], sst(0.0, 0.5, t))
    return mix(a, pal[2], sst(0.5, 1.0, t))


def wood_base(D, pal=PAL_WOOD, grain=1.0):
    base = mix3(pal, D.prand)
    g_low = fbm(D.lcs * np.array([1.0, 6.5, 6.5], np.float32), 3)
    warp = D.lcs + 0.012 * np.stack([np.zeros(D.N, np.float32), g_low, g_low], 1)
    g_fine = fbm(warp * np.array([0.6, 30.0, 30.0], np.float32) + 3.3, 2)
    lines = 1.0 - sst(0.012, 0.07, np.abs(g_fine))
    streak = sst(0.12, 0.5, g_fine)
    knot = sst(0.62, 0.72, fbm(D.lcs * np.array([2.2, 9.0, 9.0], np.float32) + 9.0, 2))
    v = 1.0 + 0.13 * poster(g_low, 4) - grain * (0.22 * lines - 0.07 * streak) - 0.18 * knot
    col = base * v[:, None]
    endm = sst(0.72, 0.9, np.abs(D.lnrm[:, 0]))
    if np.any(endm > 0):
        r = np.hypot(D.lc[:, 1], D.lc[:, 2])
        rings_ = 0.5 + 0.5 * np.sin(r * 170.0 + 3.0 * g_low)
        endc = base * (0.66 + 0.12 * rings_)[:, None]
        col = mix(col, endc, endm)
    return col, base


def r_wood(D, pal=PAL_WOOD, wear_amt=0.85):
    col, base = wood_base(D, pal)
    newer = D.aux > 0.5
    if np.any(newer):
        col[newer] = vshift(col[newer] * hx("#f2d9a8") * 1.25, np.full(int(newer.sum()), 1.0, np.float32))
    col = shade(col, D)
    col = mix(col, lighten(base, 0.5), edge_mask(D, 0.12, 0.42, wide=0.25) * wear_amt)
    return ground_dirt(col, D)


def r_paint(D):
    base = mix3(PAL_PAINT, D.prand)
    st = fbm(D.lcs * np.array([2.0, 15.0, 15.0], np.float32) + 5.0, 2)
    col = base * (1.0 + 0.08 * poster(st, 3))[:, None]
    # trim line and emblem on the outer face of the front boards
    front = (D.n[:, 1] < -0.7) & (D.aux > 0.5)
    if np.any(front):
        F = D.sub(front)
        x, z = F.p[:, 0] - PAINT_X0, F.p[:, 2]
        wob = 0.0025 * fbm(F.p * 9.0, 2)
        sd = sd_box(x, z, PAINT_XC, PAINT_ZC, PAINT_HW - 0.035, PAINT_HH - 0.028, 0.02)
        c = col[front]
        c = mix(c, CREAM_PAINT, ring(sd + wob, 0.0045, 0.0018) * 0.95)
        ex, ez = (x - EMB_X) / 0.15, (z - PAINT_ZC) / 0.15
        sdb = sd_circle(ex, ez, 0, 0, 0.42)
        c = mix(c, CREAM_PAINT, ring(sdb, 0.035, 0.012) * 0.95)
        sdf = sd_flask(ex / 0.62, ez / 0.62 + 0.04) * 0.62
        c = mix(c, CREAM_PAINT, fill(sdf, 0.012))
        c = mix(c, hx("#4f8a55"), fill(np.maximum(sdf + 0.035, ez + 0.07), 0.012))
        for sgn in (-1, 1):
            sl, u, v = sd_leaf((ex - sgn * 0.62) / 0.3, (ez + 0.02) / 0.3, ang=sgn * 0.9)
            c = mix(c, CREAM_PAINT, fill(sl * 0.3, 0.01))
        col[front] = c
    chipn = fbm(D.lcs * 16.0 + 2.0, 3)
    e = np.clip(D.edge / 0.27, 0, 1)
    field = e * 1.1 + 0.55 * chipn + 0.35 * sst(0.55, 0.75, fbm(D.lcs * 7.0 + 9.0, 3))
    chips = sst(0.62, 0.66, field) * sst(0.4, 0.75, D.ao_s)
    lip = sst(0.56, 0.62, field) - chips
    wood, _ = wood_base(D, PAL_WOOD)
    col = mix(col, vshift(col, np.full(D.N, 0.7, np.float32)), np.clip(lip, 0, 1) * 0.6)
    col = mix(col, wood * 0.92, chips)
    col = shade(col, D)
    col = mix(col, lighten(base * 1.1, 0.35), edge_mask(D, 0.16, 0.45, brk=0.3) * (1 - chips) * 0.6)
    return ground_dirt(col, D, amt=0.2)


RIVET_STEP = {1: 0.058, 2: 0.08, 3: 0.11}


def r_iron(D, tread=False):
    base = C_IRON * (0.93 + 0.12 * D.prand)[:, None]
    n1 = fbm(D.lcs * 9.0 + 1.0, 3)
    col = base * (1.0 + 0.12 * poster(n1, 3))[:, None]
    scr = 1.0 - sst(0.0, 0.025, np.abs(fbm(D.lcs * np.array([4.0, 26.0, 26.0], np.float32) + 4.0, 2)))
    col = mix(col, C_IRON_HI * 0.85, scr * 0.3)
    rust = sst(0.25, 0.6, fbm(D.lcs * 6.0 + 7.0, 3)) * (1.0 - sst(0.5, 0.92, D.ao_s)) * 0.65
    rust += sst(0.5, 0.68, fbm(D.lcs * 11.0 + 2.0, 3)) * 0.3
    col = mix(col, RUST, np.clip(rust, 0, 0.8))
    if tread:   # worn running surface + 24 nail heads around the tyre
        ax = D.lc[:, 2]
        mid = 1.0 - sst(0.012, 0.024, np.abs(ax))
        col = mix(col, C_IRON_HI * 0.9, mid * 0.45 * (0.7 + 0.3 * fbm(D.lcs * 30.0, 2)))
        phi = np.arctan2(D.lc[:, 1], D.lc[:, 0])
        t = (phi / (2 * math.pi) * 24.0 + 0.5) % 1.0 - 0.5
        arc = t * (2 * math.pi * RW / 24.0)
        col = mix(col, hx("#2a2b30"), fill(np.hypot(arc, ax) - 0.0075, 0.0018))
        col = mix(col, C_IRON_HI, fill(np.hypot(arc + 0.002, ax - 0.002) - 0.0035, 0.0015) * 0.8)
    col = shade(col, D, top=0.55, low=0.58)
    col = mix(col, C_IRON_HI, edge_mask(D, 0.08, 0.32, brk=0.5) * 0.9)
    cls = np.rint(D.aux).astype(np.int32)
    broad = np.abs(D.lnrm[:, 2]) > 0.7
    for c, step in RIVET_STEP.items():
        on = broad & (cls == c)
        if not np.any(on):
            continue
        for cx in (-step, 0.0, step):
            d = np.hypot(D.lc[:, 0] - cx, D.lc[:, 1])
            col = mix(col, hx("#24252a"), fill(d - 0.0085, 0.0018) * on)
            col = mix(col, C_IRON_HI * 1.05, fill(np.hypot(D.lc[:, 0] - cx + 0.0025, D.lc[:, 1] + 0.0025) - 0.004,
                                                0.0015) * on * 0.9)
    return col


def r_brass(D):
    h = D.ln[:, 2]
    band = 0.16 * np.sin(h * 10.0 + 1.2)
    col = C_BRASS * (1.0 + band + 0.07 * fbm(D.lcs * 22.0, 2))[:, None]
    col = shade(col, D, top=0.6, low=0.55)
    col = mix(col, C_BRASS_HI, sst(0.5, 0.95, D.n[:, 2]) * 0.35)
    col = mix(col, C_BRASS_HI, edge_mask(D, 0.06, 0.26, brk=0.4) * 0.9)
    col = mix(col, hx("#5f8f78"), (1.0 - sst(0.35, 0.8, D.ao_s)) * 0.35)
    return col


def r_cloth(D, under=False):
    u, v = D.lc[:, 0], D.lc[:, 1]
    q = np.stack([u * 2.5, v * 2.5, D.prand * 3.0], 1)
    wob = 0.006 * fbm(q + 3.0, 2)
    s = np.sin(np.pi * (u - AW_X0 + wob) / STRIPE_W)
    k = 0.0045 * np.pi / STRIPE_W
    stripe = sst(-k, k, s)
    wine = WINE * (1.0 + 0.06 * fbm(q * 3.0 + 9.0, 2))[:, None]
    col = mix(np.broadcast_to(CREAM, (D.N, 3)), wine, stripe)
    seam = 1.0 - sst(0.0, 0.0028, np.abs(s) * STRIPE_W / np.pi)   # sewn seam between stripes
    col = mix(col, col * 0.78, seam * 0.6)
    hem = (D.aux > 1.5) & ~np.zeros(D.N, bool)
    if np.any(hem):
        hh = D.lc[:, 1]
        band = 1.0 - sst(0.018, 0.022, hh)
        pip = (1.0 - sst(0.0035, 0.0055, np.abs(hh - 0.028))) * hem
        col = mix(col, hx("#5c1a24"), band * hem)
        col = mix(col, CREAM, pip * 0.95)
        stitch = (1.0 - sst(0.0012, 0.0024, np.abs(hh - 0.011))) * (np.sin(D.lc[:, 0] * 520.0) > 0.2) * hem
        col = mix(col, CREAM, stitch * 0.7)
    weave = fbm(D.lcs * np.array([3.0, 34.0, 3.0], np.float32), 2)
    col = col * (1.0 + 0.05 * poster(weave, 3))[:, None]
    if not under:
        top = (D.aux < 0.5) & (D.n[:, 2] > 0.2)
        # painted folds: soft ridges across the stripes, stronger toward the drooping front and sides
        droop = sst(-0.30, -0.62, v) + sst(0.55, 0.74, np.abs(u - (AW_X0 + AW_X1) / 2))
        fold = np.sin(2 * math.pi * (u - AW_X0) / 0.31 + 2.2 * fbm(q * 1.5 + 4.0, 2))
        col = vshift(col, 1.0 + (0.05 + 0.06 * droop) * fold * top)
        # broad painterly gradient: the raised back catches the light, the front drop falls into shade
        col = vshift(col, 0.86 + 0.2 * sst(-0.62, 0.48, v) * top + 0.14 * (1 - top))
        # mended gingham patch, slightly crooked, with a dark edge and a cream running stitch
        ca, sa = math.cos(0.14), math.sin(0.14)
        pu = (u - PATCH_C[0]) * ca + (v - PATCH_C[1]) * sa
        pv = -(u - PATCH_C[0]) * sa + (v - PATCH_C[1]) * ca
        sd = sd_box(pu, pv, 0.0, 0.0, 0.082, 0.066, 0.006) + 0.0025 * fbm(D.lcs * 20.0, 2)
        inside = fill(sd, 0.0015) * top
        chk = (0.5 + 0.5 * np.sign(np.sin(pu * 190.0))) * 0.5 + (0.5 + 0.5 * np.sign(np.sin(pv * 190.0))) * 0.5
        pc = mix(np.broadcast_to(PATCH, (D.N, 3)), hx("#d9cfae"), 0.06 + 0.34 * chk ** 1.5)
        pc = pc * (1.0 + 0.05 * fbm(D.lcs * np.array([40.0, 40.0, 4.0], np.float32), 2))[:, None]
        col = mix(col, pc, inside)
        col = mix(col, col * 0.55, ring(sd + 0.002, 0.0028, 0.0012) * top * 0.8)
        dash = np.sin((pu * 1.0 + pv * 0.0) * 600.0 + pv * 600.0) > 0.1
        col = mix(col, hx("#f4e7c6"), ring(sd + 0.0085, 0.0011, 0.0007) * dash * top * 0.9)
        # a mended tear: zig-zag dark thread across a cream stripe
        tx, ty = u - 0.27, v - 0.12
        along = tx * 0.8 + ty * 0.6
        across = -tx * 0.6 + ty * 0.8
        zz = np.abs(across - 0.006 * np.sign(np.sin(along * 420.0)) * (np.abs(np.sin(along * 420.0)) ** 0.3))
        tear = (1.0 - sst(0.0009, 0.0018, zz)) * (1.0 - sst(0.045, 0.05, np.abs(along))) * top
        col = mix(col, hx("#3b1c18"), tear * 0.85)
        col = mix(col, col * 0.8, (1.0 - sst(0.0, 0.0012, np.abs(across))) * (1.0 - sst(0.045, 0.05, np.abs(along))) * top)
        # weathering: sun-faded top, faint water stains near the edges
        fade = sst(0.3, 0.95, D.n[:, 2]) * 0.16
        col = mix(col, lighten(col, 0.22), fade)
        stain = sst(0.35, 0.6, fbm(q * 2.2 + 21.0, 3)) * (sst(0.3, 0.62, np.abs(v + 0.05)) + 0.3) * 0.22
        col = mix(col, col * hx("#9c8a70") * 1.05, np.clip(stain, 0, 0.4))
        col = shade(col, D, top=0.36, low=0.70, ao=0.9)
        col = mix(col, lighten(col, 0.4), sst(0.62, 0.9, D.pt) * 0.25)
    else:
        col = shade(col * 0.82, D, top=0.25, low=0.62, ao=1.0)
    col = mix(col, lighten(col, 0.3), edge_mask(D, 0.15, 0.45, brk=0.4) * 0.4)
    return col


def r_glass(D):
    cidx = np.clip(np.rint(D.aux % 10).astype(np.int32), 0, 3)
    icon = np.rint(D.aux // 10).astype(np.int32)
    base = np.stack([LIQ[int(c)][0] for c in range(4)])[cidx]
    deep = np.stack([LIQ[int(c)][1] for c in range(4)])[cidx]
    light = np.stack([LIQ[int(c)][2] for c in range(4)])[cidx]
    h = D.ln[:, 2]
    level = 0.48 + 0.3 * D.prand
    inl = sst(level + 0.008, level - 0.008, h)
    core = np.clip((level - h) / np.maximum(level, 1e-3), 0, 1)
    nxy = D.n[:, :2] / np.maximum(np.linalg.norm(D.n[:, :2], axis=1, keepdims=True), 1e-4)
    fl = np.clip(-(nxy[:, 0] * 0.6 + nxy[:, 1] * 0.8), 0, 1)
    back = np.clip(nxy[:, 0] * 0.6 + nxy[:, 1] * 0.8, 0, 1)
    liq = mix(deep, base, 0.35 + 0.65 * sst(0.0, 0.7, core))
    liq = mix(liq, light, sst(0.55, 1.0, core) * 0.5 * (0.6 + 0.4 * fl))
    liq = mix(liq, deep * 0.8, back * 0.45)
    swirl = fbm(D.lcs * 18.0 + 4.0, 2)
    liq = liq * (1.0 + 0.08 * poster(swirl, 3))[:, None]
    glass = mix(np.broadcast_to(hx("#d6e7df"), (D.N, 3)), light, 0.3) * (0.78 + 0.22 * fl)[:, None]
    col = mix(glass, liq, inl)
    men = 1.0 - sst(0.0, 0.014, np.abs(h - level))
    col = mix(col, light, men * 0.75)
    col = shade(col, D, top=0.3, low=0.82, ao=0.75, height=0.06)
    side = 1.0 - sst(0.75, 0.97, np.abs(D.n[:, 2]))
    hl = -(nxy[:, 0] * 0.93 + nxy[:, 1] * 0.37)        # painted key light: upper left of the hero view
    taper = sst(0.12, 0.3, h) * (1.0 - sst(0.62, 0.8, h))
    streak = sst(0.968 + 0.02 * (1 - taper), 0.992, hl) * taper * side
    col = mix(col, hx("#fffbea"), streak * 0.9)
    soft = sst(0.85, 0.97, hl) * taper * side * 0.25
    col = mix(col, light, soft)
    dot = sst(0.955, 0.99, -(nxy[:, 0] * 0.55 + nxy[:, 1] * 0.83)) * sst(0.66, 0.72, h) * (1.0 - sst(0.76, 0.8, h))
    col = mix(col, hx("#ffffff"), dot * side * 0.8)
    rim = sst(0.965, 0.995, nxy[:, 0] * 0.85 - nxy[:, 1] * 0.52) * side * sst(0.1, 0.3, h)
    col = mix(col, light, rim * 0.55)
    bub = np.zeros(D.N, np.float32)
    for k_, (bx, bz, br) in enumerate(((0.012, 0.12, 0.0045), (-0.01, 0.2, 0.0035), (0.004, 0.28, 0.003),
                                       (-0.016, 0.33, 0.0025))):
        th_b = np.arctan2(D.lc[:, 1], D.lc[:, 0])
        rb = np.hypot(D.lc[:, 0], D.lc[:, 1])
        bxm = ((th_b + math.pi / 2 + math.pi) % (2 * math.pi) - math.pi) * rb - bx
        bzm = h - (level * (0.3 + 0.22 * k_))
        bub = np.maximum(bub, ring(np.hypot(bxm, bzm * 0.18) - br, 0.0009, 0.0007))
    col = mix(col, light, bub * inl * 0.5)
    lab = icon > 0
    if np.any(lab):
        L = D.sub(lab)
        th = np.arctan2(L.lc[:, 1], L.lc[:, 0])
        dth = (th + math.pi / 2 + math.pi) % (2 * math.pi) - math.pi
        r = np.hypot(L.lc[:, 0], L.lc[:, 1])
        hb = L.lc[:, 2] / np.maximum(L.ln[:, 2], 0.05)
        x = dth * r
        y = L.lc[:, 2] - hb * 0.40
        wl, hl = 0.032, 0.026
        sd = sd_box(x, y, 0.0, 0.0, wl, hl, 0.004)
        c = col[lab]
        lab_on = fill(sd, 0.0012) * sst(0.0, 0.3, 1.0 - np.abs(L.n[:, 2]))
        pc = PARCH * (0.95 + 0.08 * fbm(L.lcs * 60.0, 2))[:, None]
        pc = shade(pc, L, top=0.3, low=0.8, ao=0.6, height=0.0)
        c = mix(c, pc, lab_on)
        c = mix(c, INK, ring(sd + 0.003, 0.0008, 0.0006) * lab_on * 0.8)
        kinds = icon[lab]
        for kd in np.unique(kinds):
            mk = kinds == kd
            ic = icon_paint(c[mk], x[mk] / 0.042, y[mk] / 0.042, int(kd), INK, aa=0.05, liquid=base[lab][mk] * 0.95)
            c[mk] = mix(c[mk], ic, lab_on[mk])
        col[lab] = c
    return col


def r_cork(D):
    h = D.ln[:, 2]
    col = hx("#b8874f") * (0.92 + 0.12 * D.prand)[:, None]
    pores = sst(0.45, 0.6, fbm(D.lcs * 140.0, 2))
    col = col * (1.0 - 0.25 * pores)[:, None]
    col = shade(col, D, top=0.45, low=0.62)
    wax = D.aux > 0.5
    if np.any(wax):
        th = np.arctan2(D.lc[:, 1], D.lc[:, 0])
        drip = 0.55 - 0.32 * np.maximum(0, np.sin(th * 5.0 + D.prand * 6)) ** 3
        w = sst(drip - 0.02, drip + 0.02, h) * wax
        wc = shade(np.broadcast_to(hx("#8e1f2a"), (D.N, 3)).copy(), D, top=0.5, low=0.6)
        wc = mix(wc, hx("#e8857a"), sst(0.6, 0.95, D.n[:, 2]) * 0.35)
        col = mix(col, wc, w)
    return col


def r_rope(D, base_hex="#c6a465"):
    along = D.lc[:, 0]
    ang = np.arctan2(D.lc[:, 2], D.lc[:, 1])
    t = (along / 0.016 + ang / (2 * math.pi) * 3.0) % 1.0
    ringm = D.aux > 4.5   # rings: wrap-free coords, integer number of twists around
    if np.any(ringm):
        R = np.maximum(np.hypot(D.lc[:, 0], D.lc[:, 1]), 1e-3)
        phi = np.arctan2(D.lc[:, 1], D.lc[:, 0])
        th = np.arctan2(D.ln[:, 1] - 0.5, D.ln[:, 0] - 0.5)
        n_tw = np.maximum(np.rint(2 * math.pi * R / 0.016), 3.0)
        tr = (phi / (2 * math.pi) * n_tw + th / (2 * math.pi) * 3.0) % 1.0
        t = np.where(ringm, tr, t)
    s = 0.5 + 0.5 * np.sin(2 * math.pi * t)
    col = hx(base_hex) * (0.74 + 0.36 * s)[:, None]
    col = col * (1.0 + 0.08 * fbm(D.lcs * 50.0, 2))[:, None]
    col = shade(col, D, top=0.42, low=0.66)
    return col


def r_straw(D):
    a = fbm(D.lcs * np.array([60.0, 6.0, 30.0], np.float32), 2)
    b = fbm(D.lcs * np.array([6.0, 60.0, 30.0], np.float32) + 5.0, 2)
    st = np.maximum(sst(0.1, 0.4, a), sst(0.15, 0.45, b))
    col = mix(np.broadcast_to(hx("#c8a04a"), (D.N, 3)), hx("#f0d27a"), st)
    col = shade(col, D, top=0.5, low=0.55)
    return col


def r_burlap(D):
    col = hx("#b39265") * (0.95 + 0.1 * D.prand)[:, None]
    weave = np.sin(D.lc[:, 0] * 380.0) * np.sin(D.lc[:, 2] * 380.0)
    fib = fbm(D.lcs * np.array([50.0, 50.0, 8.0], np.float32), 2)
    col = col * (1.0 + 0.045 * weave + 0.07 * fib)[:, None]
    th = np.arctan2(D.lc[:, 1], D.lc[:, 0])
    dth = (th + math.pi / 2 + math.pi) % (2 * math.pi) - math.pi
    x = dth * 0.15
    y = D.lc[:, 2] - 0.14
    sl, u, v = sd_leaf(x / 0.07, y / 0.07, ang=0.5)
    stamp = fill(sl * 0.07, 0.003) * (D.aux > 0.5) * (0.55 + 0.35 * sst(-0.2, 0.3, fbm(D.lcs * 25.0, 2)))
    col = mix(col, hx("#4a3424"), stamp)
    col = shade(col, D, top=0.45, low=0.6)
    col = mix(col, lighten(col, 0.3), sst(0.6, 0.85, D.pt) * 0.3)
    return col


def r_slate(D):
    x, z = D.ln[:, 0], D.ln[:, 2]
    frame = (x < 0.085) | (x > 0.915) | (z < 0.11) | (z > 0.89) | (np.abs(D.lnrm[:, 1]) < 0.7)
    wood, base = wood_base(D, PAL_WOOD_DARK)
    sl = hx("#38423f") * (1.0 + 0.1 * fbm(D.lcs * np.array([12.0, 12.0, 12.0], np.float32), 3))[:, None]
    smudge = sst(0.2, 0.7, fbm(D.lcs * 8.0 + 3.0, 3)) * 0.25
    sl = mix(sl, hx("#8d958f"), smudge)
    # chalk doodles: a flask, "x3" coins and a tally (no words)
    u = (x - 0.5) * 0.20
    v = (z - 0.5) * 0.15
    chalk = np.zeros(D.N, np.float32)
    f = sd_flask((u + 0.045) / 0.075, (v - 0.002) / 0.075) * 0.075
    chalk = np.maximum(chalk, ring(f, 0.0016, 0.0009))
    for cx in (0.012, 0.03, 0.048):
        chalk = np.maximum(chalk, ring(sd_circle(u, v, cx, 0.022, 0.0065), 0.0013, 0.0008))
    for i in range(4):
        xx = 0.012 + i * 0.011
        chalk = np.maximum(chalk, fill(sd_seg(u, v, xx, -0.035, xx + 0.002, -0.012, 0.0013), 0.0008))
    chalk = np.maximum(chalk, fill(sd_seg(u, v, 0.008, -0.03, 0.056, -0.018, 0.0012), 0.0008))
    chalk *= 0.6 + 0.4 * sst(-0.3, 0.3, fbm(D.lcs * 90.0, 2))
    front = D.lnrm[:, 1] < -0.7
    sl = mix(sl, hx("#ece8d8"), chalk * front)
    col = np.where(frame[:, None], wood, sl)
    col = shade(col, D, top=0.4, low=0.66)
    col = mix(col, lighten(base, 0.4), edge_mask(D, 0.12, 0.4) * 0.7)
    return col


def r_leather(D):
    along = D.lc[:, 0]
    ang = np.arctan2(D.lc[:, 2], D.lc[:, 1])
    t = (along / 0.03 + ang / (2 * math.pi)) % 1.0
    seam = 1.0 - sst(0.0, 0.1, np.minimum(t, 1 - t))
    col = hx("#6c3a27") * (1.0 + 0.1 * fbm(D.lcs * 30.0, 2) - 0.35 * seam)[:, None]
    col = shade(col, D, top=0.5, low=0.6)
    worn = sst(0.4, 0.9, D.n[:, 2]) * sst(-0.1, 0.4, fbm(D.lcs * 14.0, 2))
    col = mix(col, hx("#a5674a"), worn * 0.6)
    return col


def r_herbs(D):
    h = D.ln[:, 2]
    th = np.arctan2(D.lc[:, 1], D.lc[:, 0])
    # leaf strokes hang downward: long along the bundle, narrow across it
    st = fbm(np.stack([np.cos(th) * 7.0, np.sin(th) * 7.0, h * 3.5], 1) + D.prand[:, None] * 5.0, 3)
    st2 = fbm(np.stack([np.cos(th) * 16.0, np.sin(th) * 16.0, h * 6.0], 1) + 3.0, 2)
    col = mix(np.broadcast_to(hx("#82935c"), (D.N, 3)), hx("#55643a"), sst(-0.25, 0.35, st))
    col = mix(col, hx("#a9b77a"), sst(0.25, 0.6, st2) * 0.5)
    col = mix(col, hx("#c2ad6a"), (1.0 - sst(0.06, 0.22, h)) * (0.55 + 0.35 * sst(-0.2, 0.3, st2)))
    stems = sst(0.83, 0.87, h)
    col = mix(col, hx("#7a6238") * (1.0 + 0.25 * st2)[:, None], stems)
    col = shade(col, D, top=0.45, low=0.6)
    return col


def r_flame(D):
    th = np.arctan2(D.lc[:, 1], D.lc[:, 0])
    sec = np.round(th / (math.pi / 3)) * (math.pi / 3)
    u = (th - sec) / (math.pi / 3)
    v = D.ln[:, 2]
    col = mix(np.broadcast_to(hx("#d9892c"), (D.N, 3)), hx("#ffd36e"), sst(0.55, 0.1, np.abs(u)))
    sd = sd_drop(u * 1.9, (v - 0.36) * 1.5 - 0.05)
    col = mix(col, hx("#ffb13b"), fill(sd, 0.08))
    col = mix(col, hx("#fff3c8"), fill(sd + 0.13, 0.06))
    col = mix(col, hx("#7a3d16"), sst(0.75, 1.0, v) * 0.55)
    col = mix(col, hx("#8a4a1c"), sst(0.38, 0.5, np.abs(u)) * 0.5)
    return col


def r_hub(D):
    col, base = wood_base(D, PAL_WOOD_DARK)
    ax = D.ln[:, 0]
    band = np.maximum(1.0 - sst(0.1, 0.13, ax), sst(0.80, 0.83, ax))
    if np.any(band > 0):
        ir = r_iron_plain(D)
        rr = np.hypot(D.lc[:, 1], D.lc[:, 2])
        cap = sst(0.9, 0.95, ax)
        nut = 1.0 - sst(0.014, 0.017, rr)
        ir = mix(ir, ir * 0.55, (1.0 - sst(0.0, 0.004, np.abs(rr - 0.0175))) * cap)
        ir = mix(ir, hx("#5b5d66"), nut * cap)
        ir = mix(ir, C_IRON_HI, (1.0 - sst(0.0, 0.003, np.abs(rr - 0.0115))) * cap * 0.7)
        ir = mix(ir, C_IRON_HI * 0.85, (1.0 - sst(0.0, 0.004, np.abs(rr - 0.032))) * cap * 0.45)
        col = mix(col, ir, band)
    col = shade(col, D, top=0.45, low=0.62)
    col = mix(col, lighten(base, 0.45), edge_mask(D, 0.12, 0.4) * 0.7 * (1 - band))
    col = mix(col, C_IRON_HI, edge_mask(D, 0.08, 0.3) * band * 0.8)
    return col


def r_iron_plain(D):
    base = C_IRON * (1.0 + 0.1 * fbm(D.lcs * 12.0, 2))[:, None]
    return mix(base, RUST, sst(0.35, 0.7, fbm(D.lcs * 9.0 + 3.0, 3)) * 0.4)


def r_sign(D):
    col, base = wood_base(D, PAL_SIGN)
    face = np.abs(D.lnrm[:, 1]) > 0.7
    if np.any(face):
        F = D.sub(face)
        x = F.lc[:, 0] * np.where(F.lnrm[:, 1] < 0, 1.0, -1.0)
        z = F.lc[:, 2]
        shape = np.maximum(sd_box(x, z, 0.0, -0.1675, 0.14, 0.1025), sd_circle(x, z, 0.0, -0.1075, 0.1625))
        wob = 0.0015 * fbm(F.lcs * 12.0, 2)
        c = col[face]
        c = mix(c, CREAM_PAINT, ring(shape + 0.022 + wob, 0.0042, 0.0016) * 0.95)
        ix, iz = x / 0.15, (z + 0.165) / 0.15
        sdf = sd_flask(ix, iz + 0.02)
        c = mix(c, CREAM_PAINT, fill(sdf, 0.02))
        liq = np.maximum(sdf + 0.06, iz + 0.12 + 0.03 * np.sin(ix * 18.0))
        c = mix(c, hx("#4fae5c"), fill(liq, 0.02))
        for bx, by, br in ((-0.06, 0.02, 0.035), (0.05, 0.1, 0.025), (0.0, 0.2, 0.02)):
            c = mix(c, CREAM_PAINT, ring(sd_circle(ix, iz, bx, by, br), 0.008, 0.008) * 0.9)
        c = mix(c, hx("#2a190f"), ring(sdf, 0.022, 0.016))
        c = mix(c, hx("#fff6dc"), fill(sd_seg(ix, iz, -0.17, -0.05, -0.1, 0.06, 0.022), 0.02) * 0.8)
        chips = sst(0.6, 0.66, fbm(F.lcs * 22.0, 3) + np.clip(F.edge / 0.27, 0, 1) * 0.5)
        c = mix(c, col[face], chips * 0.8)
        col[face] = c
    col = shade(col, D)
    col = mix(col, lighten(base, 0.5), edge_mask(D, 0.12, 0.42) * 0.8)
    return col


RECIPES = {
    WOOD: lambda D: r_wood(D), PINE: lambda D: r_pine(D), PAINT: r_paint,
    IRON: lambda D: r_iron(D), BRASS: r_brass, CLOTH: lambda D: r_cloth(D),
    CLOTH_UNDER: lambda D: r_cloth(D, under=True), GLASS: r_glass, CORK: r_cork, ROPE: lambda D: r_rope(D),
    STRAW: r_straw, BURLAP: r_burlap, SLATE: r_slate, LEATHER: r_leather, HERBS: r_herbs, FLAME: r_flame,
    HUB: r_hub, TREAD: lambda D: r_iron(D, tread=True), SIGN: r_sign,
    WOOD_DARK: lambda D: r_wood(D, PAL_WOOD_DARK, 0.7),
}


def r_pine(D):
    col, base = wood_base(D, PAL_PINE)
    z = D.ln[:, 2]
    groove = (1.0 - sst(0.006, 0.016, np.abs(z - 1 / 3))) + (1.0 - sst(0.006, 0.016, np.abs(z - 2 / 3)))
    broad = np.abs(D.lnrm[:, 1]) > 0.7
    col = mix(col, vshift(col, np.full(D.N, 0.5, np.float32)), np.clip(groove, 0, 1) * broad)
    for cz in (1 / 6, 0.5, 5 / 6):
        for cx in (0.06, 0.94):
            d = np.hypot((D.ln[:, 0] - cx) * 0.4, (z - cz) * 0.26)
            col = mix(col, hx("#3a3836"), fill(d - 0.005, 0.0015) * broad)
    stencil = (D.aux > 0.5) & (D.lnrm[:, 1] < -0.7)
    if np.any(stencil):
        x = (D.ln[:, 0] - 0.5) * 0.40 / 0.11
        y = (z - 0.5) * 0.26 / 0.11
        sdf = sd_flask(x, y)
        st = ring(sdf, 0.05, 0.03) * stencil * (0.5 + 0.4 * sst(-0.2, 0.4, fbm(D.lcs * 30.0, 2)))
        col = mix(col, hx("#5a2a1e"), st * 0.8)
    col = shade(col, D)
    col = mix(col, lighten(base, 0.45), edge_mask(D, 0.12, 0.42) * 0.85)
    return col


RECIPES[PINE] = r_pine
RECIPES[IRON] = r_iron


def paint_atlas(maps):
    occ, ids, misc = maps["occ"], maps["ids"], maps["misc"]
    H = W = ATLAS
    M = {
        "ao_s": occ[..., 0].reshape(-1), "ao_l": occ[..., 1].reshape(-1), "edge": occ[..., 2].reshape(-1),
        "rid": np.rint(ids[..., 0].reshape(-1) * 64.0).astype(np.int32), "prand": ids[..., 1].reshape(-1),
        "aux": np.rint(ids[..., 2].reshape(-1) * 64.0).astype(np.float32),
        "pt": misc[..., 0].reshape(-1), "edge2": misc[..., 1].reshape(-1),
        "lc": ((maps["lc"] - 0.5) / 0.0625).reshape(-1, 3), "ln": maps["ln"].reshape(-1, 3),
        "n": ((maps["nrm"] - 0.5) / 0.5).reshape(-1, 3), "p": ((maps["pos"] - 0.5) / 0.0625).reshape(-1, 3),
        "lnrm": ((maps["lnrm"] - 0.5) / 0.5).reshape(-1, 3),
    }
    nl = np.linalg.norm(M["n"], axis=1, keepdims=True)
    M["n"] = M["n"] / np.maximum(nl, 1e-4)
    out = np.zeros((H * W, 3), np.float32)
    filled = np.zeros(H * W, bool)
    for rid, fn in RECIPES.items():
        idx = np.nonzero(M["rid"] == rid)[0]
        if len(idx) == 0:
            continue
        t0 = time.time()
        D = Px(M, idx)
        out[idx] = np.clip(fn(D), 0.0, 1.0)
        filled[idx] = True
        log("painted recipe", rid, len(idx), "texels %.1fs" % (time.time() - t0))
    if np.any(~filled):
        out[~filled] = out[filled].mean(0)
    stats = {"edge_p99": float(np.percentile(M["edge"][filled], 99)), "ao_s_p5": float(np.percentile(M["ao_s"][filled], 5)),
             "pt_p5_p95": (float(np.percentile(M["pt"][filled], 5)), float(np.percentile(M["pt"][filled], 95)))}
    log("map stats", stats)
    return out.reshape(H, W, 3)


# paint layout constants (world space, after recentring) for the front board decoration
PAINT_X0 = 0.0
PAINT_XC = (BX0 + BX1) / 2 - OFF.x
PAINT_ZC = (BOARD_ROWS["front"][0][0] + BOARD_ROWS["front"][-1][1]) / 2 - OFF.z
PAINT_HW = (BX1 - BX0) / 2
PAINT_HH = (BOARD_ROWS["front"][-1][1] - BOARD_ROWS["front"][0][0]) / 2
EMB_X = 0.215 - OFF.x
PATCH_C = (-0.30, -0.19)


def save_atlas(rgb, path):
    img = bpy.data.images.new("PotionCart_Atlas", ATLAS, ATLAS, alpha=False)
    img.colorspace_settings.name = "sRGB"
    px = np.ones((ATLAS, ATLAS, 4), np.float32)
    px[..., :3] = rgb
    img.pixels.foreach_set(px.ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    img.pack()
    return img


def make_materials(atlas_img):
    mats = []
    for name, emit in (("Prop_Painted", 0.0), ("Prop_Glow", 1.0)):
        m = bpy.data.materials.new(name)
        try:
            m.use_nodes = True
        except Exception:
            pass
        nt = m.node_tree
        b = nt.nodes.get("Principled BSDF")
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = atlas_img
        tex.interpolation = "Linear"
        nt.links.new(tex.outputs["Color"], b.inputs["Base Color"])
        b.inputs["Roughness"].default_value = 0.86
        b.inputs["Metallic"].default_value = 0.0
        if emit:
            nt.links.new(tex.outputs["Color"], b.inputs["Emission Color"])
            b.inputs["Emission Strength"].default_value = emit
        m.use_backface_culling = True
        mats.append(m)
    return mats


def make_clay():
    m = bpy.data.materials.new("Clay")
    try:
        m.use_nodes = True
    except Exception:
        pass
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (0.62, 0.56, 0.5, 1)
    b.inputs["Roughness"].default_value = 0.8
    return m


# --------------------------------------------------------------------------------------------------
# split animated groups into their own objects (pivot = hook point), clean attributes
# --------------------------------------------------------------------------------------------------


def split_groups(src):
    grp = np.empty(len(src.data.polygons), np.float32)
    src.data.attributes["grp"].data.foreach_get("value", grp)
    root = bpy.data.objects.new("PotionCart", None)
    root.empty_display_size = 0.3
    COL.objects.link(root)
    objs = {}
    for g, nm in GROUP_NAMES.items():
        if not np.any(np.rint(grp) == g):
            continue
        bm = bmesh.new()
        bm.from_mesh(src.data)
        gl = bm.faces.layers.float["grp"]
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if int(round(f[gl])) != g], context="FACES")
        me = bpy.data.meshes.new(nm)
        bm.to_mesh(me)
        bm.free()
        for m in src.data.materials:
            me.materials.append(m)
        for a in [a.name for a in me.attributes]:
            if a in ("rid", "prand", "aux", "grp", "uvmode", "tw", "lc", "ln", "lnrm"):
                me.attributes.remove(me.attributes[a])
        ob = bpy.data.objects.new(nm, me)
        COL.objects.link(ob)
        if g in PIVOTS:
            me.transform(Matrix.Translation(-PIVOTS[g]))
            ob.location = PIVOTS[g]
        ob.parent = root
        objs[g] = ob
    bpy.data.objects.remove(src)
    return root, objs


def add_idle(objs):
    """Seamless 6 s sway: integer cycles per object, two harmonics for a natural pendulum."""
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    act = bpy.data.actions.new("Idle")
    act.use_fake_user = True
    n = int(round(LOOP_S * FPS))
    spec = {
        G_SIGN: dict(ax=(4.2, 0.9), ay=(0.0, 0.0), cyc=2, ph=0.0, cyc2=3, ph2=1.1),
        G_LANTERN: dict(ax=(5.0, 1.1), ay=(2.2, 0.0), cyc=3, ph=0.7, cyc2=2, ph2=2.0),
        G_HERB_A: dict(ax=(3.0, 0.8), ay=(2.0, 0.0), cyc=4, ph=1.9, cyc2=3, ph2=0.4),
        G_HERB_B: dict(ax=(3.4, 0.7), ay=(1.6, 0.0), cyc=4, ph=3.1, cyc2=2, ph2=2.6),
    }
    for g, s in spec.items():
        ob = objs.get(g)
        if ob is None:
            continue
        ob.rotation_mode = "XYZ"
        ad = ob.animation_data_create()
        ad.action = act
        for f in range(n + 1):
            t = f / n
            w1 = 2 * math.pi * s["cyc"] * t + s["ph"]
            w2 = 2 * math.pi * s["cyc2"] * t + s["ph2"]
            rx = s["ax"][0] * math.sin(w1) + s["ax"][1] * math.sin(2 * w1 + 0.6)
            ry = s["ay"][0] * math.sin(w2)
            ob.rotation_euler = (math.radians(rx), math.radians(ry), 0.0)
            ob.keyframe_insert("rotation_euler", frame=f)
    act.use_frame_range = True
    act.frame_start, act.frame_end = 0, n
    scene.frame_start, scene.frame_end = 0, n
    scene.frame_set(0)
    return act


# --------------------------------------------------------------------------------------------------
# presentation: world, lights, camera, shadow catcher
# --------------------------------------------------------------------------------------------------
LIGHTS = []


def setup_stage():
    world = bpy.data.worlds.new("Studio")
    scene.world = world
    try:
        world.use_nodes = True
    except Exception:
        pass
    bg = world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (0.78, 0.78, 0.8, 1)
    bg.inputs["Strength"].default_value = 0.65
    c = Vector((0, 0, DIMS.z * 0.45))

    def area(name, loc, power, size, color=(1, 1, 1)):
        ld = bpy.data.lights.new(name, "AREA")
        ld.energy = power
        ld.size = size
        ld.color = color
        ob = bpy.data.objects.new(name, ld)
        ob.location = Vector(loc)
        ob.rotation_euler = (c - ob.location).to_track_quat("-Z", "Y").to_euler()
        COL.objects.link(ob)
        LIGHTS.append(ob)

    area("Key", (-2.6, -3.0, 4.2), 520, 2.6, (1.0, 0.95, 0.88))
    area("Fill", (3.4, -2.2, 1.6), 150, 3.0, (0.9, 0.94, 1.0))
    area("Rim", (1.0, 3.6, 3.2), 260, 2.0, (1.0, 0.93, 0.85))
    gme = bpy.data.meshes.new("ShadowCatcher")
    gme.from_pydata([(-6, -6, 0), (6, -6, 0), (6, 6, 0), (-6, 6, 0)], [], [(0, 1, 2, 3)])
    gob = bpy.data.objects.new("ShadowCatcher", gme)
    COL.objects.link(gob)
    gob.is_shadow_catcher = True
    scene.render.film_transparent = True
    for vt in ("Khronos PBR Neutral", "Standard"):
        try:
            scene.view_settings.view_transform = vt
            break
        except Exception:
            continue
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    return gob


CAM = None


def camera_fit(az, el, lens=55.0, fill_frac=0.86, aim_z=None, objs=None):
    global CAM
    if CAM is None:
        cd = bpy.data.cameras.new("Camera")
        CAM = bpy.data.objects.new("Camera", cd)
        COL.objects.link(CAM)
        scene.camera = CAM
        cd.clip_start = 0.05
        cd.clip_end = 100
    CAM.data.lens = lens
    pts = []
    for o in objs or [o for o in scene.objects if o.type == "MESH" and o.name != "ShadowCatcher"]:
        mw = o.matrix_world
        vs = o.data.vertices
        step = max(1, len(vs) // 3000)
        pts += [mw @ vs[i].co for i in range(0, len(vs), step)]
    target = Vector((0, 0, DIMS.z * 0.47 if aim_z is None else aim_z))
    d = Vector((-math.sin(math.radians(az)) * math.cos(math.radians(el)),
                -math.cos(math.radians(az)) * math.cos(math.radians(el)), math.sin(math.radians(el))))
    dist = 6.0
    for _ in range(6):
        CAM.location = target + d * dist
        CAM.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        bpy.context.view_layer.update()
        ndc = np.array([tuple(world_to_camera_view(scene, CAM, p))[:2] for p in pts])
        lo_, hi_ = ndc.min(0), ndc.max(0)
        ext = max(hi_[0] - lo_[0], (hi_[1] - lo_[1]) * scene.render.resolution_y / scene.render.resolution_x)
        cx, cy = (lo_ + hi_) / 2
        right = CAM.matrix_world.to_3x3() @ Vector((1, 0, 0))
        up = CAM.matrix_world.to_3x3() @ Vector((0, 1, 0))
        half_w = dist * 18.0 / lens
        target = target + right * (cx - 0.5) * 2 * half_w + up * (cy - 0.5) * 2 * half_w
        dist *= ext / fill_frac
    CAM.location = target + d * dist
    CAM.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()


def render(path, res, samples, fmt="PNG"):
    use_cycles(samples, denoise=True)
    scene.render.resolution_x = res
    scene.render.resolution_y = res
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = fmt
    scene.render.image_settings.color_mode = "RGBA"
    if fmt == "WEBP":
        scene.render.image_settings.quality = 90
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)


def composite_dark(path, bg=10 / 255):
    img = bpy.data.images.load(path)
    px = np.empty(img.size[0] * img.size[1] * 4, np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(-1, 4)
    a = px[:, 3:4]
    px[:, :3] = px[:, :3] * a + bg * (1 - a)
    px[:, 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    img.filepath_raw = path.replace(".png", "_dark.png")
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


HERO = dict(az=36.0, el=17.0, lens=60.0, fill_frac=0.84)


def render_wire(objs, path, res, clay=None, wire_rgb=(0.035, 0.02, 0.012)):
    """Overlay the modelled polygon edges (Wireframe modifier on linked copies) on the textured or clay model."""
    wm = bpy.data.materials.new("Wire")
    try:
        wm.use_nodes = True
    except Exception:
        pass
    nt = wm.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (*wire_rgb, 1.0)
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    temp = []
    saved = {}
    for ob in objs.values():
        w = ob.copy()
        COL.objects.link(w)
        for slot in w.material_slots:
            slot.link = "OBJECT"
            slot.material = wm
        mod = w.modifiers.new("Wire", "WIREFRAME")
        mod.thickness = 0.0026
        mod.use_even_offset = True
        mod.use_relative_offset = False
        mod.use_replace = True
        mod.use_boundary = True
        mod.offset = 0.0
        temp.append(w)
        if clay is not None:
            saved[ob.name] = [s_.material for s_ in ob.material_slots]
            for slot in ob.material_slots:
                slot.link = "OBJECT"
                slot.material = clay
    scene.frame_set(0)
    render(path, res, 64)
    composite_dark(path)
    for w in temp:
        bpy.data.objects.remove(w)
    for ob in objs.values():
        if ob.name in saved:
            for slot in ob.material_slots:
                slot.link = "DATA"
    bpy.data.materials.remove(wm)

# ==================================================================================================
# run
# ==================================================================================================


def run_clay():
    clay = make_clay()
    ME.materials.clear()
    ME.materials.append(clay)
    split_groups(OB)
    setup_stage()
    views = {"clay_hero": HERO, "clay_front": dict(az=0.0, el=6.0, lens=60.0),
             "clay_side": dict(az=90.0, el=6.0, lens=60.0), "clay_back": dict(az=200.0, el=20.0, lens=60.0),
             "clay_top": dict(az=20.0, el=62.0, lens=60.0)}
    only = arg("views")
    for nm in (only.split(",") if only else views):
        camera_fit(**views[nm])
        render(os.path.join(RENDERS, nm + ".png"), int(arg("res", 800)), 24)
    log("CLAY DONE tris", TRIS)


def load_or_bake():
    """The ABF unwrap is not bit-exact between runs, so the cache is keyed on geometry only and stores the
    UVs it was baked with; a cache hit restores those UVs so maps and mesh always match."""
    global UVS
    cache_dir = arg("cache")
    gh = geometry_hash()
    log("geometry hash", gh)
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
        cpath = os.path.join(cache_dir, f"bake_{gh}.npz")
        if os.path.exists(cpath):
            z = np.load(cpath)
            if "uvs" in z and len(z["uvs"]) == len(UVS):
                UVS = z["uvs"].astype(np.float32)
                ME.uv_layers.active.data.foreach_set("uv", UVS.ravel())
                ME.update()
                log("loaded cached bake + uvs", cpath)
                return {k: z[k].astype(np.float32) for k in LAYERS}
    if "nobake" in ARGS:   # paint-only iterations must never touch the GPU outside the shared turn
        raise SystemExit("nobake: no cached bake for this geometry")
    maps = bake_maps()
    if cache_dir:   # lossless, so a cached repaint is identical to a fresh bake
        np.savez(os.path.join(cache_dir, f"bake_{gh}.npz"), uvs=UVS,
                 **{k: v.astype(np.float32) for k, v in maps.items()})
    return maps


def export_glb(root, objs):
    os.makedirs(os.path.dirname(GLB_PATH), exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    root.select_set(True)
    for o in objs.values():
        o.select_set(True)
    bpy.context.view_layer.objects.active = root
    bpy.ops.export_scene.gltf(
        filepath=GLB_PATH, export_format="GLB", use_selection=True, export_apply=True, export_yup=True,
        export_cameras=False, export_lights=False, export_extras=False, export_attributes=False,
        export_texcoords=True, export_normals=True, export_tangents=False, export_materials="EXPORT",
        export_image_format="JPEG", export_image_quality=90, export_draco_mesh_compression_enable=False,
        export_animations=True, export_animation_mode="ACTIONS", export_merge_animation="ACTION",
        export_force_sampling=True, export_frame_range=False, export_optimize_animation_size=False,
        export_vertex_color="NONE",
    )
    log("GLB", GLB_PATH, os.path.getsize(GLB_PATH), "bytes")


def run_full():
    maps = load_or_bake()
    if "debugmaps" in ARGS:
        for nm in ("occ", "misc"):
            save_atlas(np.clip(maps[nm], 0, 1), os.path.join(RENDERS, f"map_{nm}.png"))
    rgb = paint_atlas(maps)
    del maps
    atlas_img = save_atlas(rgb, os.path.join(RENDERS, "atlas.png"))
    mats = make_materials(atlas_img)
    ME.materials.clear()
    for m in mats:
        ME.materials.append(m)
    rid_arr = np.empty(len(ME.polygons), np.float32)
    ME.attributes["rid"].data.foreach_get("value", rid_arr)
    ME.polygons.foreach_set("material_index", (np.rint(rid_arr) == FLAME).astype(np.int32))
    ME.update()
    root, objs = split_groups(OB)
    add_idle(objs)
    export_glb(root, objs)

    setup_stage()
    scene.frame_set(0)
    if "nopost" not in ARGS:
        camera_fit(**HERO)
        render(POSTER_PATH, 1200, int(arg("poster_samples", 128)), "WEBP")
        log("poster", POSTER_PATH, os.path.getsize(POSTER_PATH))
    if "preview" in ARGS:
        views = {
            "hero": HERO,
            "front": dict(az=0.0, el=8.0, lens=60.0),
            "side": dict(az=90.0, el=8.0, lens=60.0),
            "back": dict(az=205.0, el=20.0, lens=60.0),
            "top": dict(az=25.0, el=60.0, lens=60.0),
            "low": dict(az=-35.0, el=4.0, lens=50.0, fill_frac=0.9),
        }
        only = arg("views")
        for nm in (only.split(",") if only else views):
            camera_fit(**views[nm])
            p = os.path.join(RENDERS, nm + ".png")
            render(p, int(arg("res", 1000)), 64)
            composite_dark(p)
        if not only or "wire" in ARGS:
            camera_fit(**HERO)
            render_wire(objs, os.path.join(RENDERS, "wire.png"), int(arg("wres", 1600)))
            render_wire(objs, os.path.join(RENDERS, "wire_clay.png"), int(arg("wres", 1600)), clay=make_clay())
        if not only:
            camera_fit(az=28.0, el=14.0, lens=85.0, fill_frac=0.9, objs=[objs[G_STATIC]])
            CAM.location = CAM.location.lerp(Vector((0.05, -0.1, 0.95)), 0.55)
            CAM.rotation_euler = (Vector((0.05, 0.0, 0.85)) - CAM.location).to_track_quat("-Z", "Y").to_euler()
            p = os.path.join(RENDERS, "close.png")
            render(p, int(arg("res", 1000)), 64)
            composite_dark(p)
    bpy.ops.wm.save_as_mainfile(filepath=BLEND_PATH, compress=True)
    log("DONE tris", TRIS, "uv util %.1f%%" % (100 * UV_UTIL), "islands", N_ISL, "dims",
        [round(v, 3) for v in DIMS])


if UVTEST:
    tris_uv, tris_3d = [], []
    co3 = np.empty(len(ME.vertices) * 3, np.float32)
    ME.vertices.foreach_get("co", co3)
    co3 = co3.reshape(-1, 3)
    for poly in ME.polygons:
        li = list(poly.loop_indices)
        vi = list(poly.vertices)
        for i in range(1, len(li) - 1):
            tris_uv.append([UVS[li[0]], UVS[li[i]], UVS[li[i + 1]]])
            tris_3d.append([co3[vi[0]], co3[vi[i]], co3[vi[i + 1]]])
    np.save(os.path.join(RENDERS, "uv_tris.npy"), np.array(tris_uv, np.float32))
    np.save(os.path.join(RENDERS, "uv_tris3d.npy"), np.array(tris_3d, np.float32))
    log("UVTEST done")
elif CLAY:
    run_clay()
else:
    run_full()
