"""Validate public/models/gameprop.glb (and the poster) against the game-prop specs.

Run from the repo root:  python 3d/gameprop/validate.py      (or: blender -b --factory-startup -P 3d/gameprop/validate.py)
Needs numpy; Pillow is optional (used to write renders/uv_layout.png, the UV wireframe over the atlas).
Parses the GLB directly: triangles, size, extensions (no Draco / meshopt), the single embedded atlas (format and
pixel size), materials, cameras/lights, node hierarchy, animation loop, ground/centre/front orientation, UV range,
UV utilisation, UV overlap and texel density.
"""
import json
import math
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
GLB = os.path.join(ROOT, "public", "models", "gameprop.glb")
POSTER = os.path.join(ROOT, "public", "models", "gameprop.webp")
MAX_TRIS, MAX_BYTES, MAX_TEX = 12000, 3 * 1024 * 1024, 2048

COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}

with open(GLB, "rb") as fh:
    data = fh.read()
magic, version, length = struct.unpack_from("<4sII", data, 0)
assert magic == b"glTF", "not a GLB"
chunks, off = {}, 12
while off < length:
    clen, ctype = struct.unpack_from("<I4s", data, off)
    off += 8
    chunks[ctype] = data[off:off + clen]
    off += clen
g = json.loads(chunks[b"JSON"])
BIN = chunks.get(b"BIN\x00", b"")
checks = []


def check(name, ok, detail=""):
    checks.append((name, bool(ok)))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")


def acc(i):
    a = g["accessors"][i]
    bv = g["bufferViews"][a["bufferView"]]
    dt = np.dtype(COMP[a["componentType"]])
    n = NCOMP[a["type"]]
    start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride", 0)
    if stride and stride != dt.itemsize * n:
        raw = np.frombuffer(BIN, np.uint8, count=stride * a["count"], offset=start).reshape(a["count"], stride)
        return raw[:, :dt.itemsize * n].copy().view(dt).reshape(a["count"], n)
    return np.frombuffer(BIN, dt, count=a["count"] * n, offset=start).reshape(a["count"], n)


def quat_mat(q):
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def local_mat(n):
    if "matrix" in n:
        return np.array(n["matrix"], float).reshape(4, 4).T
    m = np.eye(4)
    m[:3, :3] = quat_mat(n.get("rotation", [0, 0, 0, 1])) * np.array(n.get("scale", [1, 1, 1]))
    m[:3, 3] = n.get("translation", [0, 0, 0])
    return m


nodes = g.get("nodes", [])
parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}


def world_mat(i):
    m = local_mat(nodes[i])
    while i in parent:
        i = parent[i]
        m = local_mat(nodes[i]) @ m
    return m


# ---------------------------------------------------------------- file, extensions, scene content
size = len(data)
print("FILE", GLB, size, "bytes", f"({size / 1024 / 1024:.3f} MB)")
ext = g.get("extensionsUsed", [])
print("EXTENSIONS USED", ext)
check("size <= 3 MB", size <= MAX_BYTES, f"{size / 1024 / 1024:.3f} MB")
check("no Draco / meshopt", not any(e in ext for e in ("KHR_draco_mesh_compression", "EXT_meshopt_compression",
                                                        "KHR_meshopt_compression")))
check("no cameras", not g.get("cameras"))
check("no lights", "KHR_lights_punctual" not in ext and not any("camera" in n for n in nodes))

# ---------------------------------------------------------------- textures
imgs = g.get("images", [])
print("IMAGES", [(im.get("name"), im.get("mimeType")) for im in imgs], "TEXTURES", len(g.get("textures", [])))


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
        seg = struct.unpack(">H", b[i + 2:i + 4])[0]
        i += 2 + seg
    return None


def png_size(b):
    return struct.unpack(">II", b[16:24])


