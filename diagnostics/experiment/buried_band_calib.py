# -*- coding: utf-8 -*-
"""buried_band_calib.py — 埋入复采候选下沿 `BURIED_RECHECK_MIN_FRAC` 的标定实验入口（只读）。

    python diagnostics/experiment/buried_band_calib.py <a.obj> [b.glb ...] \
        --bounds 0,0.01,0.02,0.03,0.04,0.05,0.075,0.10 --seeds 66137,1,2 \
        --reference-density 4 --json out.json --md out.md

或从既有 g1gate 报告反查资产：

    python diagnostics/experiment/buried_band_calib.py \
        --from-reports <rigcheck-reports/gate> --asset-root <AI-3d-model-library> ...

## 做法

- 每个白模只解析一次几何（OBJ 走 mesh_topology + part_peek；GLB 走 part_peek.load_mesh），
  然后对每个候选下沿在同一进程内临时改 `core.buried_sheet.BURIED_RECHECK_MIN_FRAC` 与
  `tools.gate.g1gate` 的同名常量，调用生产 `_shell_rows(..., buried_area_recheck=True)`；
  跑完原样恢复（含 `buried_recheck.estimate`）。
- 下沿 ≥ `BURIED_MIN_FRAC`（5%）时候选带 [lower, 5%) 为空，记录 `band_empty` 而不造候选。
- 每个 (资产 × 下沿 × 种子) 记录：候选对数、实际复采对数、各状态计数、绕数工作量与耗时。
- 换种子重复测「近线判词稳定性」；另加一组高密度参考测量（阶段点数 ×N、绕数预算 ×N）看状态一致性。
- **precision / recall 需要人工真值标注（T/A/?）才能计算，本入口输出 null 并标明待标注。**
- 只写 --json/--md 指定文件，不写 reports/ 生产读数、不改闸门阈值或判词。
"""
from __future__ import annotations

import os as _boot_os, sys as _boot_sys  # noqa: E402
_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _ROOT)

import argparse
import contextlib
import json
import time
from collections import Counter
from pathlib import Path

from core import buried_recheck as br  # noqa: E402
from core import buried_sheet as bs  # noqa: E402
from core import mesh_topology, part_peek  # noqa: E402
from tools.gate import g1gate  # noqa: E402

EXPERIMENT = "buried_band_calib"
DEFAULT_BOUNDS = (0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.075, 0.10)
DEFAULT_SEEDS = (66137,)
GROUND_TRUTH_NOTE = "需要人工真值标注（T/A/?）才能计算；本实验只测机制读数，不冒充准确率"


def _key(bound):
    return "%g" % round(float(bound), 6)


def parse_bounds(text):
    return tuple(float(x) for x in str(text).split(",") if x.strip())


def parse_seeds(text):
    return tuple(int(x) for x in str(text).split(",") if x.strip())


def _load_geometry(path):
    path = str(path)
    if path.lower().endswith(".glb"):
        mesh = part_peek.load_mesh(path)
        _, xyz, faces = mesh
        pa = part_peek.analyze(path, vertex_maps=True, mesh=mesh)
        return pa, list(zip(*xyz)), faces
    topo = mesh_topology.build(path)
    pa = part_peek.analyze(path, vertex_maps=True, topo=topo, with_bowtie=False)
    return pa, topo.coords, topo.faces


@contextlib.contextmanager
def _patched_environment(bound, seed, density):
    """临时改生产同一条路径的读数常量；退出时无条件恢复。"""
    orig = (bs.BURIED_RECHECK_MIN_FRAC, g1gate.BURIED_RECHECK_MIN_FRAC,
            g1gate.BURIED_RECHECK_MAX_WORK, br.STAGE1_POINTS, br.STAGE2_POINTS, br.estimate)
    d = max(1, int(density))
    bs.BURIED_RECHECK_MIN_FRAC = float(bound)
    g1gate.BURIED_RECHECK_MIN_FRAC = float(bound)
    g1gate.BURIED_RECHECK_MAX_WORK = orig[2] * d
    br.STAGE1_POINTS = orig[3] * d
    br.STAGE2_POINTS = orig[4] * d
    if seed is not None:
        def estimate(src, tri, occupancy, n=2400, seed=br.SEED, *, prefilter=True,
                     _seed=int(seed), _orig=orig[5], **kw):
            delta = int(seed) - int(br.SEED)
            return _orig(src, tri, occupancy, n=n, seed=_seed + delta,
                         prefilter=prefilter, **kw)
        br.estimate = estimate
    try:
        yield
    finally:
        (bs.BURIED_RECHECK_MIN_FRAC, g1gate.BURIED_RECHECK_MIN_FRAC,
         g1gate.BURIED_RECHECK_MAX_WORK, br.STAGE1_POINTS, br.STAGE2_POINTS, br.estimate) = orig


