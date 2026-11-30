"""Validate public/models/headphones.glb against the web contract.

Run: blender -b --factory-startup -P 3d/headphones/validate.py   (renders nothing)
Parses the GLB JSON directly (triangles, bounds, materials, extensions, images, animation, variants, byte
budget per mesh) and re-imports it into an empty scene to check the bounding box, the origin and that the
front faces +Z. Writes renders/poster_on_dark.png (poster alpha-composited over the site's #0a0a0a).
"""
import json
import os
import struct

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
GLB = os.path.join(REPO, "public", "models", "headphones.glb")
POSTER = os.path.join(REPO, "public", "models", "headphones.webp")
LIMITS = dict(bytes_ideal=1.5 * 1024 * 1024, bytes_max=3 * 1024 * 1024, tris_max=100_000)

with open(GLB, "rb") as fh:
    data = fh.read()
magic, version, length = struct.unpack_from("<4sII", data, 0)
clen, _ = struct.unpack_from("<I4s", data, 12)
gl = json.loads(data[20:20 + clen])
acc, views = gl["accessors"], gl["bufferViews"]
ok = True


def check(cond, msg):
    global ok
    print(("  OK   " if cond else "  FAIL ") + msg)
    ok = ok and cond


def acc_bytes(i):
    return views[acc[i]["bufferView"]]["byteLength"] if "bufferView" in acc[i] else 0


size = os.path.getsize(GLB)
print(f"VALIDATE file {GLB}\n  {size} bytes ({size / 1024 / 1024:.3f} MB), glTF {version}, magic {magic}")
tris, per = 0, []
for m in gl["meshes"]:
    t = sum((acc[p["indices"]]["count"] if "indices" in p else acc[p["attributes"]["POSITION"]]["count"]) // 3
            for p in m["primitives"])
    b = sum(acc_bytes(p["indices"]) + sum(acc_bytes(a) for a in p["attributes"].values()) for p in m["primitives"])
    tris += t
    per.append((t, b, m["name"]))
img_bytes = sum(views[im["bufferView"]]["byteLength"] for im in gl.get("images", []) if "bufferView" in im)
anim_bytes = sum(acc_bytes(s["input"]) + acc_bytes(s["output"]) for a in gl.get("animations", []) for s in a["samplers"])
print("VALIDATE triangles", tris)
print("VALIDATE per mesh (tris, bytes):")
for t, b, n in sorted(per, reverse=True):
    print(f"    {n:16s} {t:7d} tris {b / 1024:8.1f} KB")
print(f"VALIDATE byte budget: meshes {sum(b for _, b, _ in per) / 1024:.0f} KB, images {img_bytes / 1024:.0f} KB, "
      f"animation {anim_bytes / 1024:.0f} KB")
for im in gl.get("images", []):
    print("VALIDATE image", im.get("name"), im.get("mimeType"), views[im["bufferView"]]["byteLength"], "bytes")
ext = gl.get("extensionsUsed", [])
print("VALIDATE extensions", ext)
print("VALIDATE materials", len(gl.get("materials", [])), [m["name"] for m in gl.get("materials", [])])
variants = gl.get("extensions", {}).get("KHR_materials_variants", {}).get("variants", [])
print("VALIDATE variants", [v["name"] for v in variants])
mapped = sum(1 for m in gl["meshes"] for p in m["primitives"] if "KHR_materials_variants" in p.get("extensions", {}))
print("VALIDATE primitives with variant mappings", mapped)
for an in gl.get("animations", []):
    dur = max(acc[s["input"]]["max"][0] for s in an["samplers"])
    print(f"VALIDATE animation {an['name']!r} {dur:.3f}s channels {len(an['channels'])}")
names = [n.get("name") for n in gl["nodes"]]
print("VALIDATE nodes", names)
lo = [1e9] * 3
hi = [-1e9] * 3

