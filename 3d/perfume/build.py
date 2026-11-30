"""Nuvare perfume flacon (portfolio sample brand), modelled from the packshot of the Nuvare ad.

Run from the repo root (every render goes through the shared GPU slot of the portfolio brief):
  blender -b --factory-startup -P 3d/perfume/build.py                     # build + export + poster
  blender -b --factory-startup -P 3d/perfume/build.py -- nopost           # export only (no render)
  blender -b --factory-startup -P 3d/perfume/build.py -- nopost preview close refmatch
      preview: QA views in 3d/perfume/renders/ (+ *_dark.png over the site's #0a0a0a)
      close: cap and label close-ups;  refmatch: matched-camera render of the ad packshot + alpha mask
      views=hero,front  only those views;  half  50 % resolution tests;  matmode=physical|web|hybrid

Reference: public/ads/nuvare.jpg, the final packshot of public/ads/nuvare.mp4 (15-19 s). Landmarks were
measured on that 540x960 frame taking the glass body as 70 mm wide (0.260 mm per pixel).

Contract with the website (<model-viewer>, environment-image="neutral"):
  real scale in metres, origin at the bottom centre, label facing +Z after export (Blender: -Y, Z up),
  one node per part under the `NuvarePerfume` root, Principled BSDF materials only. Transmission, volume
  (thickness + attenuation colour/distance) and IOR export as KHR_materials_transmission / _volume / _ior,
  the lacquered cap as KHR_materials_clearcoat. One 512 px JPEG (the liquid's glow), no cameras or
  lights, no Draco/meshopt. See "Look-dev for the site" below for the web-specific material values.
Modelling units are millimetres (meshes are written in metres).
Everything is generated from an empty scene, so the script is idempotent.
"""
import bpy
import bmesh
import math
import os
import sys

import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
RENDERS = os.path.join(HERE, "renders")
GLB_PATH = os.path.join(ROOT, "public", "models", "perfume.glb")
POSTER_PATH = os.path.join(ROOT, "public", "models", "perfume.webp")
FONT_FILE = "C:/Windows/Fonts/PERTILI.TTF"   # Perpetua Titling MT Light: used to build the print, never shipped
MM = 0.001

# ---- dimensions in mm (measured on the reference frame)
W, D, H = 70.0, 40.0, 92.6            # glass body: width, depth, height
CHAMF = 4.0                           # 45-degree chamfer leg on the four vertical corners
RF = 0.9                              # fillet on every vertical facet edge (thin highlight lines)
RB = 1.6                              # bottom edge round
RT = 3.2                              # shoulder round
WALL, BASE, TOPG = 5.7, 17.0, 6.0     # glass thickness: walls, solid base, shoulder
CAV_R = 6.0                           # cavity radius on every edge
GAP = 0.15                            # liquid inset from the cavity (thin air film)
FILL_GAP = 3.5                        # head space under the shoulder
COL_H = 5.6                           # gold collar height (radius 15 mm)
CAP_HW, CAP_HD, CAP_C = 21.4, 17.5, 9.6   # cap, top of the faces: half width, half depth, chamfer leg
CAP_TAPER = 0.87                      # bottom / top scale of the cap faces (the cap widens upward)
CAP_HV, CAP_CROWN = 33.0, 5.5         # cap face height, crown height
Z_FILL = H - TOPG - FILL_GAP

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.name = "Nuvare"
scene.unit_settings.system = "METRIC"
COL = scene.collection


# --------------------------------------------------------------------------------------
# materials (Principled BSDF only)
# --------------------------------------------------------------------------------------
def lin(h):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(((v + 0.055) / 1.055) ** 2.4 if v > 0.04045 else v / 12.92 for v in c)


def principled(name, color, rough, metal=0.0, ior=1.5, transmission=0.0, coat=0.0, coat_rough=0.03,
               cull=False, spec=0.5):
    m = bpy.data.materials.new(name)
    if m.node_tree is None:          # Blender < 5 creates materials without nodes
        m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*color, 1.0)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["IOR"].default_value = ior
    b.inputs["Transmission Weight"].default_value = transmission
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Coat Roughness"].default_value = coat_rough
    b.inputs["Specular IOR Level"].default_value = spec
    m.use_backface_culling = cull          # glTF doubleSided = not culled
    m.diffuse_color = (*color, 1.0)
    return m


_GLTF_GROUP = []


def gltf_output_group():
    """The node group the glTF exporter reads KHR_materials_volume thickness from. It must also carry
    the Occlusion socket: without it the exporter inlines (flattens) the group and loses Thickness."""
    if not _GLTF_GROUP:
        ng = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        for name in ("Occlusion", "Thickness"):
            ng.interface.new_socket(name=name, in_out="INPUT", socket_type="NodeSocketFloat")
        _GLTF_GROUP.append(ng)
    return _GLTF_GROUP[0]


