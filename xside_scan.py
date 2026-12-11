import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import os
import sys
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.eval import vert_array  # noqa: E402  （唯一实现：core/eval.py）
"""xside_scan：全库「对侧串权」普查。
侧判定用脚质心中点定中轴（该批资产身体不在 x=0），不用坐标正负拍脑袋。
输出：强串权边（两端主导侧相反且权重≥0.30）的数量、其 inc 峰值、全件峰值是否落在串权边上。
用法：blender -b --factory-startup -P xside_scan.py -- <blend> [mm]
"""
import bpy
import sys
import json
import numpy as np
from mathutils import Matrix

a = sys.argv[sys.argv.index("--") + 1:]
SRC = a[0]
MM = float(a[1]) if len(a) > 1 else 40.0
bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
names = [g.name for g in ob.vertex_groups]
gi = {n: i for i, n in enumerate(names)}
n = len(ob.data.vertices)
W = np.zeros((n, len(names)))
for i, v in enumerate(ob.data.vertices):
    for g in v.groups:
        W[i, g.group] = g.weight
import re
def _side(nm):
    m = re.search(r"\.([LR])(\.[0-9]+)?$", nm)
    return m.group(1) if m else ""

colL = np.array([1.0 if _side(nm) == "L" else 0.0 for nm in names])
colR = np.array([1.0 if _side(nm) == "R" else 0.0 for nm in names])
sL = W @ colL
sR = W @ colR
dom = np.where(sR > sL, 1, np.where(sL > sR, -1, 0))     # +1 = R 主导, -1 = L 主导
strength = np.maximum(sL, sR)

for nm in ("thigh_parent.L", "thigh_parent.R"):
    if arm.pose.bones.get(nm):
        arm.pose.bones[nm]["IK_FK"] = 0.0
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()


def snap():

    return vert_array(ob)   # 唯一实现：core/eval.py



P = snap()
xz = P[:, 0] * 1000.0
# 中轴 = 两脚质心中点；没有脚权重时退到 thigh
def centroid(side):
    nm = "DEF-foot.%s" % side
    if nm not in gi:
        nm = "DEF-thigh.%s" % side
    if nm not in gi:
        return None
    m = W[:, gi[nm]] > 0.5
    return xz[m].mean() if m.any() else None


cL, cR = centroid("L"), centroid("R")
mid = float(np.mean([c for c in (cL, cR) if c is not None])) if (cL is not None or cR is not None) else 0.0
# 朝向不能假设：用 foot.L 的质心相对中轴确定 L 在哪一侧（Tripo 输出常见整体镜像）
l_on_plus = True if cL is None else (cL > mid)
geo = np.where((xz > mid) == l_on_plus, -1, 1)   # -1 = L 侧几何, +1 = R 侧几何
wrong = (dom != 0) & (geo != 0) & (dom != geo)
# 忽略中轴附近 ±5mm（缝合区本来就该混权）
near_mid = np.abs(xz - mid) < 5.0
wrong = wrong & ~near_mid

E = np.array([list(ed.vertices) for ed in ob.data.edges])
d0, d1 = dom[E[:, 0]], dom[E[:, 1]]
st0, st1 = strength[E[:, 0]], strength[E[:, 1]]
strong_mixed = (d0 * d1 < 0) & (st0 >= 0.30) & (st1 >= 0.30)

res = {"file": SRC.split("/")[-1], "verts": n, "mid_x": round(mid, 1),
       "wrong_side_verts": int(wrong.sum()), "mixed_edges": int((d0 * d1 < 0).sum()),
       "strong_mixed_edges": int(strong_mixed.sum()), "sides": {}}

