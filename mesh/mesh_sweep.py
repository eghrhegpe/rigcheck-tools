"""mesh_sweep.py — 一次性大扫描：所有探针骨 × 角度 × 件，出高密度特征表

目的不是「找一个最坏边」，而是把整张「件×骨×角度」表一次算完（信息量 ≈ 单点口径的
10 倍），再用分布分位数自动挑疑点。字段：p50/p95/p99/p99.9、>2x 占比、>10mm 尖刺、
maxdisp、权重跳变 p99。输出 JSON + 疑点清单；热力图由 plot_sweep.py 出。

用法：blender -b x.blend --python mesh_sweep.py -- --json out.json
      [--bones "DEF-thigh.L,DEF-upper_arm.L,..."] [--angles 20,45,70,90]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

from riglib import weight_vec  # noqa: E402
import numpy as np
from rigcheck_util import parse_kv_argv

DEFAULT_BONES = ("DEF-upper_arm.L", "DEF-upper_arm.R", "DEF-forearm.L", "DEF-forearm.R",
                 "DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R", "DEF-spine.006")
DEFAULT_ANGLES = (20, 45, 70, 90)


def wjump(wa, wb):
    return 0.5 * sum(abs(wa.get(k, 0.0) - wb.get(k, 0.0)) for k in set(wa) | set(wb))


def main() -> int:
    if bpy is None:
        return 0
    o = parse_kv_argv()
    bones = [b for b in (o.get("bones") or ",".join(DEFAULT_BONES)).split(",") if b]
    angles = [float(a) for a in (o.get("angles") or ",".join(map(str, DEFAULT_ANGLES))).split(",")]
    out = Path(o.get("json") or "sweep.json").resolve()
    arm = max((x for x in bpy.data.objects if x.type == "ARMATURE"), key=lambda a: len(a.data.bones))
    meshes = [m for m in bpy.data.objects if m.type == "MESH"]
    import math
    from mathutils import Matrix

    t0 = time.time()
    # 静态特征（与姿态无关）：权重场、覆盖、跳变
    static = {}
    for m in meshes:
        e = np.array([tuple(x.vertices) for x in m.data.edges])
        names = [g.name for g in m.vertex_groups]
        cover = sum(1 for v in m.data.vertices if sum(g.weight for g in v.groups) >= 0.9) / max(1, len(m.data.vertices))
        maxinf = max((len([g for g in v.groups if g.weight > 1e-4]) for v in m.data.vertices), default=0)
        wj = np.array([wjump(weight_vec(m, int(a)), weight_vec(m, int(b))) for a, b in e]) if len(e) else np.array([0.0])
        static[m.name] = {"verts": len(m.data.vertices), "edges": int(len(e)),
                          "groups": len(names), "max_influences": int(maxinf),
                          "coverage": round(float(cover), 4),
                          "wjump_p50": round(float(np.percentile(wj, 50)), 4),
                          "wjump_p95": round(float(np.percentile(wj, 95)), 4),
                          "wjump_p99": round(float(np.percentile(wj, 99)), 4)}

    cells = []
    for bone in bones:
        pb = arm.pose.bones.get(bone)
        if pb is None:
            continue
        for ang in angles:
            pb.matrix_basis = Matrix.Rotation(math.radians(ang), 4, "X")
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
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
                ok = l0 >= max(0.0005, 0.02 * float(np.median(l0)))
                ratio = np.where(l0 > 1e-9, l1 / np.maximum(l0, 1e-9), 1.0)[ok]
                elong = (l1 - l0)[ok]
                cells.append({
                    "bone": bone, "angle": ang, "part": m.name,
                    "p50": round(float(np.percentile(ratio, 50)), 3),
                    "p95": round(float(np.percentile(ratio, 95)), 3),
                    "p99": round(float(np.percentile(ratio, 99)), 3),
                    "p999": round(float(np.percentile(ratio, 99.9)), 3),
                    "max": round(float(ratio.max()), 3),
                    "share_gt2": round(float(np.mean(ratio > 2.0)), 4),
                    "spikes_gt10mm": int(np.sum((ratio > 2.0) & (elong > 0.010))),
                    "maxdisp_mm": round(float(np.abs(posed - rest).max()) * 1000, 1),
                })
        pb.matrix_basis = Matrix.Rotation(0, 4, "X")

    # 疑点：p99.9 > 1.5 或 尖刺 > 0 或 maxdisp 异常
    suspects = sorted([c for c in cells if c["p999"] > 1.5 or c["spikes_gt10mm"] > 0],
                      key=lambda c: -(c["p999"] * 100 + c["spikes_gt10mm"]))
    report = {"file": bpy.data.filepath, "seconds": round(time.time() - t0, 1),
              "bones": bones, "angles": angles, "cells": cells,
              "static": static, "suspects": suspects[:25]}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"SWEEP cells={len(cells)} evals={len(bones) * len(angles)} "
          f"edge_rows={sum(c['p50'] is not None for c in cells)} seconds={report['seconds']}")
    for c in suspects[:12]:
        print(f"SWEEP SUSPECT {c['bone']:16s} {c['angle']:5.0f}° {c['part']:12s} "
              f"p99.9={c['p999']:.2f} max={c['max']:.2f} spikes={c['spikes_gt10mm']} disp={c['maxdisp_mm']}mm")
    print(f"SWEEP JSON {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