def add_volume(m, thickness, web, physical=None):
    """KHR_materials_volume: thickness (m) -> thicknessFactor; Volume Absorption colour / density ->
    attenuationColor / (1 / attenuationDistance). `web` = (colour, distance) is what the glTF carries,
    `physical` (default: web) is what the Cycles renders use (see cycles_volume)."""
    color, dist = web
    pcolor, pdist = physical or web
    nt = m.node_tree
    g = nt.nodes.new("ShaderNodeGroup")
    g.node_tree = gltf_output_group()
    g.inputs["Thickness"].default_value = thickness
    g.location = (300, -260)
    va = nt.nodes.new("ShaderNodeVolumeAbsorption")
    va.inputs["Color"].default_value = (*color, 1.0)
    va.inputs["Density"].default_value = 1.0 / dist
    va.location = (300, -420)
    nt.links.new(va.outputs[0], nt.nodes.get("Material Output").inputs["Volume"])
    m["att_physical"] = [*map(float, pcolor), float(pdist)]


def cycles_volume(m, color, d):
    """glTF-form attenuation (T = c^(x/d)) -> Cycles absorption (T = exp(-density (1 - colour) x)):
    the same transmittance per channel. Applied after the export, for the Cycles renders only."""
    c = list(color)
    k = [-math.log(max(ci, 1e-4)) / d for ci in c]
    dens = max(k)
    va = next(n for n in m.node_tree.nodes if n.bl_idname == "ShaderNodeVolumeAbsorption")
    va.inputs["Density"].default_value = dens
    va.inputs["Color"].default_value = (*[1.0 - ki / dens if dens > 0 else 1.0 for ki in k], 1.0)


# Look-dev for the site. <model-viewer> draws on a transparent canvas, and three.js then fills its
# transmission buffer with flat 50 % white wherever nothing opaque sits behind the glass: clear glass reads
# as frosted white on the dark stage (checked in the real viewer with Muestras/portafolio/3d-perfume/src/
# mv_check.mjs). So the glTF glass transmits ~5 % (on a near-black stage a clear block shows little more than
# its reflections), the liquid carries a baked "backlit volume" glow, and the print gets a token transmission
# so three.js keeps it out of the refraction buffer (otherwise the glass shows a ghost copy of the lettering). The Cycles renders use the physical
# values instead: clear flint glass, absorbing amber, no glow. The lacquered cap reflects only at its
# clear coat (the black paint layer under it has no specular of its own: spec 0).
AMBER = lin("#c2601e")
GLOW_STRENGTH = 10.0
MAT = {
    "glass": principled("Glass", (1.0, 1.0, 1.0), 0.0, ior=1.52, transmission=1.0, cull=True),
    "liquid": principled("Perfume", (1.0, 1.0, 1.0), 0.0, ior=1.36, transmission=1.0, spec=0.08),
    "cap": principled("Cap_Black_Lacquer", lin("#0c0c0d"), 0.2, coat=1.0, coat_rough=0.025, spec=0.0),
    "gold": principled("Collar_Gold", (1.0, 0.78, 0.45), 0.2, metal=1.0),
    "print": principled("Print_Gold", (1.0, 0.77, 0.43), 0.4, metal=1.0, transmission=0.001),
}
WEB_GLASS = ((0.052, 0.049, 0.044), 0.008)       # ~5 % transmitted through the 8 mm thickness
add_volume(MAT["glass"], 0.008, WEB_GLASS, ((0.935, 0.975, 0.962), 0.2))
add_volume(MAT["liquid"], 0.028, (AMBER, 0.028))       # cognac amber over the bottle depth
# (the liquid touches glass, not air: its surface reflection is a fraction of a liquid/air one, hence spec)


# --------------------------------------------------------------------------------------
# geometry helpers (mm)
# --------------------------------------------------------------------------------------
def oct_poly(hw, hd, c):
    """CCW rectangle with 45-degree corner chamfers of leg c (8 vertices, starting on the right side)."""
    return np.array([(hw, -(hd - c)), (hw, hd - c), (hw - c, hd), (-(hw - c), hd),
                     (-hw, hd - c), (-hw, -(hd - c)), (-(hw - c), -hd), (hw - c, -hd)], float)


def fillet(V, r, seg):
    """Round every vertex of the convex CCW polygon V with radius r (seg segments per corner)."""
    V = np.asarray(V, float)
    n = len(V)
    out = []
    for i in range(n):
        p0, p1, p2 = V[i - 1], V[i], V[(i + 1) % n]
        d1 = (p1 - p0) / np.linalg.norm(p1 - p0)
        d2 = (p2 - p1) / np.linalg.norm(p2 - p1)
        phi = math.atan2(d1[0] * d2[1] - d1[1] * d2[0], float(d1 @ d2))
        t = r * math.tan(phi / 2)
        pin = p1 - d1 * t
        c = pin + np.array([-d1[1], d1[0]]) * r
        a0 = math.atan2(pin[1] - c[1], pin[0] - c[0])
        for j in range(seg + 1):
            a = a0 + phi * j / seg
            out.append((c[0] + r * math.cos(a), c[1] + r * math.sin(a)))
    return np.array(out)