def run_case(pa, coords, faces, *, asset, bound, seed, density=1, kind="sweep"):
    started = time.perf_counter()
    with _patched_environment(bound, seed, density):
        diag = g1gate._shell_rows(pa, coords, faces, [], buried_area_recheck=True)
    seconds = time.perf_counter() - started
    diag = diag or {}
    pairs = diag.get("pairs") or []
    compact = [{
        "source_part": p.get("source_part"),
        "target_shell": p.get("target_shell"),
        "baseline_fraction": p.get("baseline_fraction"),
        "status": p.get("status"),
    } for p in pairs]
    return {
        "asset": str(asset), "kind": kind, "bound": float(bound), "seed": seed,
        "density": int(density), "band_empty": float(bound) >= bs.BURIED_MIN_FRAC,
        "candidates": diag.get("candidates", 0), "omitted_pairs": diag.get("omitted_pairs", 0),
        "budget_skipped": diag.get("budget_skipped", 0), "exec": diag.get("exec"),
        "source_exec": diag.get("source_exec"), "work_used": diag.get("work_used", 0),
        "work_limit": diag.get("work_limit"),
        "seconds": round(seconds, 4),
        "statuses": dict(sorted(Counter(p.get("status") for p in pairs).items())),
        "pairs": compact,
    }


def run_file(path, bounds=DEFAULT_BOUNDS, seeds=DEFAULT_SEEDS, reference_density=4,
             reference_bound=None):
    path = str(path)
    pa, coords, faces = _load_geometry(path)
    rows = []
    for bound in bounds:
        for seed in seeds:
            rows.append(run_case(pa, coords, faces, asset=path, bound=bound, seed=seed,
                                 density=1, kind="sweep"))
    if reference_density and int(reference_density) > 1:
        bound = float(bs.BURIED_RECHECK_MIN_FRAC if reference_bound is None else reference_bound)
        rows.append(run_case(pa, coords, faces, asset=path, bound=bound,
                             seed=seeds[0] if seeds else None,
                             density=int(reference_density), kind="reference"))
    return rows


def assets_from_reports(reports_dir, asset_root=None):
    """从 g1gate 报告目录反查资产路径；返回 (存在路径列表, 缺失列表)。"""
    paths, missing = set(), []
    for report in sorted(Path(reports_dir).glob("**/*_g1gate.json")):
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        rel = data.get("file")
        if not rel:
            continue
        candidate = Path(asset_root, rel) if asset_root else Path(rel)
        if candidate.exists():
            paths.add(str(candidate))
        else:
            missing.append(rel)
    return sorted(paths), missing


def _pair_map(row):
    return {(p["source_part"], p["target_shell"]): p["status"] for p in row.get("pairs") or []}


def _seed_stability(rows):
    groups = {}
    for r in rows:
        if r.get("kind") == "sweep" and "error" not in r:
            groups.setdefault((r["asset"], r["bound"]), []).append(r)
    compared = stable = 0
    decision_groups = decision_stable = 0
    for (_asset, _bound), group in groups.items():
        seeds = {r["seed"] for r in group}
        if len(seeds) < 2:
            continue
        maps = [_pair_map(r) for r in group]
        keys = set().union(*[set(m) for m in maps]) if maps else set()
        for key in keys:
            seen = {m.get(key) for m in maps}
            compared += 1
            if len(seen) == 1:
                stable += 1
        above = {any(p.get("status") == "above" for p in (r.get("pairs") or [])) for r in group}
        decision_groups += 1
        if len(above) == 1:
            decision_stable += 1
    return {
        "groups": decision_groups,
        "pairs_compared": compared,
        "pairs_stable": stable,
        "pair_status_stable_fraction": (stable / compared) if compared else None,
        "asset_above_decision_stable_fraction": (decision_stable / decision_groups) if decision_groups else None,
    }