tex_dims = []
for im in imgs:
    bv = g["bufferViews"][im["bufferView"]]
    raw = BIN[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
    dims = jpeg_size(raw) if im.get("mimeType") == "image/jpeg" else png_size(raw)
    tex_dims.append(dims)
    print("  image", im.get("name"), im.get("mimeType"), dims, f"{len(raw) / 1024:.0f} KB embedded")
check("exactly one embedded texture atlas", len(imgs) == 1 and all("bufferView" in im for im in imgs))
check("atlas <= 2048 px, JPEG or PNG", all(d and max(d) <= MAX_TEX for d in tex_dims) and
      all(im.get("mimeType") in ("image/jpeg", "image/png") for im in imgs), str(tex_dims))

# ---------------------------------------------------------------- materials
for m in g.get("materials", []):
    pbr = m.get("pbrMetallicRoughness", {})
    print("MATERIAL", m.get("name"), "baseTex", pbr.get("baseColorTexture", {}).get("index"),
          "rough", pbr.get("roughnessFactor", 1.0), "metal", pbr.get("metallicFactor", 1.0),
          "emissive", m.get("emissiveFactor"), "emissiveTex", m.get("emissiveTexture", {}).get("index"),
          "doubleSided", m.get("doubleSided", False), "ext", list(m.get("extensions", {}).keys()))
mats = g.get("materials", [])
check("Principled-style PBR, rough and non-metal", all(m.get("pbrMetallicRoughness", {}).get("metallicFactor", 1.0)
                                                       <= 0.05 and m.get("pbrMetallicRoughness", {})
                                                       .get("roughnessFactor", 1.0) >= 0.7 for m in mats))

# ---------------------------------------------------------------- nodes and geometry
print("NODES")
for i, n in enumerate(nodes):
    depth, j = 0, i
    while j in parent:
        j = parent[j]
        depth += 1
    print("  " + "  " * depth + str(n.get("name")), "mesh" if "mesh" in n else "",
          "t=" + str([round(v, 3) for v in n.get("translation", [0, 0, 0])]))
tris = 0
lo, hi = np.full(3, 1e9), np.full(3, -1e9)
uv_tris, pos_tris = [], []
all_uv_ok = True
per_mesh = []
for i, n in enumerate(nodes):
    if "mesh" not in n:
        continue
    W = world_mat(i)
    mt = 0
    for prim in g["meshes"][n["mesh"]]["primitives"]:
        P = acc(prim["attributes"]["POSITION"]).astype(float)
        idx = acc(prim["indices"]).reshape(-1, 3) if "indices" in prim else np.arange(len(P)).reshape(-1, 3)
        Pw = P @ W[:3, :3].T + W[:3, 3]
        lo, hi = np.minimum(lo, Pw.min(0)), np.maximum(hi, Pw.max(0))
        t = len(idx)
        mt += t
        if "TEXCOORD_0" not in prim["attributes"]:
            all_uv_ok = False
            continue
        if "NORMAL" not in prim["attributes"]:
            print("  missing NORMAL on", n.get("name"))
        UV = acc(prim["attributes"]["TEXCOORD_0"]).astype(float)
        if UV.min() < -1e-4 or UV.max() > 1 + 1e-4:
            all_uv_ok = False
        uv_tris.append(UV[idx])
        pos_tris.append(Pw[idx])
    tris += mt
    per_mesh.append((n.get("name"), mt))
print("TRIANGLES", tris, per_mesh)
check("triangles <= 12k", tris <= MAX_TRIS, str(tris))
check("every primitive has UVs inside 0..1", all_uv_ok)
dims = hi - lo
centre = (lo + hi) / 2
print("BBOX glTF (Y up) min", np.round(lo, 4), "max", np.round(hi, 4), "dims m", np.round(dims, 3))
check("origin on the ground (min y = 0)", abs(lo[1]) < 0.002, f"min y {lo[1]:.4f}")
check("origin at the footprint centre", abs(centre[0]) < 0.002 and abs(centre[2]) < 0.002,
      f"centre x {centre[0]:.4f} z {centre[2]:.4f}")
names = [n.get("name") for n in nodes]
front_nodes = [nm for nm in ("Sign", "Lantern") if nm in names]
fz = [world_mat(names.index(nm))[2, 3] for nm in front_nodes]
check("front toward +Z (hanging sign and lantern on the +Z side)", fz and all(z > 0 for z in fz),
      str(dict(zip(front_nodes, [round(z, 3) for z in fz]))))
check("real-world scale (cart 1.5..3 m long, 1.5..2.5 m tall)", 1.5 < dims[0] < 3.0 and 1.5 < dims[1] < 2.5,
      f"{dims[0]:.2f} x {dims[1]:.2f} x {dims[2]:.2f} m")

# ---------------------------------------------------------------- UV utilisation / overlap / texel density
UVT = np.concatenate(uv_tris)
PT = np.concatenate(pos_tris)
a_uv = 0.5 * np.abs((UVT[:, 1, 0] - UVT[:, 0, 0]) * (UVT[:, 2, 1] - UVT[:, 0, 1]) -
                    (UVT[:, 2, 0] - UVT[:, 0, 0]) * (UVT[:, 1, 1] - UVT[:, 0, 1]))
a_3d = 0.5 * np.linalg.norm(np.cross(PT[:, 1] - PT[:, 0], PT[:, 2] - PT[:, 0]), axis=1)
R = 1024
hits = np.zeros((R, R), np.uint8)
for tri in UVT * R:
    x0, y0 = np.floor(tri.min(0)).astype(int)
    x1, y1 = np.ceil(tri.max(0)).astype(int)
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, R), min(y1, R)
    if x1 <= x0 or y1 <= y0:
        continue
    xs, ys = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
    (ax, ay), (bx, by), (cx, cy) = tri
    d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
    if abs(d) < 1e-12:
        continue
    l1 = ((by - cy) * (xs - cx) + (cx - bx) * (ys - cy)) / d
    l2 = ((cy - ay) * (xs - cx) + (ax - cx) * (ys - cy)) / d
    inside = (l1 >= 0) & (l2 >= 0) & (l1 + l2 <= 1)
    hits[y0:y1, x0:x1] += inside.astype(np.uint8)
