"""关节装配接缝探针（§二十.169）。

回答的问题：上臂件与前臂件在弯曲/抬举后，接缝张开了多少毫米？

做法（不猜、不靠肉眼）：
  1. 按部件（`part` 顶点属性）把臂区部件挑出来，按 d 从小到大排成链条
     （中袖 → 袖管 → 袖口环 …）
  2. rest 姿势下，用 KDTree 求**相邻两件**之间距离 < 3mm 的顶点对，记为"接缝对"
     （这些对在 rest 时本来是贴合的，距离就是缝宽基线）
  3. 每个姿态下重新求这些对的间距，输出 p50 / p95 / max 与"张开 >2mm 的对数"

为什么不用顶点位移：位移大不等于裂开，相邻件同步走就没事；只有"成对距离变大"才是缝。

用法:
  blender -b --factory-startup <weighted.blend> -P tools/rig/rig_joint_probe.py -- <outdir> [--joint elbow|all]
"""
import tempfile
import bpy, sys, os, json, math
import numpy as np
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from mathutils import Matrix, Vector, kdtree
from core.eval import vert_array, rest_world_array   # 唯一实现：evaluated / rest 世界坐标
from core.geom import build_kdtree  # noqa: E402

A = _argv()
outdir = A[0] if A and not A[0].startswith("--") else os.path.join(tempfile.gettempdir(), "joint")
os.makedirs(outdir, exist_ok=True)

rig = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
obs = [x for x in bpy.data.objects if x.type == "MESH"]
mesh = max(obs, key=lambda o: len(o.data.vertices))
me = mesh.data

P0 = rest_world_array(mesh)   # 唯一实现：core.eval.rest_world_array
n = len(P0)
spans = P0.max(0) - P0.min(0)
up = int(np.argmax(spans))
rest = [i for i in range(3) if i != up]
lat = rest[int(np.argmax([spans[i] for i in rest]))]
dep = [i for i in range(3) if i not in (up, lat)][0]
H = float(spans[up])
lo = float(P0[:, up].min())
clat = (float(P0[:, lat].max()) + float(P0[:, lat].min())) / 2

att = me.attributes.get("part")
if att is None:
    print("JP ERROR no_part_attr"); sys.exit(2)
pid = np.zeros(n, dtype=np.int64)
att.data.foreach_get("value", pid)

d = np.abs(P0[:, lat] - clat) / H
v = (P0[:, up] - lo) / H

# 臂区部件（与 weight_arm --scope part 同一口径）
parts = {}
for c in np.unique(pid):
    m = pid == c
    if m.sum() < 20:
        continue
    st = dict(n=int(m.sum()), dmin=float(d[m].min()), dmax=float(d[m].max()),
              vmin=float(v[m].min()), vmax=float(v[m].max()),
              side="L" if (P0[m, lat] - clat).mean() > 0 else "R", m=m)
    if st["vmax"] < 0.60 or st["vmin"] > 0.90:
        continue
    if (st["dmax"] > 0.30 and st["vmax"] - st["vmin"] < 0.09) or \
       (st["dmax"] > 0.15 and st["n"] <= 400 and st["vmax"] - st["vmin"] < 0.07) or \
       (st["dmax"] >= 0.16 and 0.03 <= st["dmin"] < 0.10 and st["n"] > 400):
        parts[int(c)] = st
print("JP parts " + json.dumps({str(k): dict(n=s["n"], side=s["side"],
                                          d=[round(s["dmin"], 3), round(s["dmax"], 3)])
                               for k, s in parts.items()}))

# 接缝对：同侧任意两件，只要 rest 时贴合（<3mm）就算一条缝。
# 不能按 d 排序取"相邻"——袖口环会插进排序里，把真正的中袖→袖管缝挤掉（实测只剩 41 对）
TH = 10.0  # mm：中袖↔袖管 rest 最小 4.6mm、p10 7.4mm，3mm 根本抓不到肘缝
seams = {}
for a in parts:
    for b in parts:
        if a >= b or parts[a]["side"] != parts[b]["side"]:
            continue
        ia = np.nonzero(parts[a]["m"])[0]
        ib = np.nonzero(parts[b]["m"])[0]
        kd = build_kdtree([Vector(P0[vi]) for vi in ib])
        got = []
        for vi in ia:
            co, j, dist = kd.find(Vector(P0[vi]))
            if dist * 1000 <= TH:
                got.append((int(vi), int(ib[j])))
        if got:
            seams["%d-%d" % (a, b)] = got
            print("JP seam %d-%d side=%s pairs=%d" % (a, b, parts[a]["side"], len(got)))
tot = sum(len(v) for v in seams.values())
print("JP seam_total=%d groups=%d" % (tot, len(seams)))
if not tot:
    print("JP ERROR no_seam_pairs"); sys.exit(3)

def evaluate():
    return vert_array(mesh)   # 唯一实现：core.eval.vert_array


def set_rot(name, axis_idx, deg):
    pb = rig.pose.bones.get(name)
    if pb is None:
        return False
    R = Matrix.Rotation(math.radians(deg), 4, "XYZ"[axis_idx])
    Mr = pb.bone.matrix_local.to_3x3()
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = (Mr.inverted() @ R.to_3x3() @ Mr).to_quaternion()
    return True


