# -*- coding: utf-8 -*-
"""buried_recheck_coverage.py — 埋入复采两段抽样区间的覆盖率审计（合成几何，只读）。

    python diagnostics/experiment/buried_recheck_coverage.py \
        --grid 0.02,0.03,0.04,0.045,0.05,0.055,0.06,0.075,0.1 --trials 100 \
        --json out.json --md out.md

## 审计什么

对每个**解析已知**的埋入面积占比 p（闭合立方盒 + 一张穿盒开放片，p = 盒内片宽 / 片总宽），
重复 trials 个随机种子跑生产 `core.buried_recheck.recheck`，统计：

- above / below / uncertain 三态频率；
- 第一段 Wilson 区间的实测覆盖率（名义 1 - STAGE_ALPHA = 97.5%）；
- 最终采用区间（第一段定论用 first，跨线后用 second）的覆盖率；
- 仅看「第一段跨线才进第二段」的子集，第二段区间的条件覆盖率
  —— 选择机制是否引入偏差，看这一列和 nominal 97.5% 的差；
- 同样本量（7200 点）单段估计（95% Wilson）的覆盖率与三态频率，作为不提前停的对照；
- wrong_decisive：真值 p<line 却判 above、p>line 却判 below、p=line 却作任何定论
  —— 这是两段 union bound 真正约束的量（<= ALPHA=5%）。

只跑合成几何与生产函数，不改生产常量、不写 reports/，precision/recall 不在此处计算。
"""
from __future__ import annotations

import os as _boot_os, sys as _boot_sys  # noqa: E402
_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _ROOT)

import argparse
import contextlib
import json
from collections import Counter
from pathlib import Path

import numpy as np

from core import buried_recheck as br  # noqa: E402
from core import buried_sheet as bs  # noqa: E402

EXPERIMENT = "buried_recheck_coverage"
DEFAULT_GRID = (0.02, 0.03, 0.035, 0.04, 0.045, 0.05, 0.055, 0.06, 0.075, 0.10)
SINGLE_STAGE_N = 7200   # = STAGE1_POINTS(2400) + STAGE2_POINTS(4800)


def synth_triangles(p, half=0.1):
    """闭合立方盒 + y=0 平面开放片；片在盒内的面积占比解析等于 p。"""
    c = [(-half, -half, -half), (half, -half, -half), (half, half, -half), (-half, half, -half),
         (-half, -half, half), (half, -half, half), (half, half, half), (-half, half, half)]
    quads = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)]
    box = []
    for a, b, cc, d in quads:
        pa, pb, pc, pd = (np.array(c[i - 1], float) for i in (a, b, cc, d))
        box.append(np.stack([pa, pb, pc]))
        box.append(np.stack([pa, pc, pd]))
    box = np.stack(box)
    width = 2 * half / float(p)   # 盒内 x 宽 2*half / 总宽 = p
    z = 0.05
    v0, v1, v2, v3 = ((x, 0.0, z0) for x, z0 in ((-width / 2, -z), (width / 2, -z),
                                                 (width / 2, z), (-width / 2, z)))
    sheet = np.array([[v0, v1, v2], [v0, v2, v3]], dtype=float)
    return sheet, box


@contextlib.contextmanager
def _seed_into(seed):
    """临时把 br.recheck 内部默认种子换成指定种子；退出恢复。"""
    orig = br.estimate

    def estimate(src, tri, occupancy, n=2400, seed=br.SEED, *, prefilter=True,
                 _orig=orig, _seed=int(seed), **kw):
        delta = int(seed) - int(br.SEED)
        return _orig(src, tri, occupancy, n=n, seed=_seed + delta,
                     prefilter=prefilter, **kw)

    br.estimate = estimate
    try:
        yield
    finally:
        br.estimate = orig


def audit(p, trials, *, line=0.05, seed0=1):
    p = float(p)
    sheet, box = synth_triangles(p)
    occ = lambda pts, tris: bs._points_in_closed_shell(pts, tris)
    statuses = Counter()
    s1_ok = s1_n = final_ok = 0
    reached = s2_ok = 0
    samples = 0
    wrong = single_wrong = 0
    single_status = Counter()
    single_ok = 0
    for i in range(int(trials)):
        seed = seed0 + i
        with _seed_into(seed):
            res = br.recheck(sheet, box, occ, line)
        status = res.get("status", "missing")
        statuses[status] += 1
        if (status == "above" and p <= line) or (status == "below" and p >= line):
            wrong += 1
        first = res.get("first")
        if first is not None:
            s1_n += 1
            s1_ok += int(first["low"] <= p <= first["high"])
        if "second" in res:
            reached += 1
            used = res["second"]
            s2_ok += int(used["low"] <= p <= used["high"])
        else:
            used = first
        if used is not None:
            final_ok += int(used["low"] <= p <= used["high"])
        samples += int(br.STAGE1_POINTS) + (int(br.STAGE2_POINTS) if "second" in res else 0)
        one = br.estimate(sheet, box, occ, n=SINGLE_STAGE_N, seed=seed, prefilter=False)
        one_status = br.interval_side(one["low"], one["high"], line)
        single_status[one_status] += 1
        if (one_status == "above" and p <= line) or (one_status == "below" and p >= line):
            single_wrong += 1
        single_ok += int(one["low"] <= p <= one["high"])
    return {
        "p": p, "trials": int(trials),
        "statuses": dict(sorted(statuses.items())),
        "stage1_coverage": (s1_ok / s1_n) if s1_n else None,
        "final_coverage": (final_ok / int(trials)) if trials else None,
        "wrong_decisive": wrong,
        "wrong_decisive_rate": (wrong / int(trials)) if trials else None,
        "stage2_conditional": {"reached": reached,
                               "coverage": (s2_ok / reached) if reached else None},
        "single_stage": {"n": SINGLE_STAGE_N,
                         "coverage": (single_ok / int(trials)) if trials else None,
                         "wrong_decisive": single_wrong,
                         "statuses": dict(sorted(single_status.items()))},
        "mean_samples": (samples / int(trials)) if trials else None,
    }


