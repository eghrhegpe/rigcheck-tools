"""anim_matrix.py — 动作测试矩阵执行器：把 anim/test_matrix.json 的声明跑成可复算的表。

为什么是"矩阵"不是"姿态列表"：每一档都登记了**驱动哪根骨、哪个自由度、多少度、坏在哪一对表面之间**，
跑完能得到 DOF × 部件的覆盖表；漏测的自由度是可见的，不是靠回忆。

口径（全部与既有 gate 一致）
  拉伸   edge 比 ≥1.5mm 的边（亚毫米边已知是噪声，单独不计），报 max / p99 / >2 的条数
  塌陷   三角形面积比 posed/rest 的 min 与 p1（1.0 不变，0 = 压成零面积）
  接触   两簇顶点之间的最近距离（mm），不是符号距离：负值不可得，所以 < 阈值记 CONTACT
  轴     每档带 expect（主轴末端世界位移方向），dot < 0.5 记 AXIS_MISMATCH 并拒绝当作有效读数

用法
  blender -b --factory-startup <rig.blend> -P anim_matrix.py -- <spec.json> <out.json> [--render DIR] [--only ID,ID]
"""
from __future__ import annotations

import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
from rigcheck_util import write_json, read_json  # noqa: E402
from mathutils import Matrix, Vector
from mathutils.kdtree import KDTree
from core.eval import vert_array, rest_world_array   # 唯一实现：evaluated / rest 世界坐标
import limits as LIM

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
spec_path, out_path = argv[0], argv[1]
render_dir = None
only = None
if "--render" in argv:
    render_dir = argv[argv.index("--render") + 1]
if "--only" in argv:
    only = set(argv[argv.index("--only") + 1].split(","))

spec = read_json(spec_path)
META = spec.get("_meta", {})
G = META.get("thresholds_global", {})
MIN_EDGE = float(G.get("min_edge_mm", 1.5)) / 1000.0

arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
mesh_ob = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 1000][0]
me = mesh_ob.data

# ---------- 顶点簇 ----------
groups = {g.index: g.name for g in mesh_ob.vertex_groups}
part_attr = me.attributes.get("part")
parts = np.array([part_attr.data[i].value for i in range(len(me.vertices))]) if part_attr else np.full(len(me.vertices), -1)

dom = []
for v in me.vertices:
    best, bw = None, -1.0
    for g in v.groups:
        if g.weight > bw:
            bw, best = g.weight, groups.get(g.group)
    dom.append(best)

TORSO = {"DEF-spine", "DEF-chest", "DEF-hips", "DEF-neck"}
SKIRT_PARTS = {4, 7}
clusters: dict[str, np.ndarray] = {}
for side in ("L", "R"):
    clusters[f"arm{side}"] = np.array([i for i, d in enumerate(dom) if d in
                                       (f"DEF-upper_arm.{side}", f"DEF-forearm.{side}", f"DEF-hand.{side}", f"DEF-clavicle.{side}")])
    clusters[f"forearm{side}"] = np.array([i for i, d in enumerate(dom) if d in (f"DEF-forearm.{side}", f"DEF-hand.{side}")])
    clusters[f"leg{side}"] = np.array([i for i, d in enumerate(dom) if d in
                                       (f"DEF-thigh.{side}", f"DEF-shin.{side}", f"DEF-foot.{side}")])
clusters["torso"] = np.array([i for i, d in enumerate(dom) if d in TORSO and parts[i] not in SKIRT_PARTS])
clusters["head"] = np.array([i for i, d in enumerate(dom) if d == "Head"])
clusters["skirt"] = np.array([i for i in range(len(dom)) if parts[i] in SKIRT_PARTS])

print("AM clusters " + " ".join(f"{k}={len(v)}" for k, v in clusters.items()))

verts_np = np.array([v.co[:] for v in me.vertices], dtype=np.float64)
edges = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges], dtype=np.int64)
L0 = np.linalg.norm(verts_np[edges[:, 0]] - verts_np[edges[:, 1]], axis=1)
keep_edge = L0 >= MIN_EDGE
E, L0k = edges[keep_edge], L0[keep_edge]

me.calc_loop_triangles()
tris = np.array([[t.vertices[0], t.vertices[1], t.vertices[2]] for t in me.loop_triangles], dtype=np.int64)


def tri_area(P, T):
    a = P[T[:, 0]]
    b = P[T[:, 1]]
    c = P[T[:, 2]]
    return 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)


A0 = tri_area(verts_np, tris)
keep_tri = A0 > 1e-9
T, A0 = tris[keep_tri], A0[keep_tri]
print(f"AM geometry edges={len(E)} tris={len(T)} (skip sub-{MIN_EDGE*1000:.1f}mm edges: {int((~keep_edge).sum())})")

# ---------- 姿态工具 ----------
def clear_pose():
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)


RTOT: dict[str, Matrix] = {}


