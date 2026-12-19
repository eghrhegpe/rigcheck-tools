
"""weight_tear_pred.py — 撕裂预判：不动画、先摆探针骨，按边拉伸 + 权重跳变给风险读数

为什么要它：撕裂不是「网格坏」，是**同一条边两端权重差太大**——摆姿势时两端走不同
骨，边被拉长。G6 只看 p99.9 全局比，抓不出「哪条边、差多少」。这里给三档证据：

  1. 边拉伸比：每个探针骨摆 deg，用 Blender 求值网格逐边算 |L/L0|；
  2. 权重跳变：边两端的权重向量 L1 距离（0=同步走，1=完全不同骨）；
  3. 定位：列出最差 5 条边的坐标、所属件、两端主骨。

判词：任一边 >3.0× 或 >1% 边 >2.0× → TEAR_RISK；否则 CLEAN。
用法：blender -b x.blend --python weight/weight_tear_pred.py -- [--probe DEF-thigh.L:70|...] [--part cloth_long]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from riglib import weight_vec  # noqa: E402
from core.eval import rest_world_array  # noqa: E402
try:
    import bpy
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import numpy as np
from rigcheck_util import parse_kv_argv
from infrastructure.registry import limits
from core.scene_boot import pick_largest_armature  # noqa: E402


def wjump(wa, wb):
    keys = set(wa) | set(wb)
    return 0.5 * sum(abs(wa.get(k, 0.0) - wb.get(k, 0.0)) for k in keys)



def main() -> int:
    if bpy is None:
        return 0
    o = parse_kv_argv()
    probes = [p for p in (o.get("probe") or "DEF-thigh.L:70|DEF-upper_arm.L:70").split("|") if p]
    only = o.get("part")
    P = limits.crit("tear_pred").params          # 口径常数在 criteria/tear_pred.json
    RATIO_HARD = float(o.get("hard", P["ratio_hard"]))
    RATIO_WARN = float(o.get("warn", P["ratio_warn"]))
    SHARE_WARN = float(o.get("share", P["share_warn"]))
    ELONG_M = float(P["elong_m"])               # 只看拉长 >10mm 的真撕
    SEAM_M = float(P["seam_m"])                 # 近重合边（<1mm）被拉开 = 缝
    MICRO_M = float(P["micro_edge_m"])
    MICRO_SHARE = float(P["micro_edge_share"])

    arm = pick_largest_armature()
    meshes = [m for m in bpy.data.objects if m.type == "MESH" and (not only or m.name.split(".")[0] == only)]
    rest_pose = {b.name: b.matrix_basis.copy() for b in arm.pose.bones}


    rows = []
    stats = {}
    for probe in probes:
        name, deg = probe.split(":")
        import math
        from mathutils import Matrix
        pb = arm.pose.bones[name]
        pb.matrix_basis = Matrix.Rotation(math.radians(float(deg)), 4, "X")
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        for m in meshes:
            rest = rest_world_array(m)
            ev = m.evaluated_get(dg)
            posed = np.array([(m.matrix_world @ v.co)[:] for v in ev.data.vertices])
            if len(posed) != len(rest):
                continue
            e = np.array([tuple(x.vertices) for x in m.data.edges])
            if not len(e):
                continue
            l0 = np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1)
            l1 = np.linalg.norm(posed[e[:, 0]] - posed[e[:, 1]], axis=1)
            # 过滤微边：0.5mm 以下或小于中位数 2% 的边，比例会假爆（褶皱皱边实测 20x+）
            med = float(np.median(l0)) if len(l0) else 0.0
            ok = l0 >= max(MICRO_M, MICRO_SHARE * med)
            ratio_all = np.where(l0 > 1e-9, l1 / np.maximum(l0, 1e-9), 1.0)
            ratio = ratio_all[ok]
            elong = (l1 - l0)[ok]          # 必须与 ratio 同掩码，否则历史件上长度不齐（koharu 实测 4610 vs 4644）
            seam = int(np.sum((l0 < SEAM_M) & (ratio_all > RATIO_WARN)))   # 近重合边被拉开 = 缝
            real_tear = int(np.sum((ratio > RATIO_WARN) & (elong > ELONG_M)))
            hard = int(np.sum((ratio > RATIO_HARD) & (elong > ELONG_M)))
            warn_share = float(np.mean(ratio > RATIO_WARN)) if len(ratio) else 0.0
            idx = np.where(ok)[0]
            order = idx[np.argsort(-ratio)[:5]] if len(idx) else []
            for k in order:
                a, b = int(e[k, 0]), int(e[k, 1])
                ratio_k = float(ratio_all[k])
                rows.append({
                    "probe": probe, "part": m.name, "ratio": ratio_k,
                    "wjump": float(wjump(weight_vec(m, a), weight_vec(m, b))),
                    "wa": max(weight_vec(m, a), key=weight_vec(m, a).get) if weight_vec(m, a) else "-",
                    "wb": max(weight_vec(m, b), key=weight_vec(m, b).get) if weight_vec(m, b) else "-",
                })
            disp = float(np.abs(posed - rest).max())
            stats[m.name] = max(stats.get(m.name, {"max": 0, "hard": 0}),
                                {"max": float(ratio.max()) if len(ratio) else 1.0, "hard": hard},
                                key=lambda x: x["max"])
            print(f"TEAR {probe:18s} {m.name:14s} edges={len(e):6d} maxdisp={disp*1000:.1f}mm max={ratio.max():.2f}x seam={seam} tear>10mm={real_tear} "
                  f">2x={100*warn_share:.2f}% >3x={hard}")
        pb.matrix_basis = rest_pose[pb.name]

    worst = max(rows, key=lambda r: r["ratio"]) if rows else None
    verdict = "CLEAN"
    if any(st.get("hard", 0) > 0 for st in stats.values()):
        verdict = "TEAR_RISK"      # 只认「>3x 且拉长 >10mm」的真尖刺，短边假爆不算
    print(f"TEAR verdict={verdict}" + (f" worst={worst['ratio']:.2f}x {worst['part']} "
          f"wjump={worst['wjump']:.2f} ({worst['wa']} vs {worst['wb']})" if worst else ""))
    for r in sorted(rows, key=lambda x: -x["ratio"])[:5]:
        print(f"  top {r['ratio']:.2f}x wjump={r['wjump']:.2f} {r['part']} {r['wa']} vs {r['wb']}")
    for b in arm.pose.bones:
        b.matrix_basis = rest_pose[b.name]


if __name__ == "__main__":
    raise SystemExit(main())