def loft(bm, rings, cap_bottom=True, cap_top=True):
    """Quad strips between equal-count CCW rings (bottom to top), optional flat end caps."""
    vr = [[bm.verts.new(tuple(map(float, p))) for p in ring] for ring in rings]
    n = len(vr[0])
    for a, b in zip(vr[:-1], vr[1:]):
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((a[i], a[j], b[j], b[i]))
    if cap_bottom:
        bm.faces.new(list(reversed(vr[0])))
    if cap_top:
        bm.faces.new(vr[-1])
    return vr


def rounded_box(hw, hd, z0, z1, r, seg=8):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * 2 * hw, v.co.y * 2 * hd, z0 + (v.co.z + 0.5) * (z1 - z0)))
    bmesh.ops.bevel(bm, geom=list(bm.edges), offset=r, offset_type="OFFSET", segments=seg,
                    profile=0.5, affect="EDGES", clamp_overlap=False)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def bm_append(dst, src):
    src.verts.index_update()
    vmap = [dst.verts.new(v.co) for v in src.verts]
    for f in src.faces:
        dst.faces.new([vmap[v.index] for v in f.verts])


def lathe(profile, n=96):
    """Closed solid of revolution; profile (r, z) runs from the bottom axis point to the top one."""
    bm = bmesh.new()
    rings = []
    for r, z in profile[1:-1]:
        rings.append([bm.verts.new((r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), z))
                      for k in range(n)])
    for a, b in zip(rings[:-1], rings[1:]):
        for k in range(n):
            bm.faces.new((a[k], a[(k + 1) % n], b[(k + 1) % n], b[k]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


PARTS = []


def mesh_object(name, bm, mat, sharp_deg=40.0, weighted=True, parent=None):
    for v in bm.verts:
        v.co *= MM
    bm.normal_update()
    # geometric face order: some bmesh ops return faces in run-dependent order; this keeps the GLB byte-stable
    def face_key(f):
        c = f.calc_center_median() / MM
        return round(c.z, 3) * 1e6 + round(c.y, 3) * 1e3 + round(c.x, 3)
    bm.faces.sort(key=face_key)
    lim = math.radians(sharp_deg)
    for f in bm.faces:
        f.smooth = True
    for e in bm.edges:
        e.smooth = (not e.is_manifold) or e.calc_face_angle(0.0) < lim
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    COL.objects.link(ob)
    if weighted:
        mod = ob.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
        mod.mode = "FACE_AREA"
        mod.keep_sharp = True
        mod.weight = 50
    if parent is not None:
        ob.parent = parent
    PARTS.append(ob)
    return ob


# --------------------------------------------------------------------------------------
# parts
# --------------------------------------------------------------------------------------
root = bpy.data.objects.new("NuvarePerfume", None)
root.empty_display_size = 0.05
COL.objects.link(root)

# ---- glass: chamfered block with rounded shoulder and foot, thick walls, cavity and solid base
def body_ring(d, z):
    poly = oct_poly(W / 2 - d, D / 2 - d, CHAMF - d * (2 - math.sqrt(2)))
    pts = fillet(poly, RF, 4)
    return np.column_stack([pts, np.full(len(pts), z)])


rings = []
for j in range(5):                       # foot round
    a = 0.5 * math.pi * j / 4
    rings.append(body_ring(RB * (1 - math.sin(a)), RB * (1 - math.cos(a))))
for j in range(9):                       # shoulder round
    b = 0.5 * math.pi * j / 8
    rings.append(body_ring(RT * (1 - math.cos(b)), H - RT + RT * math.sin(b)))
glass_bm = bmesh.new()
loft(glass_bm, rings)
cavity = rounded_box(W / 2 - WALL, D / 2 - WALL, BASE, H - TOPG, CAV_R, seg=8)
bmesh.ops.reverse_faces(cavity, faces=cavity.faces)        # cavity normals point into the hollow
bm_append(glass_bm, cavity)
cavity.free()
glass = mesh_object("Glass", glass_bm, MAT["glass"], sharp_deg=40.0, parent=root)

# ---- liquid: the cavity minus a thin air film, cut flat at the fill line
liq = rounded_box(W / 2 - WALL - GAP, D / 2 - WALL - GAP, BASE + GAP, H - TOPG - GAP, CAV_R - GAP, seg=8)
bmesh.ops.bisect_plane(liq, geom=liq.verts[:] + liq.edges[:] + liq.faces[:], dist=1e-5,
                       plane_co=(0, 0, Z_FILL), plane_no=(0, 0, 1), clear_outer=True)
rim = sorted({v for e in liq.edges if e.is_boundary for v in e.verts},
             key=lambda v: math.atan2(v.co.y, v.co.x))      # explicit fan: same triangles on every run
hub = liq.verts.new((0.0, 0.0, Z_FILL))
for i in range(len(rim)):
    liq.faces.new((hub, rim[i], rim[(i + 1) % len(rim)]))
bmesh.ops.recalc_face_normals(liq, faces=liq.faces)
liquid = mesh_object("Liquid", liq, MAT["liquid"], sharp_deg=40.0, parent=root)


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def bake_glow(ob, size=512):
    """Box-projected UVs for the liquid (front/back | sides | top/bottom side by side) and a baked
    emissive gradient lit like the ad packshot: deep cognac core, golden rim light along the side
    walls and the floor of the cavity, darker under the shoulder, one soft diagonal sheen."""
    me = ob.data
    uvl = me.uv_layers.new(name="UVMap")
    V = np.array([v.co[:] for v in me.vertices])
    lo, hi = V.min(0), V.max(0)
    S = (V - lo) / (hi - lo)
    regions = {1: (0.01, 0.49, 0), 0: (0.51, 0.74, 1), 2: (0.76, 0.99, 1)}   # axis -> u0, u1, across-axis
    for poly in me.polygons:
        ax = int(np.argmax(np.abs(poly.normal[:])))
        u0, u1, across = regions[ax]
        along = 0 if ax == 2 else 2                 # top/bottom faces run along x, the rest along z
        for li in poly.loop_indices:
            s = S[me.loops[li].vertex_index]
            uvl.data[li].uv = (u0 + (u1 - u0) * s[across], 0.01 + 0.98 * s[along])
    # gradient in linear light; GLOW_STRENGTH x the glass transmission (~0.05) brings it to screen values
    core = np.array((0.105, 0.021, 0.0026))
    rim = np.array((0.88, 0.42, 0.11))
    floor_ = np.array((0.62, 0.27, 0.055))
    warm = np.array((0.20, 0.065, 0.009))
    c = (np.arange(size) + 0.5) / size
    U, Vv = np.meshgrid(c, c)
    img = np.zeros((size, size, 3))
    for ax, (u0, u1, _) in regions.items():
        m = (U >= u0 - 0.01) & (U < u1 + 0.01)
        s = np.clip((U - u0) / (u1 - u0), 0, 1)
        t = np.clip((Vv - 0.01) / 0.98, 0, 1)
        r_s = np.exp(-np.minimum(s, 1 - s) / 0.085)
        if ax == 2:      # top / bottom faces: rim all round, no vertical gradient
            r = np.maximum(r_s, np.exp(-np.minimum(t, 1 - t) / 0.085))
            col = core + rim * (0.7 * r)[..., None]
        else:
            low = np.exp(-t / 0.09)
            glow = np.exp(-((s - 0.5) / 0.36) ** 2 - ((t - 0.24) / 0.26) ** 2)
            sheen = 0.05 * np.exp(-((s - 0.62 * t - 0.12) / 0.07) ** 2)
            dim = 1.0 - 0.45 * smoothstep(0.72, 1.0, t)
            col = (core + rim * r_s[..., None] + floor_ * low[..., None] + warm * glow[..., None]
                   + rim * sheen[..., None]) * dim[..., None]
        img[m] = col[m]
    img = np.clip(img, 0.0, 1.0)
    srgb = np.where(img <= 0.0031308, img * 12.92, 1.055 * np.power(img, 1 / 2.4) - 0.055)
    im = bpy.data.images.new("Perfume_Glow", size, size, alpha=False)
    px = np.ones((size, size, 4), np.float32)
    px[..., :3] = srgb
    im.pixels.foreach_set(px.ravel())
    im.pack()
    nt = MAT["liquid"].node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = im
    tex.location = (-400, -200)
    b = nt.nodes.get("Principled BSDF")
    nt.links.new(tex.outputs["Color"], b.inputs["Emission Color"])
    b.inputs["Emission Strength"].default_value = GLOW_STRENGTH
    return im


GLOW_IMG = bake_glow(liquid)

# ---- gold collar (lathe): seat flange, sleeve with a fine groove, rounded top
z = H + 0.02
profile = [(0.0, 0.0), (15.3, 0.0), (15.5, 0.1), (15.55, 0.35), (15.5, 0.6), (15.3, 0.7),
           (15.0, 0.78), (15.0, 3.9), (14.75, 4.0), (14.75, 4.3), (15.0, 4.4), (15.0, 5.25),
           (14.93, 5.47), (14.72, 5.58), (0.0, 5.58)]
collar = mesh_object("Collar", lathe([(r, z + h) for r, h in profile], 96), MAT["gold"], sharp_deg=50.0,
                     weighted=False, parent=root)

# ---- faceted black cap: octagonal frustum widening upward, emerald-style crown, flat table
def cap_bm():
    bm = bmesh.new()
    z0 = H + COL_H + 0.02
    z1, z2 = z0 + CAP_HV, z0 + CAP_HV + CAP_CROWN
    top = oct_poly(CAP_HW, CAP_HD, CAP_C)
    vb = [bm.verts.new((x * CAP_TAPER, y * CAP_TAPER, z0)) for x, y in top]
    vt = [bm.verts.new((x, y, z1)) for x, y in top]
    fx, fy = CAP_HW - CAP_C, CAP_HD - CAP_C
    tfr, tbr = bm.verts.new((fx, -fy, z2)), bm.verts.new((fx, fy, z2))
    tbl, tfl = bm.verts.new((-fx, fy, z2)), bm.verts.new((-fx, -fy, z2))
    for i in range(8):
        j = (i + 1) % 8
        bm.faces.new((vb[i], vb[j], vt[j], vt[i]))
    bottom = bm.faces.new(list(reversed(vb)))
    crown = [(vt[0], vt[1], tbr, tfr), (vt[1], vt[2], tbr), (vt[2], vt[3], tbl, tbr), (vt[3], vt[4], tbl),
             (vt[4], vt[5], tfl, tbl), (vt[5], vt[6], tfl), (vt[6], vt[7], tfr, tfl), (vt[7], vt[0], tfr)]
    for f in crown:
        bm.faces.new(f)
    bm.faces.new((tfr, tbr, tbl, tfl))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    # bevel weights: rounder foot edge, thin glints on every facet edge
    bw = bm.edges.layers.float.new("bevel_weight_edge")
    for e in bm.edges:
        e[bw] = 1.0 if e in bottom.edges else 0.4
    return bm


cap = mesh_object("Cap", cap_bm(), MAT["cap"], sharp_deg=30.0, weighted=False, parent=root)
bev = cap.modifiers.new("Bevel", "BEVEL")
bev.limit_method = "WEIGHT"
bev.width = 1.1 * MM
bev.segments = 3
bev.profile = 0.5
bev.harden_normals = True
wn = cap.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
wn.mode = "FACE_AREA"
wn.keep_sharp = True


# ---- gold print on the front face: NUVARE / NUIT D'AMBRE (font geometry)
FONT = bpy.data.fonts.load(FONT_FILE, check_existing=True)


def text_geom(body, cap_h, width, bold):
    """Triangulated 2D outline (mm) with the baseline at y = 0, centred on x = 0, sized to the
    measured cap height and tracked to the measured line width."""
    cu = bpy.data.curves.new("tmp_text", "FONT")
    cu.body = body
    cu.font = FONT
    cu.size = 1.0
    cu.resolution_u = 5
    cu.offset = bold
    ob = bpy.data.objects.new("tmp_text", cu)
    COL.objects.link(ob)

    def geom(spacing):
        cu.space_character = spacing
        bpy.context.view_layer.update()
        ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.triangulate(bm, faces=bm.faces)
        V = np.array([v.co[:2] for v in bm.verts], float)
        F = [[v.index for v in f.verts] for f in bm.faces]
        bm.free()
        ev.to_mesh_clear()
        return V, F

    (V1, _), (V2, _) = geom(1.0), geom(2.0)
    capv = V1[:, 1].max()
    w1, w2 = np.ptp(V1[:, 0]), np.ptp(V2[:, 0])
    want = width / cap_h * capv
    s = 1.0 + (want - w1) / (w2 - w1)
    V, F = geom(s)
    bpy.data.objects.remove(ob)
    bpy.data.curves.remove(cu)
    k = cap_h / V[:, 1].max()
    V = V * k
    V[:, 0] -= (V[:, 0].min() + V[:, 0].max()) / 2
    print(f"TEXT {body!r}: spacing {s:.3f}, cap {cap_h} mm, width {np.ptp(V[:, 0]):.2f} mm, tris {len(F)}")
    return V, F


label_bm = bmesh.new()
YF = -D / 2 - 0.05                    # 0.05 mm proud of the front face
for body, cap_h, width, base_z, bold in (("NUVARE", 4.8, 37.7, 58.5, 0.012),
                                          ("NUIT D\u2019AMBRE", 1.85, 26.3, 50.5, 0.012)):
    V, F = text_geom(body, cap_h, width, bold)
    vs = [label_bm.verts.new((float(x), YF, base_z + float(y))) for x, y in V]
    for f in F:
        try:
            label_bm.faces.new([vs[i] for i in f])
        except ValueError:
            pass
for f in label_bm.faces:                 # every glyph faces the front (-Y)
    f.normal_update()
    if f.normal.y > 0:
        f.normal_flip()
label = mesh_object("Label", label_bm, MAT["print"], sharp_deg=10.0, weighted=False, parent=root)

bpy.context.view_layer.update()

# --------------------------------------------------------------------------------------
# checks
# --------------------------------------------------------------------------------------
def world_points(obs, step=1):
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for ob in obs:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ob.matrix_world
        pts.extend(mw @ v.co for v in list(me.vertices)[::step])
        ev.to_mesh_clear()
    return pts


ALL_PTS = world_points(PARTS)
P = np.array([p[:] for p in ALL_PTS])
LO, HI = P.min(0), P.max(0)
DIMS = HI - LO
print("DIMS mm", [round(v * 1000, 2) for v in DIMS], "min", [round(v * 1000, 2) for v in LO])
dg = bpy.context.evaluated_depsgraph_get()
TRIS = {}
for ob in PARTS:
    me = ob.evaluated_get(dg).to_mesh()
    me.calc_loop_triangles()
    TRIS[ob.name] = len(me.loop_triangles)
    ob.evaluated_get(dg).to_mesh_clear()
print("TRIS", TRIS, "total", sum(TRIS.values()))
try:
    bmv = bmesh.new()
    bmv.from_mesh(liquid.data)
    print("LIQUID VOLUME ml", round(bmv.calc_volume() * 1e6, 1))
    bmv.free()
except Exception as exc:
    print("volume failed", exc)

# --------------------------------------------------------------------------------------
# export
# --------------------------------------------------------------------------------------
os.makedirs(os.path.dirname(GLB_PATH), exist_ok=True)
bpy.ops.object.select_all(action="DESELECT")
for ob in [root] + PARTS:
    ob.select_set(True)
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
    export_texcoords=True,                 # only the liquid has UVs (glow texture)
    export_draco_mesh_compression_enable=False,
    export_materials="EXPORT",
    export_image_format="JPEG",
    export_image_quality=92,
    export_extras=False,
)


def glb_post(path):
    """The exporter forces doubleSided = false on every KHR_materials_volume material. The liquid needs
    true: three.js only refracts what is in its transmission buffer, and a transmissive mesh gets there
    through its back faces. Without it the liquid is invisible behind the glass."""
    import json
    import struct
    with open(path, "rb") as fh:
        data = fh.read()
    clen, _ = struct.unpack_from("<I4s", data, 12)
    gl = json.loads(data[20:20 + clen])
    for m in gl["materials"]:
        if m["name"] == "Perfume":
            m["doubleSided"] = True
    js = json.dumps(gl, separators=(",", ":")).encode("utf-8")
    js += b" " * ((4 - len(js) % 4) % 4)
    rest = data[20 + clen:]
    with open(path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, 20 + len(js) + len(rest)))
        fh.write(struct.pack("<I4s", len(js), b"JSON"))
        fh.write(js)
        fh.write(rest)