def summarize(rows, bounds=DEFAULT_BOUNDS, seeds=DEFAULT_SEEDS):
    out_bounds = {}
    sweep = [r for r in rows if r.get("kind") == "sweep" and "error" not in r]
    for bound in bounds:
        rs = [r for r in sweep if abs(r["bound"] - float(bound)) < 1e-12]
        assets = sorted({r["asset"] for r in rs})
        with_cand = sorted({r["asset"] for r in rs if r.get("candidates", 0) > 0})
        with_above = sorted({r["asset"] for r in rs
                             if any(p.get("status") == "above" for p in r.get("pairs") or [])})
        statuses = Counter()
        for r in rs:
            statuses.update(r.get("statuses") or {})
        seconds = [r.get("seconds", 0.0) for r in rs]
        out_bounds[_key(bound)] = {
            "bound": float(bound),
            "band_empty": float(bound) >= bs.BURIED_MIN_FRAC,
            "runs": len(rs), "assets": len(assets),
            "assets_with_candidates": len(with_cand),
            "candidate_trigger_rate": (len(with_cand) / len(assets)) if assets else None,
            "assets_with_above": len(with_above),
            "above_trigger_rate": (len(with_above) / len(assets)) if assets else None,
            "candidates": sum(r.get("candidates", 0) for r in rs),
            "omitted_pairs": sum(r.get("omitted_pairs", 0) for r in rs),
            "sweep_pairs": sum(len(r.get("pairs") or []) for r in rs),
            "budget_skipped": sum(r.get("budget_skipped", 0) for r in rs),
            "work_used": sum(r.get("work_used", 0) for r in rs),
            "seconds": {"total": round(sum(seconds), 3),
                        "mean": round(sum(seconds) / len(seconds), 4) if seconds else None,
                        "max": round(max(seconds), 4) if seconds else None},
            "statuses": dict(sorted(statuses.items())),
            "seed_stability": _seed_stability(rs),
        }
    ref_rows = [r for r in rows if r.get("kind") == "reference" and "error" not in r]
    compared = agree = 0
    for ref in ref_rows:
        base = next((r for r in sweep if r["asset"] == ref["asset"] and r["bound"] == ref["bound"]
                     and r["seed"] == ref["seed"] and r.get("density") == 1), None)
        if base is None:
            continue
        a, b = _pair_map(base), _pair_map(ref)
        for key in set(a) & set(b):
            compared += 1
            agree += int(a[key] == b[key])
    return {
        "bounds": out_bounds,
        "seed_stability": _seed_stability(sweep),
        "reference": {
            "density": ref_rows[0]["density"] if ref_rows else None,
            "runs": len(ref_rows),
            "agreement": {"compared_pairs": compared, "agree_pairs": agree,
                          "fraction": (agree / compared) if compared else None},
            "statuses": dict(sorted(sum((Counter(r.get("statuses") or {}) for r in ref_rows),
                                        Counter()).items())),
        },
        "ground_truth": {"precision": None, "recall": None, "note": GROUND_TRUTH_NOTE},
    }