covered = (hits > 0).mean()
overlap = (hits > 1).sum() / max((hits > 0).sum(), 1)
print(f"UV utilisation {100 * covered:.1f}% (rasterised {R}px), sum of island areas {100 * a_uv.sum():.1f}%, "
      f"overlapping texels {100 * overlap:.2f}%")
check("UV utilisation >= 65%", covered >= 0.65, f"{100 * covered:.1f}%")
check("no overlapping UV islands (< 0.5% texels)", overlap < 0.005, f"{100 * overlap:.2f}%")
ok3 = a_3d > 1e-7
dens = np.sqrt(a_uv[ok3] * MAX_TEX ** 2 / a_3d[ok3])
w = a_3d[ok3]
order = np.argsort(dens)
cw = np.cumsum(w[order]) / w.sum()
pct = {p: float(dens[order][np.searchsorted(cw, p / 100)]) for p in (10, 50, 90)}
print("TEXEL DENSITY px/m (area weighted) p10 %.0f  p50 %.0f  p90 %.0f  overall %.0f" %
      (pct[10], pct[50], pct[90], math.sqrt(a_uv.sum() * MAX_TEX ** 2 / a_3d.sum())))

# ---------------------------------------------------------------- animation
for an in g.get("animations", []):
    dur = max(g["accessors"][s["input"]]["max"][0] for s in an["samplers"])
    tgt = sorted({nodes[c["target"]["node"]].get("name") for c in an["channels"]})
    worst = 0.0
    for s in an["samplers"]:
        out = acc(s["output"]).astype(float)
        worst = max(worst, float(np.abs(out[0] - out[-1]).max()))
    print(f"ANIMATION {an.get('name')!r} duration {dur:.3f}s channels {len(an['channels'])} targets {tgt} "
          f"first/last key max diff {worst:.2e}")
anims = g.get("animations", [])
check("animation 'Idle' present and loops seamlessly", any(a.get("name") == "Idle" for a in anims) and
      all(np.abs(acc(s["output"])[0].astype(float) - acc(s["output"])[-1].astype(float)).max() < 1e-4
          for a in anims for s in a["samplers"]))

# ---------------------------------------------------------------- poster
if os.path.exists(POSTER):
    with open(POSTER, "rb") as fh:
        wb = fh.read()
    pw = ph = None
    alpha = False
    if wb[:4] == b"RIFF" and wb[8:12] == b"WEBP":
        c = wb[12:16]
        if c == b"VP8X":
            alpha = bool(wb[20] & 0x10)
            pw = 1 + int.from_bytes(wb[24:27], "little")
            ph = 1 + int.from_bytes(wb[27:30], "little")
        elif c == b"VP8L":
            bits = int.from_bytes(wb[21:25], "little")
            pw, ph = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
            alpha = bool((bits >> 28) & 1)
    print("POSTER", POSTER, f"{len(wb) / 1024:.0f} KB", (pw, ph), "alpha", alpha)
    check("poster 1200x1200 with transparency", (pw, ph) == (1200, 1200) and alpha)

# ---------------------------------------------------------------- optional: UV layout over the atlas
try:
    from PIL import Image, ImageDraw
    im = imgs[0]
    bv = g["bufferViews"][im["bufferView"]]
    import io
    atlas = Image.open(io.BytesIO(BIN[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]])).convert("RGB")
    S = atlas.size[0]
    dr = ImageDraw.Draw(atlas, "RGBA")
    for tri in UVT:
        pts = [(u * S, v * S) for u, v in tri]   # glTF UVs already run top-down like image rows
        dr.line(pts + [pts[0]], fill=(255, 250, 235, 110), width=1)
    os.makedirs(os.path.join(HERE, "renders"), exist_ok=True)
    atlas.save(os.path.join(HERE, "renders", "uv_layout.png"))
    print("UV LAYOUT", os.path.join(HERE, "renders", "uv_layout.png"))
except Exception as exc:   # Pillow missing (e.g. inside Blender): skip the picture
    print("UV LAYOUT skipped:", exc)

print("RESULT", "ALL PASS" if all(ok for _, ok in checks) else
      "FAILED: " + ", ".join(nm for nm, ok in checks if not ok))
if "bpy" not in sys.modules:
    sys.exit(0 if all(ok for _, ok in checks) else 1)