def to_markdown(doc):
    lines = ["# 埋入复采两段区间覆盖率审计（合成几何）", "",
             "- 实验入口：`diagnostics/experiment/buried_recheck_coverage.py`（只读，调用生产 `core.buried_recheck.recheck`）",
             "- 每段 Wilson 名义置信 %.1f%%（α=%.3g，两段 union bound 家族 95%%）；判定线 %.3g；每档 %d 个种子" % (
                 (1 - br.STAGE_ALPHA) * 100, br.STAGE_ALPHA, doc["line"], doc["trials"]),
             "- 单段对照组：同样本量 n=%d（= STAGE1 2400 + STAGE2 4800），95%% Wilson" % SINGLE_STAGE_N,
             "", "| 真值 p | above/below/uncertain | 错判(wrong_decisive) | 第一段覆盖 | 最终覆盖 | 进第二段 | 第二段条件覆盖 | 单段 7200 覆盖/错判 | 平均样点 |",
             "|---|---|---|---|---|---|---|---|---|"]
    for row in doc["rows"]:
        st = row["statuses"]
        fmt = lambda v: "-" if v is None else "%.1f%%" % (v * 100)
        lines.append("| %g%% | %d/%d/%d | %d | %s | %s | %d | %s | %s / %d | %.0f |" % (
            row["p"] * 100, st.get("above", 0), st.get("below", 0), st.get("uncertain", 0),
            row["wrong_decisive"], fmt(row["stage1_coverage"]), fmt(row["final_coverage"]),
            row["stage2_conditional"]["reached"], fmt(row["stage2_conditional"]["coverage"]),
            fmt(row["single_stage"]["coverage"]), row["single_stage"]["wrong_decisive"],
            row["mean_samples"] or 0))
    lines += ["", "- 三态由 `br.recheck` 的最终判词给出；above/below 各自可能来自第一段或第二段。",
              "- 第二段条件覆盖 = 只统计第一段跨线（进入第二段）的种子，看名义 97.5% 是否仍成立；这一列不是复采性能保证，真正的保证是错判率 ≤ 5%。",
              "- 单段 7200 是不提前停的对照：同样本量下不存在选择偏差，95% Wilson。", ""]
    return "\n".join(lines) + "\n"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="埋入复采两段区间覆盖率审计（合成几何，只读）")
    ap.add_argument("--grid", default=",".join("%g" % x for x in DEFAULT_GRID))
    ap.add_argument("--trials", type=int, default=100)
    ap.add_argument("--line", type=float, default=bs.BURIED_MIN_FRAC)
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    a = ap.parse_args(argv)
    grid = [float(x) for x in a.grid.split(",") if x.strip()]
    rows = [audit(p, a.trials, line=a.line) for p in grid]
    doc = {"experiment": EXPERIMENT, "version": 1, "line": a.line, "trials": a.trials,
           "nominal": 1 - br.STAGE_ALPHA, "familywise": 1 - br.ALPHA,
           "error_bound": br.ALPHA, "policy": br.INTERVAL_POLICY,
           "single_stage_n": SINGLE_STAGE_N, "rows": rows}
    if a.json:
        from proc_io import write_json
        write_json(a.json, doc, indent=1)
        print("json → %s" % a.json)
    if a.md:
        Path(a.md).write_text(to_markdown(doc), encoding="utf-8")
        print("md → %s" % a.md)
    for r in rows:
        print("p=%-5g %s wrong=%d s1=%.2f final=%.2f cond=%s single=%.2f" % (
            r["p"], r["statuses"], r["wrong_decisive"], r["stage1_coverage"] or 0, r["final_coverage"] or 0,
            "-" if r["stage2_conditional"]["coverage"] is None else "%.2f" % r["stage2_conditional"]["coverage"],
            r["single_stage"]["coverage"] or 0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())