glb_post(GLB_PATH)
print("GLB SIZE:", os.path.getsize(GLB_PATH))

# --------------------------------------------------------------------------------------
# Cycles studio (not exported): physical glass and liquid, no glow
# --------------------------------------------------------------------------------------
WEB_GLOW_SCALE = 0.5      # Cycles crosses ~5.7 mm of front wall where three.js applies the 8 mm thickness


HYBRID_GLOW = float(next((a[5:] for a in ARGS if a.startswith("glow=")), "0.55"))


def set_matmode(mode):
    """physical: clear flint glass, absorbing amber, no glow (the real object, lit by cards).
    web: the glTF look-dev values (dark-transmitting glass, glowing liquid), i.e. what the site shows.
    hybrid (poster): physically clear glass around the site's glowing liquid, at the site's brightness."""
    *pc, pd = list(MAT["glass"]["att_physical"])
    cycles_volume(MAT["glass"], *(WEB_GLASS if mode == "web" else (pc, pd)))
    cycles_volume(MAT["liquid"], AMBER, 0.028)
    b = MAT["liquid"].node_tree.nodes.get("Principled BSDF")
    b.inputs["Emission Strength"].default_value = {"web": GLOW_STRENGTH * WEB_GLOW_SCALE,
                                                   "hybrid": HYBRID_GLOW}.get(mode, 0.0)
    for key in ("glass", "liquid"):
        try:
            MAT[key].cycles.homogeneous_volume = True
        except Exception:
            pass


