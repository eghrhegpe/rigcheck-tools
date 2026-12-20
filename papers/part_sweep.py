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
import tempfile

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json
import os
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))

import bpy  # noqa: E402
from core.eval import sample_world as sample  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Vector  # noqa: E402

from core import shotlib as S  # noqa: E402
from tools.weight import weight_util as W    # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402


def opt(name, default, cast=str):
    v = OPT.get(name.strip("-"))
    if v is None or v == "":
        return default
    try:
        return cast(v)
    except (TypeError, ValueError):
        return default


OPT = parse_kv_argv()


OUT = opt("--out", os.path.join(tempfile.gettempdir(), "partsweep"))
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
    doc = read_json(FROM_JSON)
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

scene = S.setup_workbench(bpy.context.scene, res=(rw, rh), bg=0.94)
cam, cam_data, _ = S.ortho(scene, "pcam")

# 初始机位只作兜底：每件渲前都会被 frame_for 按自己的包围盒重定
_lo, _hi = S.bbox(MESHES, per_obj=100)
S.fit(cam, cam_data, _lo, _hi, view="front", mult=1.15, res=(rw, rh), mode="z")


for o in MESHES:
    o.color = (0.80, 0.18, 0.18, 1.0)


def clear():
    S.clear_basis(ARM)
    S.unmute_all(ARM)




def apply_pose():
    clear()
    S.mute_all(ARM)
    for part in POSE.split("+"):
        bone, axis, deg = [x.strip() for x in part.split(":")]
        if not S.twist_world(ARM, bone, axis, float(deg)):
            print("NO_BONE", bone)
def dominant_of(ob):
    """件级主导骨：被最多顶点当成主导的那根（唯一实现在 weight_util.dominant_name）。"""
    return W.dominant_name([vg.name for vg in ob.vertex_groups], ob.data.vertices)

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
    """每件按自己的包围盒取景：小件不再只剩一个点。

    rest 与 pose 传**并集**包围盒，否则位移会被缩放骗（shotlib.fit 的坑 3）。
    """
    S.fit(cam, cam_data, lo, hi, view="front", mult=1.35, res=(rw, rh), mode="auto")


def label_for(i, name, extra=""):
    return S.label_camera(scene, cam, ("p%02d %s %s" % (i, name, extra)).strip(),
                          cam_data.ortho_scale, (rw, rh))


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


# 拼图交给 shotlib（每行 PAIRS 对：左 rest、右 pose）
pad = 4
per_sheet = PAIRS * PAIRS
sheets = []
for s0 in range(0, len(index), per_sheet):
    chunk = index[s0:s0 + per_sheet]
    paths = []
    for item in chunk:
        paths += [os.path.join(OUT, item["file_rest"]), os.path.join(OUT, item["file_pose"])]
    p = os.path.join(OUT, "sheet_%02d.png" % (s0 // per_sheet))
    S.montage(paths, PAIRS * 2, p, pad=pad)
    sheets.append({"file": os.path.basename(p), "from": chunk[0]["idx"], "to": chunk[-1]["idx"]})
    print("SHEET", p, chunk[0]["idx"], "..", chunk[-1]["idx"])
    S.stamp(OUT, paths + [p], "part_sweep", 3, blend=bpy.data.filepath, cam=cam,
            view="front", pose=POSE, res=(rw, rh),
            extra={"pairs": PAIRS, "min_verts": MINV, "only": ONLY})

with open(os.path.join(OUT, "index.json"), "w", encoding="utf-8") as fh:
    json.dump({"pose": POSE, "parts": index, "sheets": sheets}, fh, ensure_ascii=False, indent=1)
print("INDEX", os.path.join(OUT, "index.json"))
