# -*- coding: utf-8 -*-
"""纯 Python 合成风险场对照：粗网格 / Uniform / Legacy / Risk V2 / Sobol / DIRECT。

    python3 bind/pose_search_fields_bench.py --budgets 16,32,36,64,128 --out /tmp/fields.json

风险场模拟单骨双轴姿态空间里的读数（不是真实资产测量热图）。每个场同时定义
skin/hair/cloth 三个类别的 p99.9 读数；五档预算均以 24 个粗格姿态为共享初始证据，
所有额外规划/求值姿态都计入预算。指标：
  - cap_R：搜索所得最大相对读数 / 5°密集参考最大相对读数；
  - recall：密集参考中超过门限的类别，搜索后同样超过门限的比例；
  - first_fail：首次发现任一失败类别时的累计姿态数（未发现为 null）。
"""
import argparse
import json
import math
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from core.sweep import (  # noqa: E402
    direct_next_points, refine_plan, refine_plan_risk, sobol_refine_plan,
    uniform_refine_plan, verdict,
)

XS = [-60, -30, 0, 30, 60]
COARSE = [(x, z) for x in XS for z in XS if not (x == 0 and z == 0)]
LIMITS = {"skin": 2.0, "hair": 3.0, "cloth": 3.0}
SPIKES = {"skin": 0.005, "hair": 0.005, "cloth": 0.005}


def gauss(amp, cx, cz, sx):
    return lambda x, z: 1.0 + amp * math.exp(-((x - cx) ** 2 + (z - cz) ** 2) / (2.0 * sx * sx))


def ridge(amp, sx):
    return lambda x, z: 1.0 + amp * math.exp(-((x - z) ** 2) / (2.0 * sx * sx))


FIELDS = {
    "corner_boundary": {"cloth": gauss(4.0, 60, 60, 12)},
    "interior_isolated": {"cloth": gauss(4.0, 15, 15, 10)},
    "narrow_ridge": {"cloth": ridge(4.0, 4.0)},
    "multi_peak": {
        "skin": gauss(1.6, -45, 45, 14),
        "hair": gauss(2.8, 45, -45, 14),
        "cloth": gauss(2.8, 15, 15, 12),
    },
}


def row(bone, x, z, c, v, spike=0.0):
    return {"bone": bone, "x": x, "z": z, "p999": round(float(v), 5),
            "ratio": round(float(v), 5), "class": c, "part": "p_" + c,
            "spike_rate": spike, "abs_p999_mm": max(0.0, v - 1.0) * 100.0,
            "spikes": int(spike * 1000), "n": 1000}


def eval_pose(field, bone, x, z):
    return [row(bone, x, z, c, fn(x, z)) for c, fn in field.items()]


def coarse_rows(field, bone="b"):
    out = []
    for x, z in COARSE:
        out += eval_pose(field, bone, x, z)
    return out


def _fail_set(rows):
    worst, _v = verdict(rows, LIMITS)
    return {c for c, w in worst.items() if w and w["p999"] > LIMITS[c]}


def dense_ref(field, bone="b"):
    rows = []
    for x in range(-60, 61, 5):
        for z in range(-60, 61, 5):
            rows += eval_pose(field, bone, x, z)
    worst, _ = verdict(rows, LIMITS)
    return {c: (w["p999"] if w else 0.0) for c, w in worst.items()}, _fail_set(rows)


def plan_points(strategy, rows, budget, bone="b"):
    if strategy in ("uniform", "sobol"):
        fn = uniform_refine_plan if strategy == "uniform" else sobol_refine_plan
        return fn(rows, XS, XS, max_points=budget)
    if strategy == "legacy":
        return refine_plan(rows, XS, XS, max_points=budget)
    if strategy == "risk":
        return refine_plan_risk(rows, XS, XS, max_points=budget, limits=LIMITS,
                                spike_limits=SPIKES)
    raise ValueError(strategy)


def run_one(field, strategy, budget, ablate=None, bone="b"):
    rows = coarse_rows(field, bone)
    eval_poses = 24
    fail_at = None
    if strategy == "coarse" or budget <= 0:
        pass
    elif strategy == "direct":
        for _ in range(budget):
            nxt = direct_next_points(rows, XS, XS, count=1, limits=LIMITS,
                                     spike_limits=SPIKES)
            if not nxt:
                break
            b, x, z = nxt[0]
            if any(r["bone"] == b and abs(r["x"] - x) < 1e-6 and abs(r["z"] - z) < 1e-6 for r in rows):
                break
            rows += eval_pose(field, b, x, z)
            eval_poses += 1
            if fail_at is None and _fail_set(rows):
                fail_at = eval_poses
    else:
        if strategy == "risk" and ablate:
            pts = refine_plan_risk(rows, XS, XS, max_points=budget, limits=LIMITS,
                                   spike_limits=SPIKES, **ablate)
        else:
            pts = plan_points(strategy, rows, budget, bone)
        for b, x, z in pts[:budget]:
            rows += eval_pose(field, b, x, z)
            eval_poses += 1
            if fail_at is None and _fail_set(rows):
                fail_at = eval_poses
    worst, v = verdict(rows, LIMITS)
    return {"worst": {c: (w["p999"] if w else 0.0) for c, w in worst.items()},
            "verdict": v, "fail_classes": sorted(_fail_set(rows)),
            "poses": eval_poses, "first_fail_pose": fail_at}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--budgets", default="16,32,36,64,128")
    ap.add_argument("--out", required=True)
    o = ap.parse_args()
    budgets = [int(v) for v in o.budgets.split(",") if v.strip()]
    strategies = ["coarse", "uniform", "legacy", "risk", "sobol", "direct"]
    ablations = {
        "risk_no_fair": {"fair_budget": False},
        "risk_no_spike": {"use_spike": False},
        "risk_no_gradient": {"use_gradient": False},
        "risk_no_explore": {"use_explore": False},
    }
    results = {}
    for fname, field in FIELDS.items():
        dworst, dfail = dense_ref(field)
        results[fname] = {"dense": {"worst": dworst, "fail_classes": sorted(dfail)}, "budgets": {}}
        for budget in budgets:
            bres = {}
            for strat in strategies:
                r = run_one(field, strat, budget)
                r["cap_R"] = round(max(r["worst"][c] / dworst[c] for c in LIMITS if dworst[c] > 0), 4)
                r["recall"] = round(len(set(r["fail_classes"]) & dfail) / max(len(dfail), 1), 4)
                bres[strat] = r
            for aname, kw in ablations.items():
                r = run_one(field, "risk", budget, ablate=kw)
                r["cap_R"] = round(max(r["worst"][c] / dworst[c] for c in LIMITS if dworst[c] > 0), 4)
                r["recall"] = round(len(set(r["fail_classes"]) & dfail) / max(len(dfail), 1), 4)
                bres[aname] = r
            results[fname]["budgets"][str(budget)] = bres
    out = {"tool": "pose_search_fields_bench", "grid": [-60, 60, 30], "coarse_poses": 24,
           "budgets_extra": budgets, "limits": LIMITS, "spike_limits": SPIKES,
           "fields": results}
    with open(o.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    for fname, fd in results.items():
        print("FIELD", fname, "dense_fail", fd["dense"]["fail_classes"])
        for budget in budgets:
            row = fd["budgets"][str(budget)]
            print("  B=%d " % budget + " ".join(
                "%s:R=%.3f,rec=%.2f,pos=%d" % (s, row[s]["cap_R"], row[s]["recall"], row[s]["poses"])
                for s in strategies))
    print("OUT", o.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
