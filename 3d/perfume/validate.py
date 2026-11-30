"""Validate public/models/perfume.glb and perfume.webp against the website contract.

Run: blender -b --factory-startup -P 3d/perfume/validate.py   (also re-imports the GLB and writes
     renders/poster_on_dark.png)   or plain `python 3d/perfume/validate.py` (JSON checks only).
Every check prints PASS/FAIL; the exit code is 1 if any check fails.
"""
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
GLB = os.path.join(REPO, "public", "models", "perfume.glb")
POSTER = os.path.join(REPO, "public", "models", "perfume.webp")
FAILS = []


def check(name, ok, detail=""):
    print(f"VALIDATE {'PASS' if ok else 'FAIL'} {name}" + (f": {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


with open(GLB, "rb") as fh:
    data = fh.read()
magic, version, length = struct.unpack_from("<4sII", data, 0)
clen, ctype = struct.unpack_from("<I4s", data, 12)
gl = json.loads(data[20:20 + clen])
acc = gl["accessors"]
size = os.path.getsize(GLB)
check("glb header", magic == b"glTF" and version == 2 and length == size, f"glTF {version}, {length} bytes")
check("file size <= 1.5 MB (hard limit 3 MB)", size <= 1.5 * 1024 * 1024, f"{size} bytes = {size / 1024 / 1024:.3f} MB")

# ---- triangles and bounds (glTF is Y-up, metres; meshes sit under one root without rotation/scale)
tris = 0
per_mesh = {}
for mesh in gl["meshes"]:
    t = 0
    for prim in mesh["primitives"]:
        mode = prim.get("mode", 4)
        n = acc[prim["indices"]]["count"] if "indices" in prim else acc[prim["attributes"]["POSITION"]]["count"]
        t += n // 3 if mode == 4 else 0
    per_mesh[mesh["name"]] = t
    tris += t
check("triangles <= 100k", tris <= 100_000, f"{tris} ({per_mesh})")

nodes = gl["nodes"]
parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
for i, n in enumerate(nodes):
    check(f"node '{n.get('name')}' has identity rotation/scale",
          n.get("rotation", [0, 0, 0, 1]) == [0, 0, 0, 1] and n.get("scale", [1, 1, 1]) == [1, 1, 1]
          and "matrix" not in n)


def world_t(i):
    t = [0.0, 0.0, 0.0]
    while True:
        t = [a + b for a, b in zip(t, nodes[i].get("translation", [0, 0, 0]))]
        if i not in parent:
            return t
        i = parent[i]


lo, hi = [1e9] * 3, [-1e9] * 3
label_zmax = None
for i, n in enumerate(nodes):
    if "mesh" not in n:
        continue
    off = world_t(i)
    for prim in gl["meshes"][n["mesh"]]["primitives"]:
        a = acc[prim["attributes"]["POSITION"]]
        lo = [min(x, y + o) for x, y, o in zip(lo, a["min"], off)]
        hi = [max(x, y + o) for x, y, o in zip(hi, a["max"], off)]
        if n.get("name") == "Label":
            label_zmax = a["max"][2] + off[2]
dims = [h - l for h, l in zip(hi, lo)]
print("VALIDATE bounds min", [round(v, 4) for v in lo], "max", [round(v, 4) for v in hi])
print("VALIDATE dimensions (mm) W x H x D:", [round(dims[0] * 1000, 1), round(dims[1] * 1000, 1), round(dims[2] * 1000, 1)])
check("real scale (height 130-145 mm)", 0.130 <= dims[1] <= 0.145, f"{dims[1] * 1000:.1f} mm")
check("origin at the bottom centre", abs(lo[1]) < 1e-4 and abs(lo[0] + hi[0]) < 1e-4 and abs(lo[2] + hi[2]) < 2e-4,
      f"min y {lo[1]:.5f}, x centre {(lo[0] + hi[0]) / 2:.5f}, z centre {(lo[2] + hi[2]) / 2:.5f}")
check("label faces +Z (front)", label_zmax is not None and label_zmax > 0.019, f"label front z {label_zmax}")

# ---- scene content
names = [n.get("name") for n in nodes]
print("VALIDATE nodes", names)
check("clean part names", set(names) == {"NuvarePerfume", "Glass", "Liquid", "Collar", "Cap", "Label"})
check("no cameras", "cameras" not in gl and not any("camera" in n for n in nodes))
used = gl.get("extensionsUsed", [])
print("VALIDATE extensionsUsed", used)
check("no lights", "KHR_lights_punctual" not in used)
check("no Draco / meshopt", not ({"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_meshopt_compression"} & set(used)))
check("no animations / skins", not gl.get("animations") and not gl.get("skins"))
check("Principled (metallic-roughness) materials only",
      not ({"KHR_materials_unlit", "KHR_materials_pbrSpecularGlossiness"} & set(used))
      and all("pbrMetallicRoughness" in m for m in gl["materials"]))

mats = {m["name"]: m for m in gl["materials"]}
for m in gl["materials"]:
    print("VALIDATE material", m["name"], "doubleSided", m.get("doubleSided", False), json.dumps(m.get("extensions", {})))
glass = mats.get("Glass", {}).get("extensions", {})
liq = mats.get("Perfume", {}).get("extensions", {})
check("glass: KHR_materials_transmission", glass.get("KHR_materials_transmission", {}).get("transmissionFactor", 0) > 0.9)
check("glass: KHR_materials_volume thickness", glass.get("KHR_materials_volume", {}).get("thicknessFactor", 0) > 0)
check("glass: KHR_materials_ior", "ior" in glass.get("KHR_materials_ior", {}), str(glass.get("KHR_materials_ior")))
check("liquid: transmission + volume attenuation colour",
      "KHR_materials_transmission" in liq and "attenuationColor" in liq.get("KHR_materials_volume", {}),
      str(liq.get("KHR_materials_volume")))
check("liquid: KHR_materials_ior", "ior" in liq.get("KHR_materials_ior", {}))
check("liquid: doubleSided (needed for three.js refraction)", mats.get("Perfume", {}).get("doubleSided") is True)
check("glass: single-sided", not mats.get("Glass", {}).get("doubleSided", False))
check("cap: KHR_materials_clearcoat", "KHR_materials_clearcoat" in mats.get("Cap_Black_Lacquer", {}).get("extensions", {}))
for ext in ("KHR_materials_transmission", "KHR_materials_volume", "KHR_materials_ior"):
    check(f"{ext} declared in extensionsUsed", ext in used)
def image_size(b):
    """(width, height) from PNG or JPEG bytes."""
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", b[16:24])
    i = 2
    while i < len(b) - 9:
        if b[i] != 0xFF:
            i += 1
            continue
        marker = b[i + 1]
        seg = struct.unpack(">H", b[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h
        i += 2 + seg
    return None


binary = data[20 + clen + 8:]
for im in gl.get("images", []):
    bv = gl["bufferViews"][im["bufferView"]]
    blob = binary[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
    wh = image_size(blob)
    print("VALIDATE image", im.get("name"), im.get("mimeType"), bv["byteLength"], "bytes", wh)
    check(f"texture {im.get('name')} <= 1024 px", wh is not None and max(wh) <= 1024, str(wh))

# ---- re-import in Blender + poster over the site background
try:
    import bpy  # noqa: F401
    HAVE_BPY = True
except ImportError:
    HAVE_BPY = False

if HAVE_BPY:
    import numpy as np
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=GLB)
    obs = {o.name: o for o in bpy.data.objects}
    check("re-import: all parts present", all(n in obs for n in ("Glass", "Liquid", "Collar", "Cap", "Label")),
          str(sorted(obs)))
    dims_bl = [round(v * 1000, 1) for v in obs["Glass"].dimensions]
    check("re-import: glass body 70 x 40 x 92.6 mm (Blender Z-up)", dims_bl == [70.0, 40.0, 92.6], str(dims_bl))
    if os.path.exists(POSTER):
        img = bpy.data.images.load(POSTER)
        w, h = img.size
        arr = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(arr)
        arr = arr.reshape(h, w, 4)
        a = arr[..., 3:4]
        check("poster 1200x1200", (w, h) == (1200, 1200), f"{(w, h)}")
        check("poster has a transparent background", float(a.min()) == 0.0 and float(a.max()) == 1.0,
              f"alpha {float(a.min()):.2f}..{float(a.max()):.2f}, corner {float(arr[0, 0, 3]):.2f}")
        rgb = arr[..., :3] * a + (10 / 255) * (1 - a)
        out = np.concatenate([rgb, np.ones_like(a)], axis=2)
        dark = bpy.data.images.new("dark", w, h, alpha=True)
        dark.pixels.foreach_set(out.ravel())
        os.makedirs(os.path.join(HERE, "renders"), exist_ok=True)
        dark.filepath_raw = os.path.join(HERE, "renders", "poster_on_dark.png")
        dark.file_format = "PNG"
        dark.save()
        print("VALIDATE poster on #0a0a0a ->", dark.filepath_raw)
    else:
        check("poster exists", False, POSTER)

print("VALIDATE RESULT:", "ALL PASS" if not FAILS else f"{len(FAILS)} FAILED {FAILS}")
if FAILS:
    sys.exit(1)
