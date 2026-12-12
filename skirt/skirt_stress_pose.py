"""复合姿势应力测试（对位 3dneko cloth_rig_validator 的 5 姿势，按本资产 +X 前向重写）

为什么需要它：`probe_deform` 的 660 姿态是**单骨驱动**，裙整块随 hips 刚转，边长几乎不变，
所以「撕」签名在复合动作下必然假绿；而真实动作（蹲、跨步、抬臂）的冲突只在多骨联动时出现。

穿透口径：BVH 体内射线（对齐 3dneko `_measure_pose_deformation`）——
身体顶点 → 投影到所属骨段 → 朝背离骨轴方向打射线 → 命中裙面且无外侧覆盖即算穿透。
已验证：胶囊口径在 rest / stride 上有假阳（BVH 为 0），在 deep_squat 上低估（2059→161）。

用法：
  blender -b --factory-startup <blend> -P skirt_stress_pose.py -- <outdir> [POSE=a,b] [NO_RENDER]
输出：<outdir>/stress_pose.json，每姿势 <outdir>/<pose>_{正,侧}.png
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import sys
import json
import math
import os
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

import rigcheck_util as ru  # noqa: E402
import skirt_metrics as SM  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
if not argv:
    print("用法: skirt_stress_pose.py <outdir> [POSE=a,b] [NO_RENDER]")
    sys.exit(2)
OUT = os.path.abspath(argv[0])
os.makedirs(OUT, exist_ok=True)
kv = dict(a.split("=", 1) for a in argv[1:] if "=" in a)
WANT = set(kv["POSE"].split(",")) if "POSE" in kv else None
RENDER = "NO_RENDER" not in argv

# ── 场景对象与权重掩码 ────────────────────────────────────────────────
MESHES = [o for o in bpy.data.objects if o.type == "MESH"]
obj = max(MESHES, key=lambda o: len(o.data.vertices))
arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"], key=lambda a: len(a.data.bones))
for pb in arm.pose.bones:
    pb.rotation_mode = "XYZ"

me = obj.data
VG = {vg.name: vg.index for vg in obj.vertex_groups}
SKG = {i for n, i in VG.items() if n.startswith("SKIRT-")}
LEGG = {i for n, i in VG.items() if n.startswith(("DEF-thigh", "DEF-shin", "DEF-foot"))}
NV = len(me.vertices)
W_sk = np.zeros(NV)
W_leg = np.zeros(NV)
for v in me.vertices:
    for g in v.groups:
        if g.group in SKG:
            W_sk[v.index] += g.weight
        elif g.group in LEGG:
            W_leg[v.index] += g.weight
SK_MASK = W_sk > 0.5
LEG_IDS = [i for i in range(NV) if W_leg[i] > 0.5]
SK_FACES = [[int(i) for i in p.vertices] for p in me.polygons if all(SK_MASK[i] for i in p.vertices)]
E = np.array([tuple(e.vertices) for e in me.edges], dtype=np.int64)
E = E[SK_MASK[E[:, 0]] & SK_MASK[E[:, 1]]]
MW = obj.matrix_world.copy()

# ── 世界轴姿势原语（本资产 前=+X 上=+Z）──────────────────────────────
def rot_w(name, ax, deg):
    pb = arm.pose.bones.get(name)
    if pb is None:
        return
    M = arm.matrix_world @ pb.matrix
    h = M.translation.copy()
    M2 = (Matrix.Translation(h) @ Matrix.Rotation(math.radians(deg), 4, ax)
          @ Matrix.Translation(-h) @ M)
    pb.matrix = arm.matrix_world.inverted() @ M2
    bpy.context.view_layer.update()


def shift_w(name, d):
    pb = arm.pose.bones.get(name)
    if pb is None:
        return
    M = arm.matrix_world @ pb.matrix
    M.translation += Vector(d)
    pb.matrix = arm.matrix_world.inverted() @ M
    bpy.context.view_layer.update()


def reset_pose():
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()


# 姿势表：抬臂绕 X（T-pose 手臂沿 ±Y）、屈髋绕 Y（大腿沿 −Z，−Y 正转=前抬）、扭转绕 Z
POSES = {
    "rest": [],
    "arms_up": [("chest", "Y", 6), ("DEF-upper_arm.L", "X", 78), ("DEF-upper_arm.R", "X", -78),
                ("DEF-forearm.L", "Z", -32), ("DEF-forearm.R", "Z", 32)],
    "torso_twist": [("DEF-spine", "Z", 16), ("DEF-chest", "Z", 20), ("DEF-neck", "Z", 15),
                    ("DEF-upper_arm.L", "Z", 24), ("DEF-upper_arm.R", "Z", 22)],
    "deep_squat": [("__drop__",), ("DEF-hips", "Y", 10), ("DEF-spine", "Y", 12),
                   ("DEF-thigh.L", "Y", -74), ("DEF-thigh.R", "Y", -74),
                   ("DEF-shin.L", "Y", 92), ("DEF-shin.R", "Y", 92),
                   ("DEF-upper_arm.L", "Z", -38), ("DEF-upper_arm.R", "Z", 38)],
    "stride": [("DEF-hips", "Z", 8), ("DEF-chest", "Z", -10),
               ("DEF-thigh.L", "Y", -36), ("DEF-thigh.R", "Y", 28),
               ("DEF-shin.L", "Y", 18), ("DEF-shin.R", "Y", 24),
               ("DEF-upper_arm.L", "Z", 22), ("DEF-upper_arm.R", "Z", 24)],
    "skirt_45": [("SKIRT-ROOT", "X", 45)],
}

SEGS = ["DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R", "DEF-foot.L", "DEF-foot.R"]


def eval_world():
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    m = ev.to_mesh()
    V = [MW @ v.co for v in m.vertices]
    ev.to_mesh_clear()
    return V


def proj_seg(p, a, b):
    ab = b - a
    t = max(0.0, min(1.0, (p - a).dot(ab) / max(ab.length_squared, 1e-12)))
    return a + ab * t


def pen_bvh(V):
    """身体(腿)顶点 -> 朝外射线 -> 裙面在内侧才算穿透。返回 (点数, 最深mm, 分区计数)。"""
    bvh = BVHTree.FromPolygons([tuple(v) for v in V], SK_FACES, all_triangles=False)
    mwa = arm.matrix_world
    segs = [(mwa @ arm.pose.bones[b].head, mwa @ arm.pose.bones[b].tail) for b in SEGS]
    n_pen, p_max, zones = 0, 0.0, {}
    for i in LEG_IDS:
        pw = V[i]
        dmin, seg, axp = 1e9, None, None
        for j, (a, b) in enumerate(segs):
            q = proj_seg(pw, a, b)
            d = (pw - q).length
            if d < dmin:
                dmin, seg, axp = d, j, q
        if dmin < 0.004:
            continue
        dirv = (pw - axp) / dmin
        ts, o, remain = [], axp, dmin + 0.06
        for _ in range(6):
            loc, _n, _i, _d = bvh.ray_cast(o, dirv, remain)
            if loc is None:
                break
            t = (loc - axp).length
            ts.append(t)
            o = loc + dirv * 2e-5
            remain = dmin + 0.06 - t
            if remain <= 0:
                break
        inner = [t for t in ts if t < dmin - 0.0015]   # 不设下界：30mm 窗会截断深穿（实测饱和于 60mm）
        outer = [t for t in ts if t >= dmin - 0.001]
        if inner and not outer:
            n_pen += 1
            pen = (dmin - min(inner)) * 1000.0   # 多层命中取最深（最坏值）；校准台 bench 9/9
            p_max = max(p_max, pen)
            zones[SEGS[seg]] = zones.get(SEGS[seg], 0) + 1
    return n_pen, p_max, zones


# ── 相机（本资产正面朝 +X）───────────────────────────────────────────
def setup_cam():
    cam_d = bpy.data.cameras.new("SP_CAM")
    cam = bpy.data.objects.new("SP_CAM", cam_d)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    cam_d.lens = 60
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x, sc.render.resolution_y = 640, 900
    sc.render.film_transparent = False
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "MATERIAL"
    sc.display.shading.background_type = "VIEWPORT"
    sc.display.shading.background_color = (0.06, 0.06, 0.07)
    return cam


def shoot(cam, tag, view):
    pos = {"正": (2.4, 0, 0.50), "侧": (0, 2.4, 0.50)}[view]
    cam.location = pos
    d = Vector((0, 0, 0.50)) - Vector(pos)
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.render.filepath = os.path.join(OUT, f"{tag}_{view}.png")
    bpy.ops.render.render(write_still=True)


# ── 主循环 ───────────────────────────────────────────────────────────
reset_pose()
V0 = eval_world()
L0 = np.linalg.norm(np.array(V0)[E[:, 0]] - np.array(V0)[E[:, 1]], axis=1)
GATE = round(ru.gate_mm(max(v.z for v in V0) - min(v.z for v in V0)), 2)  # 单源 rigcheck_util
cam = setup_cam() if RENDER else None

rows = {}
for name, ops in POSES.items():
    if WANT and name not in WANT:
        continue
    reset_pose()
    for op in ops:
        if op[0] == "__drop__":
            shift_w("DEF-hips", (0, 0, -0.22))
        else:
            rot_w(*op)
    V = eval_world()
    Va = np.array(V)
    ad = np.abs(SM.edge_delta_mm(np.array(V0), Va, E)[0])
    n_pen, p_max, zones = pen_bvh(V)
    rows[name] = {
        "edge_max_mm": round(float(ad.max()), 2),
        "edge_over_gate": int((ad > GATE).sum()),
        "pen_points": int(n_pen),
        "pen_max_mm": round(p_max, 1),
        "pen_zones": zones,
        "disp_max_mm": round(float(np.linalg.norm(Va - np.array(V0), axis=1).max() * 1000), 1),
    }
    if RENDER:
        shoot(cam, name, "正")
        shoot(cam, name, "侧")
    print("POSE", name, json.dumps(rows[name], ensure_ascii=False))

reset_pose()
res = {"gate_mm": GATE, "n_skirt_edges": int(len(E)), "n_leg_verts": len(LEG_IDS), "poses": rows}
with open(os.path.join(OUT, "stress_pose.json"), "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print("RESULT", json.dumps(res, ensure_ascii=False))
