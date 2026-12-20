# -*- coding: utf-8 -*-
"""同进程姿态搜索基准：同一 Blender 会话交替运行各策略，分离阶段耗时并统计重复求值。

    blender -b 02_reheat.blend -P bind/pose_sweep_bench.py -- \
        --bone DEF-upper_arm.L --x=-60,60,30 --z=-60,60,30 \
        --budgets 16,36,64 --reps 5 --out /tmp/bench.json

口径：
  - 资产只加载一次；实验对象是 `core.pose_sweep.sweep` 的搜索决策与姿态测量。
  - 每个策略先冷跑第 1 次，其余为热运行；每轮正反交替执行顺序，避免缓存/温度偏差。
  - 预算指粗网格之外额外姿态数；粗网格 24 姿态作为所有策略共享初始证据。
  - 阶段计时来自 `sweep(stats=...)`：setup / pose(含 depsgraph flush) / extract /
    geometry measure / plan；姿态数含粗格，重复求值按 unique(bone,x,z) 统计。
"""
import argparse
import os
import sys
import time

import bpy

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from core import pose_sweep as ps  # noqa: E402
from rigcheck_util import write_json  # noqa: E402


def _argv():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def _parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bone", required=True)
    ap.add_argument("--x", default="-60,60,30")
    ap.add_argument("--z", default="-60,60,30")
    ap.add_argument("--budgets", default="16,32,36,64,128")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--modes", default="coarse,uniform,legacy,risk,sobol,direct")
    ap.add_argument("--out", required=True)
    return ap.parse_args(_argv())


def _pct(vals, p):
    if not vals:
        return None
    xs = sorted(vals)
    if len(xs) == 1:
        return round(xs[0], 4)
    k = (len(xs) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    f = k - lo
    return round(xs[lo] * (1 - f) + xs[hi] * f, 4)


def _summary(runs):
    def col(k):
        out = []
        for r in runs:
            v = r.get(k)
            if isinstance(v, (int, float)):
                out.append(float(v))
        return out
    return {
        "n_runs": len(runs),
        "cold_total_s": runs[0].get("total_s") if runs else None,
        "hot_total_s_p50": _pct(col("total_s")[1:], 0.5),
        "hot_total_s_p95": _pct(col("total_s")[1:], 0.95),
        "total_s_p50": _pct(col("total_s"), 0.5),
        "total_s_p95": _pct(col("total_s"), 0.95),
        "stage_p50": {k: _pct(col(k), 0.5) for k in
                      ("setup_s", "pose_s", "extract_s", "measure_s", "plan_s")},
        "poses_scanned": runs[-1].get("poses_scanned") if runs else None,
        "unique_poses": runs[-1].get("unique_poses") if runs else None,
        "duplicate_eval_count": runs[-1].get("duplicate_eval_count") if runs else None,
        "worst_p999": runs[-1].get("worst_p999") if runs else None,
        "verdict": runs[-1].get("verdict") if runs else None,
    }


def main():
    o = _parse()
    arm = next(x for x in bpy.data.objects if x.type == "ARMATURE")
    meshes = [x for x in bpy.context.view_layer.objects if x is not None and x.type == "MESH"]
    xs = ps.parse_range(o.x, (-60, 60, 30))
    zs = ps.parse_range(o.z, (-60, 60, 30))
    budgets = [int(v) for v in o.budgets.split(",") if str(v).strip()]
    modes = [m.strip().lower() for m in o.modes.split(",") if m.strip()]
    limits = {"skin": 2.0, "hair": 3.0, "cloth": 3.0}
    runs = {}
    fingerprints = set()
    tasks = []
    for budget in budgets:
        for mode in modes:
            key = "%s:%d" % (mode, budget)
            runs[key] = []
            rp = 0 if mode == "coarse" else max(1, budget)
            strategy = "legacy" if mode == "coarse" else mode
            tasks.append((key, mode, budget, rp, strategy))
    n_reps = max(1, int(o.reps))
    t_all = time.perf_counter()
    for rep_idx in range(n_reps):
        seq = tasks if rep_idx % 2 == 0 else list(reversed(tasks))
        for key, mode, budget, rp, strategy in seq:
            stats = {}
            t0 = time.perf_counter()
            rows = ps.sweep(arm, meshes, [o.bone], xs, zs, refine=rp,
                            refine_mode=strategy, limits=limits, stats=stats)
            wall = time.perf_counter() - t0
            worst, verdict = ps.verdict(rows, limits)
            mx = max((w["p999"] for w in worst.values() if w), default=0.0)
            rec = dict(stats)
            rec["wall_s"] = round(wall, 4)
            rec["worst_p999"] = round(mx, 4)
            rec["verdict"] = verdict
            runs[key].append(rec)
            if budget == 36 and mode in ("legacy", "risk", "sobol", "direct", "uniform"):
                fingerprints.add((round(mx, 4), verdict))
    out = {
        "bone": o.bone, "x": xs, "z": zs, "budgets": budgets,
        "reps": int(o.reps), "asset_loaded_once": True,
        "wall_total_s": round(time.perf_counter() - t_all, 2),
        "fingerprints_36": sorted([list(x) for x in fingerprints]),
        "results": {k: _summary(v) for k, v in runs.items()},
    }
    write_json(o.out, out)
    for k, v in out["results"].items():
        print("BENCH %-12s p50=%.3fs p95=%.3fs cold=%.3fs poses=%s dup=%s worst=%s"
              % (k, v["total_s_p50"] or 0, v["total_s_p95"] or 0,
                 v["cold_total_s"] or 0, v["poses_scanned"], v["duplicate_eval_count"],
                 v["worst_p999"]))
    print("BENCH json → %s total %.1fs" % (o.out, out["wall_total_s"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