for SIDE in ("L", "R"):
    pbik = arm.pose.bones.get("foot_ik.%s" % SIDE)
    if pbik is None:
        res["sides"][SIDE] = {"err": "NO_IK"}
        continue
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    R0 = snap()
    pbik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ pbik.matrix
    bpy.context.view_layer.update()
    C = snap()
    l0 = np.linalg.norm(R0[E[:, 0]] - R0[E[:, 1]], axis=1) * 1000
    l1 = np.linalg.norm(C[E[:, 0]] - C[E[:, 1]], axis=1) * 1000
    inc = l1 - l0
    ok = l0 >= 2.0
    mx = float(inc[ok].max()) if ok.any() else 0.0
    imax = int(np.where(ok)[0][np.argmax(inc[ok])]) if ok.any() else -1
    sm = strong_mixed & ok
    zc = (R0[E[:, 0], 2] + R0[E[:, 1], 2]) / 2 * 1000
    fc = centroid(SIDE)
    disp = np.linalg.norm(C - R0, axis=1) * 1000
    big = disp > 5.0
    mx_side = round(float((C[big, 0]).mean() * 1000), 1) if big.any() else None
    swapped = (fc is not None and mx_side is not None and (fc - mid) * (mx_side - mid) < 0)
    res["sides"][SIDE] = {
        "foot_x": (round(fc, 1) if fc is not None else None),
        "moved_x": mx_side, "swap_suspect": bool(swapped),
        "all_max": round(mx, 2),
        "max_on_strong_mixed": bool(sm[imax]) if imax >= 0 else None,
        "strong_mixed_n": int(sm.sum()),
        "strong_mixed_max": round(float(inc[sm].max()), 2) if sm.any() else 0.0,
        "strong_mixed_over5": int(((inc > 5) & sm).sum()),
        "over5_total": int(((inc > 5) & ok).sum()),
        "over5_from_mixed": round(100.0 * ((inc > 5) & sm).sum() / max(1, ((inc > 5) & ok).sum()), 1),
        "sm_z": ([round(float(zc[sm].min()), 0), round(float(zc[sm].max()), 0)] if sm.any() else []),
    }
    # 硬接（1.00 vs 1.00）：两端各有一根 ≥0.90 的主导骨且不是同一根 —— 零过渡带
    amax = W.argmax(axis=1)
    wmax = W.max(axis=1)
    rig = (wmax[E[:, 0]] >= 0.90) & (wmax[E[:, 1]] >= 0.90) & (amax[E[:, 0]] != amax[E[:, 1]]) & ok
    rig_over5 = (inc > 5) & rig
    pairs = {}
    for i in np.where(rig)[0]:
        k = (names[amax[E[i, 0]]], names[amax[E[i, 1]]])
        k = tuple(sorted(k))
        pairs[k] = pairs.get(k, 0) + 1
    top_pairs = sorted(pairs.items(), key=lambda kv: -kv[1])[:3]
    res["sides"][SIDE]["rigid"] = {
        "edges": int(rig.sum()),
        "over5": int(rig_over5.sum()),
        "share_of_over5": round(100.0 * rig_over5.sum() / max(1, ((inc > 5) & ok).sum()), 1),
        "top_pairs": [["%s|%s" % k, v] for k, v in top_pairs]}
    if imax >= 0:
        def comp(v):
            return ",".join("%s%.2f" % (names[g.group].replace("DEF-", ""), g.weight)
                            for g in ob.data.vertices[v].groups if g.weight > 0.05)
        a_, b_ = int(E[imax, 0]), int(E[imax, 1])
        l0i = float(l0[imax]); xi = float(zc[imax])
        smi = bool(sm[imax])
        if smi:
            cls = "BLEED"          # 串权型：两端主导侧相反且都≥0.30
        elif d0[imax] * d1[imax] < 0 or l0i >= 10.0:
            cls = "BRIDGE"         # 桥接型：跨侧但一侧很弱，或超长边
        else:
            cls = "SMOOTH"         # 平滑型：同侧，过渡不足
        res["sides"][SIDE]["peak"] = {
            "class": cls, "inc": round(float(inc[imax]), 2), "l0": round(l0i, 1),
            "z": round(xi, 0), "sm": smi,
            "A": comp(a_), "B": comp(b_),
            "x": [round(float(R0[a_, 0] * 1000), 1), round(float(R0[b_, 0] * 1000), 1)]}
print("XSIDE " + json.dumps(res, ensure_ascii=False))