MATMODE = next((a[8:] for a in ARGS if a.startswith("matmode=")), "hybrid")
set_matmode(MATMODE)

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
cy = scene.cycles
cy.use_denoising = True
cy.max_bounces = 32
cy.transmission_bounces = 32
cy.glossy_bounces = 8
cy.diffuse_bounces = 3
cy.transparent_max_bounces = 16
cy.volume_bounces = 0
cy.caustics_reflective = False
cy.caustics_refractive = False
cy.blur_glossy = 0.5
scene.view_settings.view_transform = "AgX"
for look in ("AgX - Medium High Contrast", "Medium High Contrast"):
    try:
        scene.view_settings.look = look
        break
    except Exception:
        continue

world = bpy.data.worlds.new("Studio")
scene.world = world
if world.node_tree is None:          # Blender < 5 creates worlds without nodes
    world.use_nodes = True
wn_ = world.node_tree.nodes
bg = wn_.get("Background")
tex = wn_.new("ShaderNodeTexCoord")
sep = wn_.new("ShaderNodeSeparateXYZ")
ramp = wn_.new("ShaderNodeValToRGB")
world.node_tree.links.new(tex.outputs["Generated"], sep.inputs[0])
world.node_tree.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
world.node_tree.links.new(ramp.outputs["Color"], bg.inputs["Color"])
ramp.color_ramp.elements[0].position = 0.45
ramp.color_ramp.elements[1].position = 0.95
bg.inputs["Strength"].default_value = 1.0

