"""逐件隔离出图（papers/part_sweep.py）：一次只让一件可见，rest vs 摆姿并排。

为什么要有（12-07）：闸门的位移是"按件求 p95"，件与件之间不共享顶点，理论上不会串；
但**视觉上到底哪块动了、这块是不是我们以为的那件**——只有把它单独拎出来看才知道。
芦花就是靠这一步发现 `hair_long_R_01` 是外套不是头发、`hand_L_01` 是髋边那团而不是手。

产物：
  <out>/p<NN>_<件名>_{rest,pose}.png      单件两态
  <out>/sheet_<k>.png                     拼图（每行 4 对，左 rest / 右 pose）
  <out>/index.json                        p<NN> → 件名 / 顶点数 / 主导骨 / p95 / R

用法：
  blender -b x.blend -P part_sweep.py -- --out shots/partsweep \
      [--pose "DEF-upper_arm.L:y:-90"] [--min-verts 50] [--res 180x240] [--pairs 4]
"""
import json
import os
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import bpy  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

import pose_util  # noqa: E402


def opt(name, default, cast=str):
    argv = _sys.argv[_sys.argv.index("--") + 1:] if "--" in _sys.argv else []
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return cast(argv[i + 1])
    return default


OUT = opt("--out", "/tmp/partsweep")
POSE = opt("--pose", "DEF-upper_arm.L:y:-90")
MINV = opt("--min-verts", 50, int)
RES = opt("--res", "180x240")
ONLY = opt("--only", "")
FROM_JSON = opt("--from-json", "")
LABEL = opt("--label", "1") != "0"
PAIRS = opt("--pairs", 4, int)
os.makedirs(OUT, exist_ok=True)
rw, rh = (int(x) for x in RES.lower().split("x"))


def _bound(ob, rig):
    return any(m.type == "ARMATURE" and m.object is rig for m in ob.modifiers)


ARM = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda x: sum(len(m.data.vertices) for m in bpy.data.objects
                            if m.type == "MESH" and _bound(m, x)))
# 全量（含小件）：隔离时要**全部**藏起来，只留目标件；只看不拍的那些才按 MINV 过滤
ALL_MESHES = [o for o in bpy.data.objects if o.type == "MESH" and _bound(o, ARM)
              and not o.name.startswith("WGT-")]
MESHES = [o for o in ALL_MESHES if len(o.data.vertices) >= MINV]
if FROM_JSON:
    # 只扫体检报过的件：把 `run.py response --out` 的 JSON 接进来，省得到 72 件里人肉找
    doc = json.load(open(FROM_JSON, encoding="utf-8"))
    # 默认只捞"错绑/袖子"这两类硬信号；`rigid` 噪声大（短骨/跨关节件 R 天生低），要它另开开关
    with_rigid = opt("--with-rigid", "0") != "0"
    hit = {r["part"] for r in doc.get("parts", [])
           if r.get("owner_off") or (with_rigid and r.get("rigid"))}
    hit |= {h["part"] for h in doc.get("class_hint", [])}
    MESHES = [o for o in MESHES if o.name in hit]
    print("FROM_JSON %d 件：%s" % (len(MESHES), ", ".join(o.name for o in MESHES)))
if ONLY:
    want = {x.strip() for x in ONLY.split(",") if x.strip()}
    MESHES = [o for o in MESHES if any(o.name.startswith(w) for w in want)]

scene = bpy.context.scene
scene.render.engine = "BLENDER_WORKBENCH"
sh = scene.display.shading
sh.light = "STUDIO"
sh.color_type = "OBJECT"
sh.show_object_outline = True
scene.render.resolution_x, scene.render.resolution_y = rw, rh
scene.render.film_transparent = False
scene.world = bpy.data.worlds.new("pw") if not scene.world else scene.world
scene.world.color = (0.94, 0.94, 0.94)

