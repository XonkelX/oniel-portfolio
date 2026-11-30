"""Validate public/models/armchair.glb against the web/AR contract.

Run from the repo root: blender -b --factory-startup -P 3d/armchair/validate.py
Parses the GLB directly (JSON + binary chunk) and checks: size, triangles, extensions (sheen present, no
Draco/meshopt), materials and textures, no cameras/lights, real-world dimensions, origin on the floor at the
centre, front toward +Z, no floating parts (welded connectivity + distance between parts), outward normals
(ray casting from outside), and the poster (1200x1200 with transparent background, composited on #0a0a0a).
"""
import json
import math
import os
import struct

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
GLB = os.path.join(REPO, "public", "models", "armchair.glb")
POSTER = os.path.join(REPO, "public", "models", "armchair.webp")
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    print(f"VALIDATE {'PASS' if ok else 'FAIL'} {name}: {detail}")


with open(GLB, "rb") as fh:
    data = fh.read()
magic, version, length = struct.unpack_from("<4sII", data, 0)
clen, _ = struct.unpack_from("<I4s", data, 12)
gl = json.loads(data[20:20 + clen])
boff = 20 + clen
blen, _ = struct.unpack_from("<I4s", data, boff)
BIN = data[boff + 8:boff + 8 + blen]
acc, views = gl["accessors"], gl["bufferViews"]
size = os.path.getsize(GLB)
print(f"VALIDATE file {GLB} {size} bytes ({size / 1048576:.3f} MB), glTF {version}, magic {magic}")
check("size <= 3 MB (ideal 1.5)", size <= 3 * 1048576, f"{size / 1048576:.3f} MB")

COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def read_acc(i):
    a = acc[i]
    v = views[a["bufferView"]]
    dt = np.dtype(COMP[a["componentType"]])
    n = NCOMP[a["type"]]
    off = v.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = v.get("byteStride", 0)
    if stride and stride != dt.itemsize * n:
        raw = np.frombuffer(BIN, np.uint8, count=stride * a["count"], offset=off).reshape(a["count"], stride)
        return raw[:, :dt.itemsize * n].copy().view(dt).reshape(a["count"], n)
    return np.frombuffer(BIN, dt, count=a["count"] * n, offset=off).reshape(a["count"], n)


ext = gl.get("extensionsUsed", [])
print("VALIDATE extensions used", ext)
check("KHR_materials_sheen exported", "KHR_materials_sheen" in ext)
check("no Draco / meshopt", not any(e in ext for e in ("KHR_draco_mesh_compression", "EXT_meshopt_compression")))
check("no cameras / lights", "cameras" not in gl and "KHR_lights_punctual" not in ext
      and not any("camera" in n for n in gl["nodes"]))
print("VALIDATE nodes", [(n.get("name"), n.get("children", [])) for n in gl["nodes"]])
print("VALIDATE meshes", [m["name"] for m in gl["meshes"]])
for m in gl.get("materials", []):
    pbr = m.get("pbrMetallicRoughness", {})
    print(f"VALIDATE material {m['name']!r}: baseColorTex {'baseColorTexture' in pbr}, metallic "
          f"{pbr.get('metallicFactor', 1)}, roughness {pbr.get('roughnessFactor', 1):.2f}, normalTex "
          f"{'normalTexture' in m}, occlusion texCoord {m.get('occlusionTexture', {}).get('texCoord', '-')}, "
          f"doubleSided {m.get('doubleSided', False)}, ext {list(m.get('extensions', {}))}")
    if "KHR_materials_sheen" in m.get("extensions", {}):
        print("VALIDATE   sheen", m["extensions"]["KHR_materials_sheen"])
check("occlusion on TEXCOORD_1 for every material",
      all(m.get("occlusionTexture", {}).get("texCoord") == 1 for m in gl["materials"]))


def jpeg_size(b):
    i = 2
    while i < len(b):
        if b[i] != 0xFF:
            i += 1
            continue
        mk = b[i + 1]
        if mk in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h
        i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    return None


tex_bytes = 0
for im in gl.get("images", []):
    v = views[im["bufferView"]]
    b = BIN[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]]
    tex_bytes += v["byteLength"]
    dims = jpeg_size(b) if im["mimeType"] == "image/jpeg" else struct.unpack(">II", b[16:24])
    print(f"VALIDATE image {im.get('name')!r} {im['mimeType']} {dims} {v['byteLength'] / 1024:.0f} KB")