def rot_world(bone, axis, deg):
    """按世界轴转，**叠加**（同骨多 op 时按调用顺序复合）。同时登记 Rtot 供轴校验复算。"""
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return False
    pb.rotation_mode = "QUATERNION"
    R = Matrix.Rotation(math.radians(deg), 3, axis)
    Mr = pb.bone.matrix_local.to_3x3()
    RTOT[bone] = R @ RTOT.get(bone, Matrix.Identity(3))
    local = (Mr.inverted() @ R @ Mr).to_quaternion()
    pb.rotation_quaternion = local @ pb.rotation_quaternion
    return True


def expected_dir(bone_name):
    """沿父链把各骨的 Rtot 依次作用到 rest 方向上——验证的是世界轴复合本身对不对。"""
    pb = arm.pose.bones.get(bone_name)
    if pb is None:
        return None
    chain = []
    cur = pb.bone
    while cur:
        chain.append(cur.name)
        cur = cur.parent
    R = Matrix.Identity(3)
    for nm in reversed(chain):
        R = RTOT.get(nm, Matrix.Identity(3)) @ R
    d = (pb.bone.tail_local - pb.bone.head_local).normalized()
    return R @ d


def eval_positions():
    return vert_array(mesh_ob)   # 唯一实现：core.eval.vert_array（evaluated 世界坐标 float64）


def kd(P, idx):
    k = KDTree(len(idx))
    for n, i in enumerate(idx):
        k.insert(P[i], n)
    k.balance()
    return k


def pair_min(P, a, b):
    if len(a) == 0 or len(b) == 0:
        return float("nan")
    kb = kd(P, b)
    best = min(kb.find(P[i])[2] for i in a)
    return best * 1000.0