cam_data = bpy.data.cameras.new("pcam")
cam_data.type = "ORTHO"
cam = bpy.data.objects.new("pcam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam

zs = []
for o in MESHES:
    mw = o.matrix_world
    zs += [(mw @ o.data.vertices[i].co).z for i in range(0, len(o.data.vertices),
                                                       max(1, len(o.data.vertices) // 100))]
z0, z1 = min(zs), max(zs)
span = (z1 - z0) * 1.15
cam_data.ortho_scale = span
cam.location = (0, 3.0, (z0 + z1) / 2)
cam.rotation_euler = (1.5707963, 0.0, 3.14159265)


for o in MESHES:
    o.color = (0.80, 0.18, 0.18, 1.0)


def clear():
    for pb in ARM.pose.bones:
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)
    pose_util.unmute_all()


AXIS_W = {"x": Vector((1.0, 0.0, 0.0)), "y": Vector((0.0, 1.0, 0.0)),
          "z": Vector((0.0, 0.0, 1.0))}


def apply_pose():
    clear()
    for pb in ARM.pose.bones:
        pose_util.mute(pb)
    for part in POSE.split("+"):
        bone, axis, deg = [s.strip() for s in part.split(":")]
        pb = ARM.pose.bones.get(bone) or ARM.pose.bones.get("DEF-" + bone)
        if pb is None:
            print("NO_BONE", bone)
            continue
        R = Matrix.Rotation(float(deg) * 3.14159265358979 / 180.0, 3, AXIS_W[axis.lower()])
        M = pb.bone.matrix_local.to_3x3()
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (M.inverted() @ R @ M).to_euler("XYZ")
    bpy.context.view_layer.update()


def sample(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    mw = ev.matrix_world
    n = len(ev.data.vertices)
    return np.array([[*(mw @ ev.data.vertices[i].co)] for i in range(0, n, max(1, n // 120))])


def dominant_of(ob):
    gn = [vg.name for vg in ob.vertex_groups]
    dom = {}
    for v in ob.data.vertices:
        if not v.groups:
            continue
        g = max(v.groups, key=lambda g: g.weight)
        dom[gn[g.group]] = dom.get(gn[g.group], 0) + 1
    return max(dom.items(), key=lambda kv: kv[1])[0] if dom else "-"


if LABEL:
    mat = bpy.data.materials.new("lblmat")
    mat.use_nodes = True
    index = []
rest = {}
clear()
for i, o in enumerate(sorted(MESHES, key=lambda o: o.name)):
    rest[o.name] = sample(o)

POSE_BONE = POSE.split("+")[0].split(":")[0]
pb_world = ARM.pose.bones.get(POSE_BONE) or ARM.pose.bones.get("DEF-" + POSE_BONE)
bone_len = (pb_world.tail - pb_world.head).length if pb_world else 0.0
deg = float(POSE.split("+")[0].split(":")[2])
arc = 2.0 * np.sin(np.radians(abs(deg)) / 2.0) * bone_len * 1000.0

def part_bbox(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    mw = ev.matrix_world
    pts = [mw @ v.co for v in ev.data.vertices]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def frame_for(lo, hi):
    """每件按自己的包围盒取景（默认）：小件不再只剩一个点。

    rest 与 pose 用**同一个**取景（并集），否则位移会被缩放骗——这条是从 `pose_shot` 抄来的教训。
    """
    c = (lo + hi) / 2.0
    span_p = max(hi.x - lo.x, (hi.z - lo.z) * rw / rh if rh else hi.z - lo.z) * 1.35
    cam_data.ortho_scale = max(span_p, 0.05)
    cam.location = (c.x, 3.0, c.z)
    cam.rotation_euler = (1.5707963, 0.0, 3.14159265)


def label_for(i, name, extra=""):
    half_w = 0.5 * cam_data.ortho_scale * (rw / rh if rw < rh else 1.0)
    half_h = 0.5 * cam_data.ortho_scale * (rh / rw if rh < rw else 1.0)
    cu = bpy.data.curves.new(type="FONT", name="L")
    cu.body = ("p%02d %s %s" % (i, name, extra)).strip()
    cu.size = 0.055 * cam_data.ortho_scale
    ob = bpy.data.objects.new("L", cu)
    scene.collection.objects.link(ob)
    ob.parent = cam
    ob.location = (-0.95 * half_w, -0.92 * half_h, -2.0)
    ob.color = (0.10, 0.10, 0.10, 1.0)
    return ob


for i, o in enumerate(sorted(MESHES, key=lambda o: o.name)):
    tag = "p%02d_%s" % (i, o.name)
    for m in ALL_MESHES:
        m.hide_render = m is not o
    clear()
    lo0, hi0 = part_bbox(o)
    apply_pose()
    lo1, hi1 = part_bbox(o)
    lo = Vector((min(lo0[j], lo1[j]) for j in range(3)))
    hi = Vector((max(hi0[j], hi1[j]) for j in range(3)))
    now = sample(o)
    d = np.linalg.norm(now - rest[o.name], axis=1) * 1000.0
    p95 = float(np.percentile(d, 95))
    dom = dominant_of(o)
    lbl = None
    frame_for(lo, hi)
    if LABEL:
        lbl = label_for(i, o.name, "p95 %.0fmm" % p95)
    scene.render.filepath = os.path.join(OUT, tag + "_pose.png")
    bpy.ops.render.render(write_still=True)
    if lbl is not None:
        bpy.data.objects.remove(lbl, do_unlink=True)
    clear()
    if LABEL:
        lbl = label_for(i, o.name, "rest")
    scene.render.filepath = os.path.join(OUT, tag + "_rest.png")
    bpy.ops.render.render(write_still=True)
    if lbl is not None:
        bpy.data.objects.remove(lbl, do_unlink=True)
    index.append({"idx": "p%02d" % i, "part": o.name, "verts": len(o.data.vertices),
                  "dominant": dom, "p95_mm": round(p95, 1),
                  "R": round(p95 / arc, 3) if arc > 0 else 0.0,
                  "file_rest": tag + "_rest.png", "file_pose": tag + "_pose.png"})
    print("PART %-4s %-18s n=%4d dom=%-20s p95=%6.1fmm R=%.2f"
          % ("p%02d" % i, o.name, len(o.data.vertices), dom, p95,
             p95 / arc if arc > 0 else 0.0))

for m in ALL_MESHES:
    m.hide_render = False
clear()


def _load(path):
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    a = buf.reshape(h, w, 4)[::-1, :, :3].copy()
    bpy.data.images.remove(img)
    return a


def _save(arr, path):
    h, w, _ = arr.shape
    img = bpy.data.images.new("sheet", width=w, height=h, alpha=False)
    rgba = np.concatenate([arr[::-1], np.ones((h, w, 1), dtype=np.float32)], axis=2)
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


# 拼图：每行 PAIRS 对（左 rest、右 pose），每格之间留 4px 白边
pad = 4
rows = PAIRS
per_sheet = rows * PAIRS
sheets = []
for s0 in range(0, len(index), per_sheet):
    chunk = index[s0:s0 + per_sheet]
    cols = PAIRS * 2
    grid = np.ones((rows * (rh + pad) + pad, cols * (rw + pad) + pad, 3), dtype=np.float32) * 0.96
    for k, item in enumerate(chunk):
        r, c = divmod(k, PAIRS)
        a = _load(os.path.join(OUT, item["file_rest"]))
        b = _load(os.path.join(OUT, item["file_pose"]))
        y = pad + r * (rh + pad)
        x0 = pad + (2 * c) * (rw + pad)
        x1 = pad + (2 * c + 1) * (rw + pad)
        grid[y:y + rh, x0:x0 + rw] = a
        grid[y:y + rh, x1:x1 + rw] = b
    p = os.path.join(OUT, "sheet_%02d.png" % (s0 // per_sheet))
    _save(grid, p)
    sheets.append({"file": os.path.basename(p), "from": chunk[0]["idx"], "to": chunk[-1]["idx"]})
    print("SHEET", p, chunk[0]["idx"], "..", chunk[-1]["idx"])

with open(os.path.join(OUT, "index.json"), "w", encoding="utf-8") as fh:
    json.dump({"pose": POSE, "parts": index, "sheets": sheets}, fh, ensure_ascii=False, indent=1)
print("INDEX", os.path.join(OUT, "index.json"))
