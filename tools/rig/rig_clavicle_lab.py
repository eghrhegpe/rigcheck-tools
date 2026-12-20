"""锁骨角度分配实验（§二十.177）。

用法: blender -b --factory-startup <clav_w.blend> -P tools/rig/rig_clavicle_lab.py -- <out.json>

对每个锁骨角 θ（0/10/20/30°），用一维搜索找上臂角 ua*，使**手尖高度与 θ=0,ua=60 相同**，
再在同手高条件下比较：中袖刚体残差、袖根-躯干缝宽、躯干位移、最大边拉伸。
"""
import tempfile
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_index_map  # noqa: E402
from rigcheck_util import write_json  # noqa: E402

import riglib
import bpy, sys, os, json, math
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.eval import rest_world_array, vert_array  # noqa: E402  （唯一实现：core/eval.py）
from core.mesh_scan import mesh_edges  # noqa: E402
from core.geom import build_kdtree  # noqa: E402
from mathutils import Matrix, Vector, Quaternion, kdtree

argv = _argv()
out_json = argv[0] if argv else os.path.join(tempfile.gettempdir(), "clav.json")

rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
mesh = riglib.pick_biggest_mesh([o for o in bpy.data.objects if o.type == "MESH"])
me = mesh.data; Mw = mesh.matrix_world
P0 = rest_world_array(mesh)
span = P0.max(0) - P0.min(0)
up = 2; lat = 1; dep = 0
H = float(span[up]); lo = float(P0[:, up].min())

pid = np.zeros(len(P0), dtype=np.int64)
if me.attributes.get("part"):
    me.attributes["part"].data.foreach_get("value", pid)

gi = group_index_map(mesh)
def wmap(name):
    w = np.zeros(len(P0))
    if name not in gi: return w
    idx = gi[name]
    for v in me.vertices:
        for g in v.groups:
            if g.group == idx: w[v.index] = g.weight
    return w

W_UA_L, W_UA_R = wmap("DEF-upper_arm.L"), wmap("DEF-upper_arm.R")
W_CL_L, W_CL_R = wmap("DEF-clavicle.L"), wmap("DEF-clavicle.R")
W_CH = wmap("DEF-chest")
print("CLAB weights ua_L>0.5=%d clav_L>0.5=%d clav_R>0.5=%d" %
      (int((W_UA_L > .5).sum()), int((W_CL_L > .5).sum()), int((W_CL_R > .5).sum())))

# 手尖：hand 骨权重最高的一批里 lat 最外的点
hand = np.isin(pid, []) if False else (wmap("DEF-hand.L") + wmap("DEF-hand.R")) > 0.5
hand_idx = np.where(hand)[0]

# 袖根内环（中袖 d<0.10 侧）
sleeve_root = np.isin(pid, (5, 6)) & ((W_UA_L + W_UA_R) > 0)
sleeve_idx = np.where(sleeve_root)[0]

# 躯干肩带（part_0 且 |lat|<0.09，避开披到 0.17 的头发）
torso_idx = np.where((pid == 0) & (np.abs(P0[:, lat]) < 0.095))[0]

# 袖根→躯干的间隙：壳汤本来就不相接，量"最小空隙"随姿态怎么变
print("CLAB sleeve n=%d torso n=%d" % (len(sleeve_idx), len(torso_idx)))


def gap(cur):
    kd3 = build_kdtree([Vector(cur[vi]) for vi in torso_idx])
    ds = np.array([kd3.find(Vector(cur[vi]))[2] for vi in sleeve_idx]) * H * 1000
    return float(np.min(ds)), float(np.percentile(ds, 5))



def clear():
    riglib.clear_rotation(rig)


def rot_world(name, deg, axis_idx):
    pb = rig.pose.bones[name]
    R = Matrix.Rotation(math.radians(deg), 4, "XYZ"[axis_idx])
    Mr = pb.bone.matrix_local.to_3x3()
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = (Mr.inverted() @ R.to_3x3() @ Mr).to_quaternion()


def pose(clav_deg, ua_deg):
    clear()
    for sfx, sgn in ((".L", 1), (".R", -1)):
        if "DEF-clavicle" + sfx in rig.pose.bones:
            rot_world("DEF-clavicle" + sfx, clav_deg * sgn, dep)
        rot_world("DEF-upper_arm" + sfx, ua_deg * sgn, dep)
    bpy.context.view_layer.update()


def verts():
    return vert_array(mesh, world=True)           # core.eval.vert_array：唯一实现


def metrics(cur):
    tip_y = float(np.median(cur[hand_idx, up]))
    disp = np.linalg.norm(cur - P0, axis=1) * H * 1000
    torso_moved = int((disp[torso_idx] > 1.0).sum())
    # 缝宽
    gmin, gp5 = gap(cur)
    seam = dict(min=gmin, p5=gp5)
    # 中袖相对上臂刚体（含锁骨链）的残差
    res = {}
    for sfx in (".L", ".R"):
        pb = rig.pose.bones["DEF-upper_arm" + sfx]
        T = rig.matrix_world @ pb.matrix @ pb.bone.matrix_local.inverted() @ rig.matrix_world.inverted()
        sel = (pid == (6 if sfx == ".L" else 5)) if (np.isin(pid, (5, 6)).any()) else None
        idx = np.where(np.isin(pid, (5, 6)) & (np.abs(P0[:, lat]) > 0.0) &
                       (((P0[:, lat] - 0) * (1 if sfx == ".L" else -1)) > 0))[0]
        if len(idx) < 10: continue
        pred = np.array([list(T @ Vector(p))[:3] for p in P0[idx]])
        r = np.linalg.norm(cur[idx] - pred, axis=1) * H * 1000
        res[sfx] = dict(p95=round(float(np.percentile(r, 95)), 2), max=round(float(r.max()), 2))
    # 边拉伸
    E = mesh_edges(me)
    l0 = np.linalg.norm(P0[E[:, 0]] - P0[E[:, 1]], axis=1)
    l1 = np.linalg.norm(cur[E[:, 0]] - cur[E[:, 1]], axis=1)
    ok = l0 > 1e-6
    ratio = l1[ok] / l0[ok]
    return dict(tip_y=tip_y, seam=seam, torso_moved=torso_moved,
                residual=res, stretch_max=round(float(ratio.max()), 3),
                stretch_p99=round(float(np.percentile(ratio, 99)), 3))


pose(0, 60)
ref = verts()
target = float(np.median(ref[hand_idx, up]))
base = metrics(ref)
print("CLAB ref tip", round(target, 4), json.dumps(base["seam"]), base["stretch_max"])

rows = {"0/60": base}
for clav in (10, 20, 30):
    a, b = 0.0, 90.0
    for _ in range(18):
        m = (a + b) / 2
        pose(clav, m)
        y = float(np.median(verts()[hand_idx, up]))
        if y < target: a = m
        else: b = m
    ua = (a + b) / 2
    cur = verts()
    mt = metrics(cur)
    rows["%d/%.1f" % (clav, ua)] = mt
    print("CLAB split clav=%d ua=%.1f tip_err=%.1fmm gap_min=%.1f gap_p5=%.1f torso=%d res_p95=%s stretch=%s" % (
        clav, ua, (mt["tip_y"] - target) * H * 1000, mt["seam"]["min"], mt["seam"]["p5"],
        mt["torso_moved"],
        {k: v["p95"] for k, v in mt["residual"].items()}, mt["stretch_max"]))
clear()
write_json(out_json, rows, indent=1)
print("CLAB_DONE")