print("CHECKS")
check(size <= LIMITS["bytes_max"], f"size <= 3 MB ({size / 1024 / 1024:.2f} MB)")
check(size <= LIMITS["bytes_ideal"], f"size <= 1.5 MB ideal ({size / 1024 / 1024:.2f} MB)")
check(tris <= LIMITS["tris_max"], f"triangles <= 100k ({tris})")
check(not any(e in ext for e in ("KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_meshopt_compression")),
      "no Draco / meshopt")
check(not gl.get("cameras") and not any("KHR_lights_punctual" in e for e in ext), "no cameras or lights")
check(len(variants) == 3, "three colorway variants")
check(any(a["name"] == "Explode" for a in gl.get("animations", [])), "Explode animation present")

# ---- re-import: bbox, origin, facing
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=GLB)
dg = bpy.context.evaluated_depsgraph_get()
lo = [1e9] * 3
hi = [-1e9] * 3
t2 = 0
for ob in bpy.context.scene.objects:
    if ob.type != "MESH":
        continue
    me = ob.evaluated_get(dg).to_mesh()
    me.calc_loop_triangles()
    t2 += len(me.loop_triangles)
    for v in me.vertices:
        w = ob.matrix_world @ v.co
        for i in range(3):
            lo[i] = min(lo[i], w[i])
            hi[i] = max(hi[i], w[i])
    ob.evaluated_get(dg).to_mesh_clear()
dims = [h - l for h, l in zip(hi, lo)]
print("VALIDATE re-imported triangles", t2)
print("VALIDATE bbox (Blender Z-up after import) min", [round(v, 4) for v in lo], "max", [round(v, 4) for v in hi])
print("VALIDATE dimensions mm (W x D x H)", [round(d * 1000, 1) for d in dims])
check(abs(lo[2]) < 1e-4, f"origin at the bottom (min z = {lo[2]:.5f} m)")
check(abs((lo[0] + hi[0]) / 2) < 1e-3 and abs((lo[1] + hi[1]) / 2) < 1e-3, "origin centred in x / y")
check(0.15 < dims[2] < 0.25 and 0.15 < dims[0] < 0.25, "real-world scale in metres")
for im in bpy.data.images:
    if im.size[0]:
        check(max(im.size) <= 1024, f"image {im.name} {tuple(im.size)} <= 1024 px")
# the dot (front-up offset) must sit on the -Y side in Blender = +Z in glTF, i.e. the front
dot = bpy.data.objects.get("Dot_L")
if dot:
    me = dot.evaluated_get(dg).to_mesh()
    cy = sum((dot.matrix_world @ v.co).y for v in me.vertices) / len(me.vertices)
    dot.evaluated_get(dg).to_mesh_clear()
    check(cy < 0, f"dot offset toward the front (Blender y {cy * 1000:.1f} mm < 0 -> glTF +Z)")
print("ACTIONS", [(a.name, tuple(a.frame_range)) for a in bpy.data.actions])

# ---- poster over the site background
if os.path.exists(POSTER):
    import numpy as np
    img = bpy.data.images.load(POSTER)
    w, h = img.size
    arr = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(arr)
    arr = arr.reshape(h, w, 4)
    a = arr[..., 3:4]
    rgb = arr[..., :3] * a + (10 / 255) * (1 - a)
    out = np.concatenate([rgb, np.ones_like(a)], axis=2)
    ys, xs = np.nonzero(a[..., 0] > 0.02)
    print("VALIDATE poster", (w, h), "alpha range", round(float(a.min()), 3), round(float(a.max()), 3),
          "subject bbox px", (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())) if len(xs) else None)
    check((w, h) == (1200, 1200), "poster 1200x1200")
    check(float(a.min()) == 0.0, "poster background transparent")
    im = bpy.data.images.new("dark", w, h, alpha=True)
    im.pixels.foreach_set(out.ravel())
    os.makedirs(os.path.join(HERE, "renders"), exist_ok=True)
    im.filepath_raw = os.path.join(HERE, "renders", "poster_on_dark.png")
    im.file_format = "PNG"
    im.save()
print("VALIDATE RESULT:", "PASS" if ok else "CHECK FAILURES ABOVE")