CENTER = Vector((0, 0, 0.068))
LIGHTS = []


def area_light(name, loc, power, size, color=(1, 1, 1), size_y=None, target=CENTER, camera=False, glossy=True):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy = power
    ld.color = color
    if size_y:
        ld.shape = "RECTANGLE"
        ld.size, ld.size_y = size, size_y
    else:
        ld.size = size
    ob = bpy.data.objects.new(name, ld)
    ob.location = Vector(loc)
    ob.rotation_euler = (Vector(target) - ob.location).to_track_quat("-Z", "Y").to_euler()
    ob.visible_camera = camera
    ob.visible_glossy = glossy
    COL.objects.link(ob)
    LIGHTS.append(ob)
    return ob


def clear_lights():
    for ob in LIGHTS:
        ld = ob.data
        bpy.data.objects.remove(ob)
        bpy.data.lights.remove(ld)
    LIGHTS.clear()


def view_dir(az, el):
    a, e = math.radians(az), math.radians(el)
    return Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))


def studio(mode, az=-32.0, el=11.0):
    """Lights placed relative to the camera direction (az, el), so every view gets the same set-up.
    poster: product studio on black. Two vertical strip boxes behind the bottle draw the glass edges, a
      narrow key gives each lacquer facet one clean reflection, a top box lights the shoulder and the
      table of the cap, and a small box above the camera's mirror image lights the gold print without
      showing up in the front face of the glass.
    ad: the warm low-key mood of the Nuvare packshot (golden rims, lit print, glossy black floor)."""
    clear_lights()
    d = view_dir(az, el)
    flat = Vector((d.x, d.y, 0)).normalized()
    side = Vector((-flat.y, flat.x, 0))                        # camera right

    def around(right, back, up):
        return CENTER + side * right - flat * back + Vector((0, 0, up))

    label_c = CENTER + Vector((0, 0, -0.008))
    if mode == "poster":
        ramp.color_ramp.elements[0].color = (0.002, 0.002, 0.002, 1)
        ramp.color_ramp.elements[1].color = (0.014, 0.014, 0.015, 1)
        # for low cameras the key rises, so its reflection stays off the front face (mirror angle = -el)
        area_light("Key", around(-0.30, -0.22, 0.20 + 0.02 * max(0.0, 5.0 - el)), 7.0, 0.16, size_y=0.40,
                   color=(1.0, 0.97, 0.92))
        area_light("Strip_L", around(-0.24, 0.16, 0.0), 14.0, 0.035, size_y=0.40, color=(1.0, 0.96, 0.92))
        area_light("Strip_R", around(0.25, 0.14, 0.0), 14.0, 0.035, size_y=0.40, color=(0.95, 0.97, 1.0))
        area_light("Top", CENTER + Vector((0.0, 0.03, 0.36)), 5.0, 0.22, size_y=0.12)
        # the true mirror direction of the camera in the label plane is view_dir(-az, -el); 26 degrees
        # above it the glass no longer reflects the box, but the satin print (roughness 0.4) still does
        area_light("Print", label_c + view_dir(-az, -el + 26.0) * 0.55, 1.8, 0.16, size_y=0.10,
                   color=(1.0, 0.95, 0.88), target=label_c)
    else:
        warm, amber = (1.0, 0.72, 0.38), (1.0, 0.56, 0.20)
        ramp.color_ramp.elements[0].color = (0.0012, 0.0007, 0.0003, 1)
        ramp.color_ramp.elements[1].color = (0.004, 0.0022, 0.0009, 1)
        area_light("Rim_L", around(-0.17, 0.12, 0.02), 40.0, 0.08, size_y=0.42, color=amber)
        area_light("Rim_R", around(0.17, 0.12, 0.02), 40.0, 0.08, size_y=0.42, color=amber)
        cap_c = Vector((0, 0, 0.117))
        area_light("Cap", cap_c + view_dir(az - 7.0, el + 2.0) * 0.5, 3.0, 0.025, size_y=0.30,
                   color=(1.0, 0.92, 0.82), target=cap_c)
        area_light("Print", label_c + view_dir(-az, -el + 24.0) * 0.55, 2.2, 0.18, size_y=0.10,
                   color=warm, target=label_c)
        area_light("Top", CENTER + Vector((0.0, 0.04, 0.34)), 3.0, 0.2, size_y=0.1, color=warm)


