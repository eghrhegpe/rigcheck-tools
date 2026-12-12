"""hair_follow_sweep.py — 头发「跟头」在什么条件下成立：变体 × 姿势穷举（纯 LBS 读数）

    blender -b x.blend -P _rigcheck/hair_follow_sweep.py -- [--hair Hair] [--json r.json]

为什么有（2026-12-07）：DeepSeek 娘 Hair 权重 Head 58% / Spine2 29% / Spine1 12%，
问题不是「有没有错绑」，而是「把 Spine2 那部分挪给 Head，在什么姿势、什么变体下变好、
在什么条件下变坏」。单跑一次「转头看图」回答不了，所以把可能性摊开。

⚠ 该资产 Hair 的 Armature 修改器 show_viewport=False，实际形变走 Geometry Nodes
（+Solidify 4,600→9,200 顶点）。所以这里**不用 depsgraph**，直接按权重算线性混合蒙皮
（LBS），只回答「这套权重本身会怎么动」；GN 层的视觉差异另算。

变体（只改 Hair）：
  base      原样
  hard      所有顶点把 Spine2 → Head
  hard_dom  只有 dominant ∈ {Spine2, Spine1} 的顶点整块挪给 Head
  linz      按 z 从发尾到发顶线性混合（顶=Head，尾保留 Spine2）
  linz_dom  同上，只作用于 dominant ∈ {Spine2, Spine1}
  cap4      linz 后每顶点只留最大 4 个影响（GLTF 截断预演）
  hn        Spine2 → Head、Spine1 → Neck（分层给骨）

姿势：yaw25 / yaw45 / pitch20 / roll15 / arm90 / spine20 / combo(yaw25+pitch10)

读数（相对头骨顶点位移 ref 归一）：
  follow   发片平均位移 / ref
  fol50    位移 > 0.5 ref 的顶点占比
  str_p99  发片边长比 p99，str_max 最大（体积失真）
  seam95   相邻顶点位移差 p95（硬边界撕缝）
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import sys
import os
import numpy as np
from mathutils import Vector

import riglib                          # noqa: E402
from pose import pose_util                         # noqa: E402
from weight import weight_rebind as wr               # noqa: E402
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, write_json  # noqa: E402

o = parse_kv_argv() if "--" in sys.argv else {}
HAIR = o.get("hair", "Hair")
ensure_utf8_stdio()

arm = max((ob for ob in bpy.data.objects if ob.type == "ARMATURE"),
          key=lambda x: len(x.data.bones))
hair = bpy.data.objects[HAIR]
BONES = {b.name for b in arm.data.bones}
MOVE = [b for b in ("mixamorig:Spine2", "mixamorig:Spine1") if b in BONES]
GIVE = "mixamorig:Head"
NECK = "mixamorig:Neck"
MW = arm.matrix_world
arm.data.pose_position = "POSE"    # 该工程默认 REST（RESET 状态），不切回 POSE 摆不动
arm.hide_set(False)

co_local, edges = riglib.rest_arrays(hair)
HMW = hair.matrix_world                     # 头发对象自己有缩放，不能当骨架坐标用
co_rest = np.array([(HMW @ Vector(v))[:] for v in co_local])           # 世界坐标（读数基准）
MW_INV = MW.inverted()
co_arm = np.array([(MW_INV @ Vector(v))[:] for v in co_rest])          # 骨架空间（做 LBS）
z0, z1 = float(co_rest[:, 2].min()), float(co_rest[:, 2].max())
rest_len = riglib.edge_lengths(co_rest, edges)

base = []
for v in hair.data.vertices:
    base.append([(hair.vertex_groups[g.group].name, float(g.weight))
                 for g in v.groups if g.weight > 0 and hair.vertex_groups[g.group].name in BONES])

HB = arm.data.bones["mixamorig:Head"]
H_REST_TOP = MW @ HB.tail_local


def plan_for(name):
    plans = []
    for vi, ws in enumerate(base):
        w = dict(ws)
        d = max(w, key=w.get) if w else None
        if name in ("hard_dom", "linz_dom") and d not in MOVE:
            plans.append(ws)
            continue
        if name in ("hard", "hard_dom", "linz", "linz_dom", "cap4"):
            harvest = sum(w.pop(b, 0.0) for b in MOVE)
        if name in ("hard", "hard_dom"):
            w[GIVE] = w.get(GIVE, 0.0) + harvest
        elif name in ("linz", "linz_dom", "cap4"):
            t = wr.mix_share(co_rest[vi, 2], z0, z1)
            w[GIVE] = w.get(GIVE, 0.0) + harvest * t
            if harvest * (1 - t) > 0:
                w["mixamorig:Spine2"] = w.get("mixamorig:Spine2", 0.0) + harvest * (1 - t)
        elif name in ("hn", "hn_smooth"):
            w["mixamorig:Head"] = w.get("mixamorig:Head", 0.0) + w.pop("mixamorig:Spine2", 0.0)
            w[NECK] = w.get(NECK, 0.0) + w.pop("mixamorig:Spine1", 0.0)
        lst = sorted(w.items(), key=lambda t: -t[1])
        if name == "cap4":
            lst = lst[:4]
        s0 = sum(x[1] for x in lst) or 1.0
        s1 = sum(x[1] for x in ws) or 1.0
        plans.append([(k, v * s1 / s0) for k, v in lst])
    return plans


def lbs(plans):
    """逐顶点 LBS：骨架空间算 T＝pose.matrix@rest.matrix⁻¹，再回世界；只依赖权重与骨矩阵。"""
    out = np.zeros_like(co_rest)
    T = {b.name: arm.pose.bones[b.name].matrix @ b.matrix_local.inverted()
         for b in arm.data.bones}
    for vi, lst in enumerate(plans):
        if not lst:                       # 没有骨权重 = 不参与形变，留在原位
            out[vi] = co_rest[vi]
            continue
        p = Vector(co_arm[vi])
        acc = Vector((0.0, 0.0, 0.0))
        for nm, w in lst:
            acc += (T[nm] @ p) * w
        out[vi] = MW @ acc
    return out


POSES = {
    "yaw25": [("mixamorig:Head", "z", 25)],
    "yaw45": [("mixamorig:Head", "z", 45)],
    "pitch20": [("mixamorig:Head", "x", 20)],
    "roll15": [("mixamorig:Head", "y", 15)],
    "arm90": [("mixamorig:LeftArm", "y", -90)],
    "spine20": [("mixamorig:Spine1", "x", 20)],
    "combo": [("mixamorig:Head", "z", 25), ("mixamorig:Head", "x", 10)],
    "yaw60": [("mixamorig:Head", "z", 60)],
    "pitch30": [("mixamorig:Head", "x", 30)],
    "roll30": [("mixamorig:Head", "y", 30)],
    "yaw90": [("mixamorig:Head", "z", 90)],
    "pitch45": [("mixamorig:Head", "x", 45)],
    "roll45": [("mixamorig:Head", "y", 45)],
}
VARIANTS = ["base", "hard", "hard_dom", "linz", "linz_dom", "cap4", "hn", "hn_smooth"]
HEAD_POSES = ["yaw25", "yaw45", "yaw60", "yaw90", "pitch20", "pitch30", "pitch45",
              "roll15", "roll30", "roll45", "combo"]


def smooth_plans(plans, edges, iters=2, lam=0.5):
    """沿发丝边做 Laplacian 权重平滑（只抹同一片内的台阶，不跨件）。"""
    n = len(plans)
    names = sorted({nm for lst in plans for nm, _ in lst})
    arr = {nm: np.zeros(n) for nm in names}
    for i, lst in enumerate(plans):
        for nm, w in lst:
            arr[nm][i] = w
    deg = np.bincount(edges.ravel(), minlength=n).astype(float)
    for _ in range(iters):
        for nm in names:
            a = arr[nm]
            nb = np.zeros(n)
            np.add.at(nb, edges[:, 0], a[edges[:, 1]])
            np.add.at(nb, edges[:, 1], a[edges[:, 0]])
            arr[nm] = (1 - lam) * a + lam * nb / np.maximum(deg, 1.0)
    out = []
    for i, lst in enumerate(plans):
        s1 = sum(w for _, w in lst) or 1.0
        vals = sorted(((nm, arr[nm][i]) for nm in names if arr[nm][i] > 1e-5),
                      key=lambda t: -t[1])[:4]
        s0 = sum(w for _, w in vals) or 1.0
        out.append([(nm, w * s1 / s0) for nm, w in vals])
    return out

rows = []
for var in VARIANTS:
    plans = plan_for(var)
    if var == "hn_smooth":
        plans = smooth_plans(plans, edges)
    for pname, spec in POSES.items():
        for b in arm.pose.bones:
            b.matrix_basis.identity()
        for bn, ax, deg in spec:
            pb = arm.pose.bones.get(bn)
            if pb is None:
                continue
            pose_util.mute(pb)
            pose_util.set_world(pb, ax, deg)
        bpy.context.view_layer.update()
        posed = lbs(plans)
        disp = np.linalg.norm(posed - co_rest, axis=1)
        lenr = riglib.edge_lengths(posed, edges) / np.maximum(rest_len, 1e-9)
        # 若发片刚性挂 Head，会位移多少（逐顶点）——follow 就是「实际 / 刚性」的比值
        pb = arm.pose.bones["mixamorig:Head"]
        T_h = pb.matrix @ HB.matrix_local.inverted()
        rigid = np.array([(MW @ (T_h @ Vector(p)))[:] for p in co_arm])
        rdisp = np.linalg.norm(rigid - co_rest, axis=1)
        ref = float(rdisp.mean())
        e_disp = np.abs(disp[edges[:, 0]] - disp[edges[:, 1]])
        vd = wr.hair_verdict(None if ref <= 1e-6 else float(disp.mean() / ref),
                             float(np.percentile(lenr, 99)))
        rows.append({"variant": var, "pose": pname, "verdict": vd,
                     "follow": round(float(disp.mean() / ref), 3) if ref > 1e-6 else None,
                     "lag50": round(float((disp < 0.5 * rdisp).mean()), 3) if ref > 1e-6 else 0.0,
                     "str_p99": round(float(np.percentile(lenr, 99)), 3),
                     "str_max": round(float(lenr.max()), 3),
                     "seam95": round(float(np.percentile(e_disp, 95) * 1000), 1),
                     "disp_mm": round(float(disp.mean() * 1000), 1),
                     "ref_mm": round(ref * 1000, 1)})
    print("VARIANT %-9s done" % var)

print("\n%-9s %-8s %6s %6s %7s %7s %7s %7s %8s %8s"
          % ("variant", "pose", "follow", "lag50", "str_p99", "str_max", "verdict", "seam95", "disp_mm", "rigid_mm"))
for r in rows:
    print("%-9s %-8s %6s %6.3f %7.3f %7.3f %7s %7.1f %8.1f %8.1f"
          % (r["variant"], r["pose"],
             "—" if r["follow"] is None else "%.3f" % r["follow"], r["lag50"],
             r["str_p99"], r["str_max"], r["verdict"], r["seam95"], r["disp_mm"], r["ref_mm"]))
print("\nSUMMARY（只看 head-local 姿势）:")
for var in VARIANTS:
    picked = [r for r in rows if r["variant"] == var and r["pose"] in HEAD_POSES]
    cnt = {k: sum(1 for r in picked if r["verdict"] == k) for k in ("PASS", "LAG", "DISTORT", "NA")}
    print("  %-9s PASS %d / LAG %d / DISTORT %d  (n=%d)"
          % (var, cnt["PASS"], cnt["LAG"], cnt["DISTORT"], len(picked)))
if o.get("json") or o.get("out"):
    write_json(o.get("json") or o.get("out"),
               {"hair": HAIR, "z_span_mm": [round(z0 * 1000), round(z1 * 1000)],
                "rows": rows})
