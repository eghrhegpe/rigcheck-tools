"""mesh_stats.py — 网格级大统计：探针姿态下的边拉伸 / 权重跳变分布（不是单点最大值）

为什么要统计口径：`tear_pred` 给的是 top5 边，容易一叶障目（1mm 短边能把 max 拉到 23×）。
真正该看的是**分布**：p50/p95/p99/p99.9、>2× 占比、>10mm 尖刺数、权重跳变分布。
四个裙版本（无裙骨 / 静止 / 边平滑跟随 / 空间平滑跟随）同口径跑一遍就能排序。

用法：blender -b x.blend --python mesh_stats.py -- --json out.json
      [--probe "DEF-thigh.L:70|DEF-upper_arm.L:70"] [--part cloth_long]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

from riglib import weight_vec  # noqa: E402
import numpy as np
from rigcheck_util import parse_kv_argv

PQ = (50, 95, 99, 99.9)


def wjump(wa, wb):
    return 0.5 * sum(abs(wa.get(k, 0.0) - wb.get(k, 0.0)) for k in set(wa) | set(wb))


def main() -> int:
    if bpy is None:
        return 0
    o = parse_kv_argv()
    probes = [p for p in (o.get("probe") or "DEF-thigh.L:70|DEF-upper_arm.L:70").split("|") if p]
    only = o.get("part")
    out = Path(o.get("json") or "mesh_stats.json").resolve()
    arm = max((x for x in bpy.data.objects if x.type == "ARMATURE"), key=lambda a: len(a.data.bones))
    meshes = [m for m in bpy.data.objects if m.type == "MESH" and (not only or m.name.split(".")[0] == only)]
    report = {"file": bpy.data.filepath, "probes": {}}

    for probe in probes:
        name, deg = probe.split(":")
        import math
        from mathutils import Matrix
        pb = arm.pose.bones[name]
        pb.matrix_basis = Matrix.Rotation(math.radians(float(deg)), 4, "X")
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        parts = {}
        for m in meshes:
            rest = np.array([(m.matrix_world @ v.co)[:] for v in m.data.vertices])
            ev = m.evaluated_get(dg)
            posed = np.array([(m.matrix_world @ v.co)[:] for v in ev.data.vertices])
            if len(posed) != len(rest):
                continue
            e = np.array([tuple(x.vertices) for x in m.data.edges])
            if not len(e):
                continue
            l0 = np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1)
            l1 = np.linalg.norm(posed[e[:, 0]] - posed[e[:, 1]], axis=1)
            med = float(np.median(l0))
            ok = l0 >= max(0.0005, 0.02 * med)
            ratio = np.where(l0 > 1e-9, l1 / np.maximum(l0, 1e-9), 1.0)
            r = ratio[ok]
            elong = (l1 - l0)[ok]
            wj = np.array([wjump(weight_vec(m, int(a)), weight_vec(m, int(b))) for a, b in e[ok]])
            hist, edges = np.histogram(np.log10(np.maximum(r, 1e-3)), bins=60, range=(-0.5, 1.5))
            parts[m.name] = {
                "edges": int(len(r)),
                "q": {f"p{q}": float(np.percentile(r, q)) for q in PQ},
                "max": float(r.max()) if len(r) else 1.0,
                "share_gt2": float(np.mean(r > 2.0)) if len(r) else 0.0,
                "spikes_gt10mm": int(np.sum((r > 2.0) & (elong > 0.010))),
                "wjump_q": {f"p{q}": float(np.percentile(wj, q)) for q in (50, 90, 99)},
                "wjump_share_gt50": float(np.mean(wj > 0.5)) if len(wj) else 0.0,
                "hist": {"bins": edges.tolist(), "counts": hist.tolist()},
            }
        report["probes"][probe] = parts
        pb.matrix_basis = Matrix.Rotation(0, 4, "X")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for probe, parts in report["probes"].items():
        for pn, st in parts.items():
            print(f"STAT {probe:16s} {pn:14s} n={st['edges']:6d} "
                  f"p99={st['q']['p99']:.2f} p99.9={st['q']['p99.9']:.2f} max={st['max']:.2f} "
                  f"gt2={100 * st['share_gt2']:.2f}% spikes={st['spikes_gt10mm']} "
                  f"wj_p99={st['wjump_q']['p99']:.2f} wj>0.5={100 * st['wjump_share_gt50']:.1f}%")
    print(f"STAT JSON {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