cam_data = bpy.data.cameras.new("Camera")
cam = bpy.data.objects.new("Camera", cam_data)
COL.objects.link(cam)
scene.camera = cam
cam_data.clip_start = 0.01
cam_data.sensor_width = 36.0
FIT_PTS = world_points(PARTS, step=3)


def place(az, el, lens, target, dist):
    a, e = math.radians(az), math.radians(el)
    d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
    cam.location = target + d * dist
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam_data.lens = lens


def fit(az, el, lens, box, target=None, iters=8):
    """Aim along (az, el) and solve distance + target so the bottle's projected bounds fill `box`
    = (x0, x1, y0, y1) in normalised frame coordinates (y up). Width is only a limit, not forced."""
    tgt = Vector(target) if target is not None else CENTER.copy()
    dist = 0.5
    for _ in range(iters):
        place(az, el, lens, tgt, dist)
        bpy.context.view_layer.update()
        pr = np.array([world_to_camera_view(scene, cam, p)[:2] for p in FIT_PTS])
        (x0, y0), (x1, y1) = pr.min(0), pr.max(0)
        sc = max((y1 - y0) / (box[3] - box[2]), (x1 - x0) / (box[1] - box[0]))
        dist *= sc
        m = cam.matrix_world.to_3x3()
        aspect = scene.render.resolution_x / scene.render.resolution_y
        vis_w = 2 * dist * math.tan(cam_data.angle / 2) if aspect >= 1 else 2 * dist * math.tan(cam_data.angle / 2) * aspect
        vis_h = vis_w / aspect
        dx = (x0 + x1) / 2 - (box[0] + box[1]) / 2
        dy = (y0 + y1) / 2 - (box[2] + box[3]) / 2
        tgt += m @ Vector((dx * vis_w, dy * vis_h, 0)) * (1 / sc)
    place(az, el, lens, tgt, dist)
    bpy.context.view_layer.update()
    return tgt, dist