def to_markdown(doc):
    s = doc["summary"]
    lines = ["# 埋入复采候选下沿标定实验", "",
             "- 实验入口：`diagnostics/experiment/buried_band_calib.py`（只读，改生产同一条路径的常量后恢复）",
             "- 生产阈值：`BURIED_MIN_FRAC = %.3g`，`BURIED_RECHECK_MIN_FRAC = %.3g`，每模型最多 %s 对" % (
                 doc["production"]["buried_min_frac"], doc["production"]["recheck_min_frac"],
                 doc["production"]["max_pairs"]),
             "- 资产数：%d；种子：%s；参考组密度：×%s" % (
                 doc["assets_count"], ", ".join(str(x) for x in doc["seeds"]),
                 s["reference"]["density"]),
             "", "| 下沿 | 候选触发率 | above 触发率 | 候选对 | 实际复采 | above/below/uncertain | 预算跳过 | 耗时合计 s |",
             "|---|---|---|---|---|---|---|---|"]
    for key, row in s["bounds"].items():
        pct = "%g%%" % (row["bound"] * 100)
        st = row["statuses"]
        lines.append("| %s | %s | %s | %d | %d | %d/%d/%d | %d | %.2f |" % (
            pct,
            "-" if row["candidate_trigger_rate"] is None else "%.1f%%" % (row["candidate_trigger_rate"] * 100),
            "-" if row["above_trigger_rate"] is None else "%.1f%%" % (row["above_trigger_rate"] * 100),
            row["candidates"], row["sweep_pairs"],
            st.get("above", 0), st.get("below", 0), st.get("uncertain", 0),
            row["budget_skipped"], row["seconds"]["total"]))
    lines += ["", "- 下沿 ≥ 5% 的档位在现行 [下沿, 5%) 候选带下为空带，候选数恒为 0（`band_empty`），不代表检测结论。",
              "- 近线判词稳定性（跨种子）：%s；对子级状态一致率 %s" % (
                  s["seed_stability"]["groups"],
                  "-" if s["seed_stability"]["pair_status_stable_fraction"] is None
                  else "%.1f%%" % (s["seed_stability"]["pair_status_stable_fraction"] * 100)),
              "- 高密度参考组一致率：%s（比较 %d 对）" % (
                  "-" if s["reference"]["agreement"]["fraction"] is None
                  else "%.1f%%" % (s["reference"]["agreement"]["fraction"] * 100),
                  s["reference"]["agreement"]["compared_pairs"]),
              "- precision / recall：null（%s）" % s["ground_truth"]["note"], ""]
    if doc.get("errors"):
        lines.append("## 读取失败")
        lines.append("")
        for e in doc["errors"]:
            lines.append("- %s：%s" % (e.get("asset"), e.get("error")))
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="埋入复采候选下沿标定实验（只读）")
    ap.add_argument("paths", nargs="*", help="白模 OBJ/GLB 路径")
    ap.add_argument("--from-reports", default=None, help="从 g1gate 报告目录反查资产 file 字段")
    ap.add_argument("--asset-root", default=None, help="与 --from-reports 搭配：资产根（含 rigcheck-assets/）")
    ap.add_argument("--bounds", default=",".join("%g" % b for b in DEFAULT_BOUNDS))
    ap.add_argument("--seeds", default=",".join(str(s) for s in DEFAULT_SEEDS))
    ap.add_argument("--reference-density", type=int, default=4)
    ap.add_argument("--reference-bound", type=float, default=None)
    ap.add_argument("--limit", type=int, default=0, help="只取前 N 个资产（冒烟用）")
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    a = ap.parse_args(argv)

    bounds, seeds = parse_bounds(a.bounds), parse_seeds(a.seeds)
    paths = [str(Path(p)) for p in a.paths]
    missing = []
    if a.from_reports:
        found, missing = assets_from_reports(a.from_reports, a.asset_root)
        paths += found
    assets = sorted(dict.fromkeys(paths))
    if a.limit:
        assets = assets[:a.limit]
    if not assets:
        print("没有可用资产（%d 个报告路径缺失）" % len(missing))
        return 2

    rows, errors = [], []
    for path in assets:
        try:
            rows.extend(run_file(path, bounds=bounds, seeds=seeds,
                                 reference_density=a.reference_density,
                                 reference_bound=a.reference_bound))
        except Exception as exc:  # 单个坏资产不拖垮整轮实验
            errors.append({"asset": path, "error": "%s: %s" % (type(exc).__name__, exc)})
            print("读取失败 %s：%s: %s" % (path, type(exc).__name__, exc))

    doc = {
        "experiment": EXPERIMENT, "version": 1,
        "assets": assets, "assets_count": len(assets), "bounds": list(bounds),
        "seeds": list(seeds), "missing_reports": missing, "errors": errors,
        "production": {"buried_min_frac": bs.BURIED_MIN_FRAC,
                       "recheck_min_frac": bs.BURIED_RECHECK_MIN_FRAC,
                       "max_pairs": g1gate.BURIED_RECHECK_MAX_PAIRS,
                       "max_work": g1gate.BURIED_RECHECK_MAX_WORK,
                       "stage1_points": br.STAGE1_POINTS, "stage2_points": br.STAGE2_POINTS},
        "results": rows,
    }
    doc["summary"] = summarize(rows, bounds=bounds, seeds=seeds)
    if a.json:
        from proc_io import write_json
        write_json(a.json, doc, indent=1)
        print("json → %s" % a.json)
    if a.md:
        Path(a.md).write_text(to_markdown(doc), encoding="utf-8")
        print("md → %s" % a.md)
    s = doc["summary"]
    for key, row in s["bounds"].items():
        print("%-6s cands=%d pairs=%d statuses=%s" % (key, row["candidates"], row["sweep_pairs"], row["statuses"]))
    print("assets=%d rows=%d errors=%d" % (len(assets), len(rows), len(errors)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())