check("textures <= 1024 px", all(max(jpeg_size(BIN[views[i['bufferView']].get('byteOffset', 0):]) or (0, 0)) <= 1024
                                 for i in gl.get("images", []) if i["mimeType"] == "image/jpeg"))

# ---- geometry (node transforms are identity here; verified below)
for n in gl["nodes"]:
    if any(k in n for k in ("matrix", "rotation", "scale", "translation")):
        print("VALIDATE note: node transform on", n.get("name"), {k: n[k] for k in ("matrix", "rotation", "scale",
                                                                                   "translation") if k in n})
P_all, F_all, N_all = [], [], []
tris = 0
off = 0
per_mesh = []
for mesh in gl["meshes"]:
    mt = 0
    for prim in mesh["primitives"]:
        pos = read_acc(prim["attributes"]["POSITION"]).astype(float)
        nrm = read_acc(prim["attributes"]["NORMAL"]).astype(float)
        idx = read_acc(prim["indices"]).astype(np.int64).reshape(-1, 3)
        print(f"VALIDATE primitive of {mesh['name']!r}: attributes {sorted(prim['attributes'])}, verts {len(pos)}")
        P_all.append(pos)
        N_all.append(nrm)
        F_all.append(idx + off)
        off += len(pos)
        mt += len(idx)
    per_mesh.append((mesh["name"], mt))
    tris += mt
P = np.vstack(P_all)
NV_ = np.vstack(N_all)
F = np.vstack(F_all)
print("VALIDATE triangles per mesh", per_mesh)
check("triangles <= 100k", tris <= 100000, f"{tris}")
lo, hi = P.min(0), P.max(0)
dims = hi - lo
print("VALIDATE bounds glTF min", np.round(lo, 4).tolist(), "max", np.round(hi, 4).tolist())
print(f"VALIDATE dimensions: width (X) {dims[0] * 100:.1f} cm, height (Y) {dims[1] * 100:.1f} cm, depth (Z) "
      f"{dims[2] * 100:.1f} cm")
check("real scale: width 75-85 cm", 0.75 <= dims[0] <= 0.85, f"{dims[0] * 100:.1f} cm")
check("origin on the floor (min Y = 0)", abs(lo[1]) < 1e-4, f"{lo[1]:.5f}")
foot = P[P[:, 1] < lo[1] + 0.035]          # plinth + oak tray underside: the footprint on the floor
fc = (foot.min(0) + foot.max(0)) / 2
check("origin at the centre of the footprint (X/Z)", abs(fc[0]) < 2e-3 and abs(fc[2]) < 2e-3,
      f"footprint centre x {fc[0]:.4f}, z {fc[2]:.4f}; bbox centre x {(lo[0] + hi[0]) / 2:.4f}, "
      f"z {(lo[2] + hi[2]) / 2:.4f}")
top = P[P[:, 1] > lo[1] + 0.92 * dims[1]]
check("front toward +Z (the tall back sits at -Z)", top[:, 2].mean() < -0.1, f"back top centroid z {top[:, 2].mean():.3f}")

# ---- welded connectivity -> parts, and their contact with each other
key = np.round(P / 2e-5).astype(np.int64)
_, weld = np.unique(key, axis=0, return_inverse=True)
weld = weld.reshape(-1)
parent = np.arange(weld.max() + 1)


def find(x):
    root = x
    while parent[root] != root:
        root = parent[root]
    while parent[x] != root:
        parent[x], x = root, parent[x]
    return root


W = weld[F]
for a, b in ((0, 1), (1, 2), (2, 0)):
    for u, v in zip(W[:, a], W[:, b]):
        ru, rv = find(u), find(v)
        if ru != rv:
            parent[ru] = rv
comp_of_face = np.array([find(w) for w in W[:, 0]])
comps = np.unique(comp_of_face)
print("VALIDATE connected parts (welded):", len(comps))
trees = {}
for c in comps:
    fi = np.where(comp_of_face == c)[0]
    vi = np.unique(F[fi])
    remap = {v: i for i, v in enumerate(vi)}
    trees[c] = (BVHTree.FromPolygons([Vector(p) for p in P[vi]], [[remap[v] for v in f] for f in F[fi]]), P[vi])
