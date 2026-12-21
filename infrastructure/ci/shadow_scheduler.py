# -*- coding: utf-8 -*-
"""shadow_scheduler.py — 基于 RepoFacts 的资源画像与影子调度预测。

影子调度只生成预测与对照报告，绝不改变正式 CI 的测试范围：
正式 CI 仍然完整执行原有测试集，本模块只回答「如果按 L0–L4 预测执行，
会覆盖完整执行的哪些测试、漏掉哪些失败、预计花多少成本」。

实现边界：
- 静态依赖图只用于分层预测，不能直接决定跳过测试；
- 资源画像缺失的历史字段保持 None，不用常量伪造 p50/p95/failure_rate；
- 预测范围过宽是允许的，保守回退（infrastructure/等变化）必须覆盖全量。
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402
_boot_sys.path.insert(0, _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__)))))

from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, write_json  # noqa: E402

import argparse
from pathlib import Path

from infrastructure.ci import repo_facts as RF

FAST_THRESHOLD_S = 0.75


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    if value != value or value in (float("inf"), float("-inf")) or value < 0:
        return None
    return value


def build_resource_profiles(snapshot: dict, history: dict | None = None) -> dict:
    """合并快照资源画像与可选历史样本，返回按测试文件可查询的资源画像。

    history 形状：{"tests": {test_path: {duration_p50, duration_p95,
    failure_rate, last_success, timeout_seconds, resource_class}}}
    也可直接传 {test_path: {...}}。缺失字段为 None 或由 duration_weight 派生，
    并标记 history_backed 以区分实测与估算。
    """
    raw_profiles = snapshot.get("resource_profile") or {}
    test_catalog = snapshot.get("tests") or {}
    hist = (history or {}).get("tests", history or {}) if isinstance(history, dict) else {}
    out = {}
    for test in sorted(test_catalog):
        base = raw_profiles.get(test) if isinstance(raw_profiles.get(test), dict) else {}
        h = hist.get(test) if isinstance(hist, dict) and isinstance(hist.get(test), dict) else {}
        weight = _num(base.get("duration_weight")) or 0.0
        p50 = _num(h.get("duration_p50"))
        if p50 is None:
            p50 = weight
        p95 = _num(h.get("duration_p95"))
        if p95 is None:
            p95 = p50
        failure_rate = _num(h.get("failure_rate"))
        if failure_rate is not None and failure_rate > 1.0:
            failure_rate = failure_rate / 100.0
        timeout = _num(h.get("timeout_seconds"))
        tinfo = test_catalog.get(test) if isinstance(test_catalog.get(test), dict) else {}
        requires_blender = bool(base.get("requires_blender") or tinfo.get("requires_blender"))
        resource_class = h.get("resource_class") or base.get("resource_class")
        if resource_class not in ("light", "heavy"):
            resource_class = "heavy" if requires_blender else "light"
        out[test] = {
            "test": test,
            "duration_p50": round(p50, 4),
            "duration_p95": round(p95, 4),
            "duration_weight": round(weight, 4),
            "failure_rate": round(failure_rate, 4) if failure_rate is not None else None,
            "last_success": h.get("last_success"),
            "requires_blender": requires_blender,
            "resource_class": resource_class,
            "timeout_seconds": int(timeout) if timeout is not None else None,
            "history_backed": bool(h),
        }
    return out


def _norm_changed(snapshot: dict, changed_paths) -> list[str]:
    root = snapshot.get("root") or ""
    return sorted({RF._norm_rel(p, root) for p in (changed_paths or []) if str(p).strip()})


def _direct_tests(snapshot: dict, changed: list[str]) -> list[str]:
    tests = set(snapshot.get("tests") or {})
    rev = (snapshot.get("graph") or {}).get("reverse") or {}
    hit = set(tests) & set(changed)
    for rel in changed:
        hit.update(tests & set(rev.get(rel) or []))
    return sorted(hit)


def _profile(profiles: dict, test: str) -> dict:
    p = profiles.get(test)
    return p if isinstance(p, dict) else {}


def _layer(profiles: dict, tests: list[str]) -> dict:
    ordered = sorted(set(tests))
    cost = sum((_profile(profiles, t).get("duration_p50") or 0.0) for t in ordered)
    return {
        "tests": ordered,
        "count": len(ordered),
        "predicted_cost_s": round(cost, 3),
        "heavy_count": sum(1 for t in ordered if _profile(profiles, t).get("resource_class") == "heavy"),
    }


def build_shadow_schedule(snapshot: dict, changed_paths, history: dict | None = None,
                          *, fast_threshold_s: float = FAST_THRESHOLD_S) -> dict:
    """生成 L0–L4 影子预测集；不修改正式 CI 的测试选择。"""
    if not isinstance(snapshot, dict) or not snapshot.get("snapshot_id"):
        raise ValueError("影子调度需要带 snapshot_id 的 RepoFacts 快照")
    profiles = build_resource_profiles(snapshot, history)
    all_tests = sorted(snapshot.get("tests") or {})
    changed = _norm_changed(snapshot, changed_paths)
    impact = RF.impacted_tests(snapshot, changed)
    direct = _direct_tests(snapshot, changed)
    fallback = bool(impact.get("all_tests"))
    l0 = [t for t in all_tests
          if profiles[t]["resource_class"] == "light"
          and not profiles[t]["requires_blender"]
          and profiles[t]["duration_p50"] <= float(fast_threshold_s)]
    l1 = all_tests if fallback else direct
    l2 = list(impact.get("affected_tests") or [])
    l3 = [t for t in all_tests if not profiles[t]["requires_blender"]]
    l4 = list(all_tests)
    layers = {
        "L0": _layer(profiles, l0),
        "L1": _layer(profiles, l1),
        "L2": _layer(profiles, l2),
        "L3": _layer(profiles, l3),
        "L4": _layer(profiles, l4),
    }
    affected = set(impact.get("affected_tests") or [])
    risk = {
        "changed_files": len(changed),
        "affected_modules": len(impact.get("affected_modules") or []),
        "affected_tests": len(affected),
        "affected_ratio": round(len(affected) / len(all_tests), 4) if all_tests else 0.0,
        "heavy_affected": sum(1 for t in affected if _profile(profiles, t).get("resource_class") == "heavy"),
        "full_fallback": fallback,
        "coverage_confidence": impact.get("coverage_confidence"),
    }
    return {
        "schema": "shadow-schedule/v1",
        "shadow_only": True,
        "official_coverage_unchanged": True,
        "snapshot_id": snapshot.get("snapshot_id"),
        "root": snapshot.get("root"),
        "changed": changed,
        "resource_profiles": profiles,
        "layers": layers,
        "risk": risk,
        "reasons": list(impact.get("reasons") or []),
    }


def normalize_actual(actual, snapshot: dict | None = None, root=None) -> dict:
    """兼容 testrun JSON 报告与简化 {'executed': [...], 'failed': [...]} 输入。"""
    profiles = snapshot.get("resource_profile") if isinstance(snapshot, dict) else {}
    known = set(profiles or {})
    by_name = {}
    for t in known:
        by_name.setdefault(Path(t).name, t)

    def _test_rel(name):
        txt = str(name).replace("\\", "/")
        if txt in known:
            return txt
        base = Path(txt).name
        if base in by_name:
            return by_name[base]
        if "/" not in txt:
            return f"tests/{txt}"
        return txt

    if isinstance(actual, (list, tuple, set)):
        executed = sorted({_test_rel(x) for x in actual})
        return {"executed": executed, "required": list(executed), "failed": [], "duration_s": None}
    if not isinstance(actual, dict):
        raise ValueError("actual 必须是测试列表或报告字典")
    executed = actual.get("executed")
    failed = actual.get("failed")
    if executed is None and isinstance(actual.get("report"), list):
        rows = [r for r in actual["report"] if isinstance(r, dict) and r.get("file")]
        executed = [_test_rel(r["file"]) for r in rows]
        failed = [_test_rel(r["file"]) for r in rows
                  if str(r.get("status") or "").upper() in ("FAIL", "ERROR")]
    executed = sorted({_test_rel(x) for x in (executed or [])})
    failed = sorted({_test_rel(x) for x in (failed or [])})
    required = actual.get("required")
    required = sorted({_test_rel(x) for x in required}) if required is not None else list(executed)
    return {
        "executed": executed,
        "required": required,
        "failed": failed,
        "duration_s": _num(actual.get("duration_s")),
    }


def compare_shadow_and_actual(schedule: dict, actual, root=None) -> dict:
    """对照影子预测与实际完整执行结果；coverage_recall 以完整执行必要测试为分母。"""
    snap = {"resource_profile": schedule.get("resource_profiles") or {}, "root": schedule.get("root")}
    act = normalize_actual(actual, snap, root=root)
    required = set(act["required"])
    executed = set(act["executed"])
    failed = set(act["failed"])
    layers = {}
    recall = {}
    for name, layer in (schedule.get("layers") or {}).items():
        pred = set(layer.get("tests") or [])
        covered = pred & required
        rec = round(len(covered) / len(required), 4) if required else None
        recall[name] = rec
        layers[name] = {
            "count": len(pred),
            "predicted_cost_s": layer.get("predicted_cost_s"),
            "covered_required": len(covered),
            "required_count": len(required),
            "coverage_recall": rec,
            "missing_required": sorted(required - pred),
            "extra_vs_executed": sorted(pred - executed),
            "failure_misses": sorted(failed - pred),
            "covered_failures": sorted(failed & pred),
        }
    return {
        "schema": "shadow-comparison/v1",
        "shadow_only": True,
        "official_coverage_unchanged": True,
        "snapshot_id": schedule.get("snapshot_id"),
        "changed": schedule.get("changed") or [],
        "actual": {
            "executed_count": len(executed),
            "required_count": len(required),
            "failed_count": len(failed),
            "duration_s": act.get("duration_s"),
        },
        "layers": layers,
        "coverage_recall": recall,
    }


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="RepoFacts 资源画像 + 影子调度（不改变正式 CI 范围）")
    ap.add_argument("--root", default=str(TOOL_REPO_ROOT))
    ap.add_argument("--snapshot", help="读取已有 RepoFacts 快照；缺省现建")
    ap.add_argument("--changed", action="append", default=[], help="变更文件相对路径，可重复")
    ap.add_argument("--history", help="可选历史画像 JSON 文件")
    ap.add_argument("--actual-json", help="可选 testrun 报告 JSON（用于预测/实际对照）")
    ap.add_argument("--out", help="输出对照 JSON 路径")
    ap.add_argument("--fast-threshold", type=float, default=FAST_THRESHOLD_S)
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    snapshot = RF.load_snapshot(args.snapshot) if args.snapshot else RF.build_snapshot(root)
    history = read_json(Path(args.history)) if args.history else None
    schedule = build_shadow_schedule(snapshot, args.changed, history,
                                     fast_threshold_s=args.fast_threshold)
    payload = schedule
    if args.actual_json:
        payload = compare_shadow_and_actual(schedule, read_json(Path(args.actual_json)), root=root)
    if args.out:
        write_json(Path(args.out), payload, indent=1)
    layers = (payload.get("layers") or {})
    summary = " ".join(f"{k}={v.get('count', v.get('covered_required'))}" for k, v in layers.items())
    print(f"SHADOW snapshot={schedule.get('snapshot_id')} changed={len(schedule.get('changed') or [])} {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
