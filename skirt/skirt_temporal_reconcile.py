"""时序协调原型：在边界窗口做姿态平滑，再用逐帧坐标下降把穿透压回，硬约束「不得比原帧更深」。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_temporal_reconcile.py -- <out.blend> [F0] [F1] [ALPHA] [MAXIT]

流程:
  1. 采 F0..F1 的骨姿态（rotation_quaternion / location）
  2. 目标 = 与前后帧均值 slerp（ALPHA 权重），得到更平的曲线
  3. 从该目标起步，逐骨 ±δ 绕 3 轴试探，score = 深度 + 0.02*点数，取优
  4. 硬门：最终深度 > 原帧深度 + 0.01mm 则该帧回滚为原姿态
只改窗口内的键值，窗口外不动。
"""
import os
import sys

import bpy
import numpy as np
from mathutils import Quaternion, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")
from skirt_pen_fix_lib import depths, snap  # noqa: E402

ARGS = sys.argv[sys.argv.index("--") + 1:]
OUT = ARGS[0]
F0 = int(ARGS[1]) if len(ARGS) > 1 else 24
F1 = int(ARGS[2]) if len(ARGS) > 2 else 34
ALPHA = float(ARGS[3]) if len(ARGS) > 3 else 0.5
MAXIT = int(ARGS[4]) if len(ARGS) > 4 else 3

# 保形项：局部位移相对基线件（v1.1）的增量，压 Goodhart 型"用形变换穿透数字"
BASE_NPZ = os.environ.get("BASE_NPZ", "")
LAM = float(os.environ.get("LAM", "0"))            # 软惩罚系数（mm 深度/mm 位移）
DISP_CAP = float(os.environ.get("DISP_CAP", "0"))  # 硬门：Δ 不得超过该值（mm），0=关

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
sc = bpy.context.scene
BONES = ["SKIRT-%d-%d" % (k, j) for k in range(8) for j in range(3)]
BONES = [b for b in BONES if b in arm.pose.bones]
print("TREC bones", len(BONES), "window", F0, F1, "alpha", ALPHA, "lam", LAM, "cap", DISP_CAP, flush=True)


def pose_at(f):
    sc.frame_set(f)
    return {b: (arm.pose.bones[b].rotation_quaternion.copy(), arm.pose.bones[b].location.copy()) for b in BONES}


def measure():
    bpy.context.view_layer.update()
    skirt, legs = snap()
    ds = depths(skirt, legs)
    mx = max((d.max() if len(d) else 0.0) for d in ds)
    n = sum(int((d > 1.0).sum()) for d in ds)
    return mx, n


import numpy as _np  # noqa: E402

SKOBJ = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
_base = _np.load(BASE_NPZ) if BASE_NPZ else None


def disp_delta(f):
    if _base is None:
        return 0.0
    dg = bpy.context.evaluated_depsgraph_get()
    dmax = 0.0
    for n in SKOBJ:
        k = "%s_%d" % (n, f)
        if k not in _base:
            continue
        ev = bpy.data.objects[n].evaluated_get(dg)
        me = ev.data
        mw = ev.matrix_world
        M = _np.array(mw.to_3x3())
        co = _np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        P = co.reshape(-1, 3) @ M.T + _np.array(mw.translation)
        B = _base[k]
        dmax = max(dmax, float(_np.linalg.norm(P - B, axis=1).max()))
    return dmax * 1000.0


_CURF = [0]


def score():
    mx, n = measure()
    pen = LAM * disp_delta(_CURF[0]) if LAM else 0.0
    return mx + 0.02 * n + pen, mx, n


orig = {f: pose_at(f) for f in range(F0 - 1, F1 + 2)}
base = {}
for f in range(F0, F1 + 1):
    sc.frame_set(f)
    base[f] = measure()
print("TREC base", {f: (round(base[f][0], 2), base[f][1]) for f in base}, flush=True)

AXES = [Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))]
report = []
for f in range(F0, F1 + 1):
    prev, nxt = orig[f - 1], orig[f + 1]
    cur = orig[f]
    # 1) 目标姿态：与前后均值 slerp
    tgt = {}
    for b in BONES:
        qp, lp = prev[b]
        qn, ln = nxt[b]
        qm = qp.slerp(qn, 0.5)
        lm = (lp + ln) * 0.5
        tgt[b] = (cur[b][0].slerp(qm, ALPHA), cur[b][1].lerp(lm, ALPHA))
    sc.frame_set(f)
    _CURF[0] = f
    for b in BONES:
        arm.pose.bones[b].rotation_quaternion = tgt[b][0]
        arm.pose.bones[b].location = tgt[b][1]
    s0, mx0, n0 = score()
    best = (s0, mx0, n0, {b: (tgt[b][0].copy(), tgt[b][1].copy()) for b in BONES})

    # 2) 逐骨坐标下降，把穿透压回
    step = np.radians([float(x) for x in os.environ.get('STEP_DEG', '2.0,1.0,0.5').split(',')])
    for it in range(MAXIT):
        improved = False
        for b in BONES:
            pb = arm.pose.bones[b]
            for ax in AXES:
                for sgn in (1, -1):
                    q = best[3][b][0].copy()
                    q.rotate(Quaternion(ax, step[it] * sgn))
                    pb.rotation_quaternion = q
                    sc_ = score()
                    if sc_[0] < best[0] - 1e-4:
                        best = (sc_[0], sc_[1], sc_[2], dict(best[3], **{b: (q.copy(), best[3][b][1].copy())}))
                        improved = True
                    pb.rotation_quaternion = best[3][b][0]
        if not improved:
            break

    # 3) 硬门：不得比原帧更深；且（若设 DISP_CAP）相对基线位移增量不得超限
    dcap_ok = True
    if DISP_CAP > 0:
        for b in BONES:
            arm.pose.bones[b].rotation_quaternion = best[3][b][0]
            arm.pose.bones[b].location = best[3][b][1]
        dcap_ok = disp_delta(f) <= DISP_CAP + 1e-6
    keep = (best[1] <= base[f][0] + 0.01) and dcap_ok
    use = best if keep else (None, base[f][0], base[f][1], {b: orig[f][b] for b in BONES})
    for b in BONES:
        arm.pose.bones[b].rotation_quaternion = use[3][b][0]
        arm.pose.bones[b].location = use[3][b][1]
        arm.pose.bones[b].keyframe_insert("rotation_quaternion", frame=f)
        arm.pose.bones[b].keyframe_insert("location", frame=f)
    dd = disp_delta(f)
    report.append((f, base[f][0], use[1], base[f][1], use[2], keep, round(dd, 2)))
    print("TREC f%02d base=%.2f/%-3d -> %.2f/%-3d ddisp=%+.2fmm %s"
          % (f, base[f][0], base[f][1], use[1], use[2], dd, "OK" if keep else "ROLLBACK"), flush=True)

bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("TREC_SAVED", OUT)
print("TREC_ACCEPT", sum(1 for r in report if r[5]), "/", len(report))