if render_dir:
    os.makedirs(render_dir, exist_ok=True)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "SINGLE"
    sc.display.shading.single_color = (0.78, 0.78, 0.78)
    sc.render.resolution_x, sc.render.resolution_y = 360, 700
    cd = bpy.data.cameras.new("am")
    cd.type = "ORTHO"
    cd.ortho_scale = 1.15
    cam = bpy.data.objects.new("am", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    tgt = Vector((0.0, 0.0, 0.5))
    loc = Vector((2.2, -2.2, 0.62))
    cam.location = loc
    cam.rotation_euler = (tgt - loc).to_track_quat("-Z", "Y").to_euler()

results = []
for t in spec["tests"]:
    if only and t["id"] not in only:
        continue
    clear_pose()
    RTOT.clear()
    missing = []
    for bone, ax, deg in t["ops"]:
        if not rot_world(bone, ax, deg):
            missing.append(bone)
    bpy.context.view_layer.update()
    if missing:
        results.append({"id": t["id"], "verdict": "ERROR", "missing_bones": sorted(set(missing))})
        print(f"AM {t['id']:22s} ERROR missing {sorted(set(missing))}")
        continue

    # 轴校验：主轴骨末端世界位移方向
    exp = t.get("expect") or {}
    axis_dot = None
    tip_disp = None
    if exp.get("bone"):
        pb = arm.pose.bones.get(exp["bone"])
        if pb:
            head_now = arm.matrix_world @ pb.head
            tail_now = arm.matrix_world @ pb.tail
            head_rest = arm.matrix_world @ pb.bone.head_local
            tail_rest = arm.matrix_world @ pb.bone.tail_local
            d_now = (tail_now - head_now).normalized()
            d_exp = expected_dir(exp["bone"])
            axis_dot = float(d_now.dot(d_exp)) if d_exp is not None else None
            tip_disp = [round(v, 3) for v in (tail_now - tail_rest)]

    P = eval_positions()
    l1 = np.linalg.norm(P[E[:, 0]] - P[E[:, 1]], axis=1)
    ratio = l1 / L0k
    A1 = tri_area(P, T)
    aratio = A1 / A0

    pairs = {}
    warn_pairs = []
    for a, b in t.get("pairs", []):
        d = pair_min(P, clusters.get(a, np.array([])), clusters.get(b, np.array([])))
        pairs[f"{a}-{b}"] = round(d, 2)
        if d == d and d < 1.0:
            warn_pairs.append(f"{a}-{b}")

    j = t.get("judge", {})
    smax_th = float(j.get("stretch_max", G.get("stretch_max", 2.0)))
    sp99_th = float(j.get("stretch_p99", G.get("stretch_p99", 1.2)))
    cmin_th = float(j.get("collapse_min", G.get("collapse_min", 0.2)))

    smax = float(ratio.max())
    sp99 = float(np.percentile(ratio, 99))
    cmin = float(aratio.min())
    cp1 = float(np.percentile(aratio, 1))
    n2 = int((ratio > 2.0).sum())

    if os.environ.get("AN_DUMP"):
        gi_ = {g.index: g.name for g in mesh_ob.vertex_groups}
        for ei in np.argsort(-ratio)[:4]:
            a_, b_ = int(E[ei, 0]), int(E[ei, 1])
            wa = sorted(((gi_.get(g.group, "?"), round(g.weight, 2)) for g in me.vertices[a_].groups), key=lambda x: -x[1])[:3]
            wb = sorted(((gi_.get(g.group, "?"), round(g.weight, 2)) for g in me.vertices[b_].groups), key=lambda x: -x[1])[:3]
            print("ANEDGE r=%.2f L0=%.2fmm v%d%s%s v%d%s%s" % (
                ratio[ei], L0k[ei] * 1000, a_, tuple(np.round(verts_np[a_], 3)), wa,
                b_, tuple(np.round(verts_np[b_], 3)), wb))
        coll = aratio < 0.2
        if coll.any():
            cz = np.array([0.5 * (verts_np[T[i, 0]][2] + verts_np[T[i, 2]][2]) for i in np.where(coll)[0]])
            print("ANCOLL tris<%0.2f = %d / %d, z=[%.3f, %.3f]" % (0.2, int(coll.sum()), len(aratio), cz.min(), cz.max()))

    verdict = "OK"
    reasons = []
    if axis_dot is not None and axis_dot < 0.98:
        verdict = "AXIS_MISMATCH"
        reasons.append(f"axis_dot={axis_dot:.2f}")
    if smax > smax_th:
        reasons.append(f"stretch_max {smax:.2f}>{smax_th}")
        verdict = "FAIL" if verdict == "OK" else verdict
    if sp99 > sp99_th:
        reasons.append(f"stretch_p99 {sp99:.2f}>{sp99_th}")
        verdict = "WARN" if verdict == "OK" else verdict
    if cmin < cmin_th:
        reasons.append(f"collapse {cmin:.2f}<{cmin_th}")
        verdict = "FAIL" if verdict == "OK" else verdict
    # 反关节自检：膝必须落在髋-踝连线的前侧（rest 基线约 -8mm，留 17mm 余量）。
    # 这一项与拉伸/塌陷完全正交——把膝盖往后折，所有几何指标都可能正常，只有方向不对。
    knob = {}
    for _s in "LR":
        _h = arm.pose.bones.get(f"DEF-thigh.{_s}")
        _k = arm.pose.bones.get(f"DEF-shin.{_s}")
        _a = arm.pose.bones.get(f"DEF-foot.{_s}")
        if _h and _k and _a:
            _hh = np.array((arm.matrix_world @ _h.head)[:])
            _kk = np.array((arm.matrix_world @ _k.head)[:])
            _aa = np.array((arm.matrix_world @ _a.head)[:])
            knob[_s] = float((_kk - 0.5 * (_hh + _aa))[0])
    if knob and LIM.over("anim_matrix", "knee_behind_m", min(knob.values())):
        verdict = "FAIL" if verdict in ("OK", "WARN") else verdict
        reasons.append("KNEE_BEHIND " + ",".join(f"{k}={v*1000:+.0f}mm" for k, v in knob.items()))

    if warn_pairs and verdict == "OK":
        verdict = "WARN"
        reasons.append("contact " + ",".join(warn_pairs))

    row = {"id": t["id"], "grp": t["grp"], "why": t["why"],
           "stretch_max": round(smax, 2), "stretch_p99": round(sp99, 3),
           "edges_gt2": n2, "collapse_min": round(cmin, 3), "collapse_p1": round(cp1, 3),
           "pairs": pairs, "tip_disp": tip_disp,
           "axis_dot": None if axis_dot is None else round(axis_dot, 3),
           "knee_fwd_mm": {k: round(v * 1000, 1) for k, v in knob.items()},
           "verdict": verdict, "reasons": reasons}
    results.append(row)
    print(f"AM {t['id']:22s} {verdict:13s} smax={smax:.2f} p99={sp99:.3f} >2:{n2:3d} "
          f"clmin={cmin:.2f} " + " ".join(f"{k}={v}mm" for k, v in pairs.items())
          + (f"  [{'; '.join(reasons)}]" if reasons else ""))

    if verdict in ("FAIL", "AXIS_MISMATCH"):
        order = np.argsort(-ratio)[:3]
        for n, idx in enumerate(order):
            a, b = E[idx]
            ga = [(groups[g.group], round(g.weight, 2)) for g in me.vertices[a].groups if g.weight > 0.01]
            gb = [(groups[g.group], round(g.weight, 2)) for g in me.vertices[b].groups if g.weight > 0.01]
            print(f"   AMW {t['id']} #{n+1} {ratio[idx]:.2f}x L0={L0k[idx]*1000:.2f}mm "
                  f"a=({P[a][0]:.3f},{P[a][1]:.3f},{P[a][2]:.3f}) {ga} b={gb}")

    if render_dir:
        sc.render.filepath = os.path.join(render_dir, f"{t['id']}.png")
        bpy.ops.render.render(write_still=True)

clear_pose()
write_json(out_path, {'spec': os.path.basename(spec_path), 'rig': os.path.basename(bpy.data.filepath), 'results': results}, indent=1)
print("AM wrote " + out_path)