def render(path, res_x, res_y, samples, fmt="PNG", transparent=True):
    scene.render.resolution_x, scene.render.resolution_y = res_x, res_y
    scene.render.resolution_percentage = 50 if "half" in ARGS else 100
    scene.render.film_transparent = transparent
    cy.samples = samples
    scene.render.image_settings.file_format = fmt
    scene.render.image_settings.color_mode = "RGBA" if transparent else "RGB"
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


def shot(name, az, el, lens, box, res=(900, 900), samples=96, target=None):
    studio("poster", az, el)
    scene.render.resolution_x, scene.render.resolution_y = res
    fit(az, el, lens, box, target)
    path = os.path.join(RENDERS, f"{name}{'' if MATMODE == 'hybrid' else '_' + MATMODE}.png")
    render(path, res[0], res[1], samples)
    composite_dark(path)


HERO = (-32.0, 11.0, 85.0, (0.08, 0.92, 0.07, 0.93))
REF_BOX = (135 / 540, 404 / 540, 1 - 735 / 960, 1 - 207 / 960)   # bottle bounds in the 540x960 packshot

if "nopost" not in ARGS:
    studio("poster", *HERO[:2])
    scene.render.resolution_x = scene.render.resolution_y = 1200
    fit(*HERO)
    render(POSTER_PATH, 1200, 1200, 384, "WEBP")
    print("POSTER:", POSTER_PATH, os.path.getsize(POSTER_PATH))

if "preview" in ARGS:
    os.makedirs(RENDERS, exist_ok=True)
    views = {
        "hero": HERO,
        "front": (0.0, 3.0, 100.0, (0.1, 0.9, 0.06, 0.94)),
        "side": (90.0, 4.0, 100.0, (0.1, 0.9, 0.06, 0.94)),
        "back": (160.0, 12.0, 85.0, (0.1, 0.9, 0.06, 0.94)),
        "top": (-25.0, 55.0, 85.0, (0.1, 0.9, 0.08, 0.92)),
        "low": (25.0, -6.0, 85.0, (0.1, 0.9, 0.06, 0.94)),
    }
    only = [a for a in ARGS if a.startswith("views=")]
    names = only[0][6:].split(",") if only else list(views)
    for nme in names:
        shot(nme, *views[nme])
    if "close" in ARGS:
        res = (900, 900)
        scene.render.resolution_x, scene.render.resolution_y = res
        studio("poster", -28.0, 14.0)
        place(-28.0, 14.0, 100.0, Vector((0, 0, 0.112)), 0.21)
        render(os.path.join(RENDERS, "close_cap.png"), *res, 128)
        composite_dark(os.path.join(RENDERS, "close_cap.png"))
        studio("poster", -12.0, 4.0)
        place(-12.0, 4.0, 100.0, Vector((0, -0.02, 0.058)), 0.2)
        render(os.path.join(RENDERS, "close_label.png"), *res, 128)
        composite_dark(os.path.join(RENDERS, "close_label.png"))

if "refmatch" in ARGS:
    # camera matched to the packshot (front, level, long lens): the bottle spans x 135-404 and
    # y 207-735 px of the 540x960 frame; height and vertical position are solved, width is the test
    os.makedirs(RENDERS, exist_ok=True)
    studio("ad", 0.0, 2.4)
    floor_me = bpy.data.meshes.new("Floor")
    floor_me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
    floor = bpy.data.objects.new("Floor", floor_me)
    COL.objects.link(floor)
    floor_me.materials.append(principled("Floor_Black_Gloss", (0.003, 0.0025, 0.002), 0.05))
    res = (1080, 1920)
    scene.render.resolution_x, scene.render.resolution_y = res
    fit(0.0, 2.4, 100.0, (0.0, 1.0, REF_BOX[2], REF_BOX[3]))
    pr = np.array([world_to_camera_view(scene, cam, p)[:2] for p in FIT_PTS])
    print("REFMATCH bottle x px:", [round(v * 540, 1) for v in (pr[:, 0].min(), pr[:, 0].max())],
          "(packshot 135-404), y px:", [round((1 - v) * 960, 1) for v in (pr[:, 1].max(), pr[:, 1].min())],
          "(packshot 207-735)")
    render(os.path.join(RENDERS, "ref_match.png"), *res, 256, transparent=False)
    floor.hide_render = True                 # alpha of the bottle alone, for the outline overlay
    render(os.path.join(RENDERS, "ref_mask.png"), *res, 8)
print("DONE")