floating = []
for c in comps:
    tc, pc = trees[c]
    best = 1e9
    for d in comps:
        if d == c:
            continue
        td, _ = trees[d]
        if tc.overlap(td):
            best = 0.0
            break
        for p in pc[::max(1, len(pc) // 400)]:
            hit = td.find_nearest(Vector(p))
            if hit[0] is not None:
                best = min(best, hit[3])
    touches_floor = pc[:, 1].min() < lo[1] + 1e-4
    print(f"VALIDATE   part {c}: {len(pc)} verts, y {pc[:, 1].min():.3f}..{pc[:, 1].max():.3f}, "
          f"gap to nearest part {best * 1000:.2f} mm{' (on the floor)' if touches_floor else ''}")
    if best > 0.002:
        floating.append(c)
check("no floating parts (every part touches or intersects another)", not floating, f"{len(floating)} floating")

# ---- normals: stored vertex normals agree with the winding, and first hits from outside face the viewer
fn = np.cross(P[F[:, 1]] - P[F[:, 0]], P[F[:, 2]] - P[F[:, 0]])
area = np.linalg.norm(fn, axis=1)
ok = area > 1e-12
fn_u = fn[ok] / area[ok, None]
vn = NV_[F[ok]].mean(axis=1)
agree = np.sum(np.einsum("ij,ij->i", fn_u, vn) > 0) / ok.sum()
check("vertex normals agree with triangle winding", agree > 0.995, f"{agree * 100:.2f}% of triangles")
tree = BVHTree.FromPolygons([Vector(p) for p in P], F.tolist())
rng = np.random.default_rng(3)
centre = (lo + hi) / 2
back, hits = 0, 0
for _ in range(4000):
    d = rng.normal(size=3)
    d /= np.linalg.norm(d)
    if d[1] < -0.05:            # never from below the floor
        d[1] = -d[1]
    origin = centre + d * 2.5
    target = lo + rng.random(3) * dims
    ray = target - origin
    ray /= np.linalg.norm(ray)
    loc, nrm, idx, dist = tree.ray_cast(Vector(origin), Vector(ray), 10.0)
    if idx is None:
        continue
    hits += 1
    if np.dot(np.array(nrm), ray) > 0:
        back += 1
check("outward normals (first hits from outside are front faces)", hits and back / hits < 0.002,
      f"{back} back-facing of {hits} hits")

# ---- poster
if os.path.exists(POSTER):
    import bpy
    img = bpy.data.images.load(POSTER)
    w, h = img.size
    arr = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(arr)
    arr = arr.reshape(h, w, 4)
    a = arr[..., 3:4]
    corners = [float(arr[y, x, 3]) for y in (0, h - 1) for x in (0, w - 1)]
    check("poster 1200x1200 with transparent background", (w, h) == (1200, 1200) and max(corners) < 0.01,
          f"{w}x{h}, corner alpha {max(corners):.3f}")
    ys, xs = np.where(arr[..., 3] > 0.5)
    print(f"VALIDATE poster opaque bbox x {xs.min()}-{xs.max()} y {ys.min()}-{ys.max()} "
          f"({(xs.max() - xs.min()) / w * 100:.0f}% x {(ys.max() - ys.min()) / h * 100:.0f}%)")
    rgb = arr[..., :3] * a + (10 / 255) * (1 - a)
    out = np.concatenate([rgb, np.ones_like(a)], axis=2)
    im = bpy.data.images.new("dark", w, h, alpha=True)
    im.pixels.foreach_set(out.ravel())
    os.makedirs(os.path.join(HERE, "renders"), exist_ok=True)
    im.filepath_raw = os.path.join(HERE, "renders", "poster_on_dark.png")
    im.file_format = "PNG"
    im.save()
    print("VALIDATE poster size", os.path.getsize(POSTER), "bytes")
else:
    check("poster exists", False)

print("VALIDATE SUMMARY:", "ALL PASS" if all(ok for _, ok in RESULTS) else
      "FAILED: " + ", ".join(n for n, ok in RESULTS if not ok))