def clear_pose():
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)


POSES = {
    "rest": [],
    "fk_up60": [("DEF-upper_arm.L", dep, 60), ("DEF-upper_arm.R", dep, -60)],
    "fk_down60": [("DEF-upper_arm.L", dep, -60), ("DEF-upper_arm.R", dep, 60)],
    "fk_elbow90": [("DEF-forearm.L", up, 90), ("DEF-forearm.R", up, -90)],
    "fk_elbow120": [("DEF-forearm.L", up, 120), ("DEF-forearm.R", up, -120)],
}

REST_GAP = {}
_clear = None
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="POSE")
for nm in ("DEF-upper_arm.L", "DEF-upper_arm.R"):
    pb = rig.pose.bones.get(nm)
    if pb:
        pb.rotation_mode = "QUATERNION"; pb.rotation_quaternion = (1, 0, 0, 0)
bpy.context.view_layer.update()
Qr = evaluate()
for k, prs in seams.items():
    a_ = np.array([q[0] for q in prs]); b_ = np.array([q[1] for q in prs])
    REST_GAP[k] = np.linalg.norm(Qr[a_] - Qr[b_], axis=1) * 1000
    print("JP baseline %-8s p50=%.2fmm" % (k, float(np.percentile(REST_GAP[k], 50))))

rows = []
for name, ops in POSES.items():
    clear_pose()
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="POSE")
    for nm, ax, dg_ in ops:
        set_rot(nm, ax, dg_)
    bpy.context.view_layer.update()
    Q = evaluate()
    allg = []
    allop = []
    per = {}
    for k, prs in seams.items():
        PA = np.array([q[0] for q in prs]); PB = np.array([q[1] for q in prs])
        g = np.linalg.norm(Q[PA] - Q[PB], axis=1) * 1000
        g0 = REST_GAP[k]
        allg.append(g)
        allop.append(g - g0)
        o_ = g - REST_GAP[k]
        per[k] = dict(open_p50=round(float(np.percentile(o_, 50)), 2),
                      open_max=round(float(o_.max()), 2), n_open_2mm=int((o_ > 2.0).sum()))
    gap = np.concatenate(allg)
    op = np.concatenate(allop)
    rows.append(dict(pose=name, open_p95=round(float(np.percentile(op, 95)), 2),
                     open_max=round(float(op.max()), 2),
                     n_open_2mm=int((op > 2.0).sum()),
                     gap_p50=round(float(np.percentile(gap, 50)), 2),
                     gap_p95=round(float(np.percentile(gap, 95)), 2),
                     gap_max=round(float(gap.max()), 2),
                     n_over_2mm=int((gap > 2.0).sum()),
                     n_over_5mm=int((gap > 5.0).sum()), per_seam=per))
    print("JP %-12s open p95=%.2f max=%.2f  >2mm:%d | gap p50=%.2f p95=%.2f" % (
        name, rows[-1]["open_p95"], rows[-1]["open_max"], rows[-1]["n_open_2mm"],
        rows[-1]["gap_p50"], rows[-1]["gap_p95"]))
    for k, st in per.items():
        print("JP   seam %-8s open50=%.2f max=%.2f >2mm:%d" % (k, st["open_p50"], st["open_max"], st["n_open_2mm"]))

    # 特写：以接缝对中点为中心取景
    if name in ("rest", "fk_elbow90", "fk_elbow120", "fk_up60"):
        kbig = max(seams, key=lambda k: len(seams[k]))
        pb_ = seams[kbig]
        mid = (P0[[q[0] for q in pb_]].mean(0) + P0[[q[1] for q in pb_]].mean(0)) / 2.0
        sc = bpy.context.scene
        sc.render.engine = "BLENDER_WORKBENCH"
        sc.display.shading.light = "STUDIO"
        sc.display.shading.color_type = "SINGLE"
        sc.display.shading.single_color = (0.80, 0.80, 0.82)
        sc.render.resolution_x = 720
        sc.render.resolution_y = 560
        cd = bpy.data.cameras.new("JP_CAM")
        cd.type = "ORTHO"
        cd.ortho_scale = H * 0.30
        cam = bpy.data.objects.new("JP_CAM", cd)
        sc.collection.objects.link(cam)
        sc.camera = cam
        axv = Vector((0, 0, 0)); axv[dep] = 1.0
        cam.location = Vector(mid) + axv * 1.5
        cam.rotation_mode = "QUATERNION"
        cam.rotation_quaternion = axv.to_track_quat("Z", "Y")
        sc.render.filepath = os.path.join(outdir, "joint_%s_front.png" % name)
        bpy.ops.render.render(write_still=True)
        # 侧视（看上下件前后错开）
        ax2 = Vector((0, 0, 0)); ax2[lat] = 1.0
        cam.location = Vector(mid) + ax2 * 1.5
        cam.rotation_quaternion = ax2.to_track_quat("Z", "Y")
        sc.render.filepath = os.path.join(outdir, "joint_%s_side.png" % name)
        bpy.ops.render.render(write_still=True)
        bpy.data.objects.remove(cam, do_unlink=True)

write_json(os.path.join(outdir, 'joint.json'), rows, indent=1)
print("JP done " + os.path.join(outdir, "joint.json"))
