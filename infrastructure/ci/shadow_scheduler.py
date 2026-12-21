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


def _history_confidence(*, backed: bool, p50, p95, sample_count, drift_ratio,
                        trend) -> str:
    """基于样本数、p95/p50 离散度与跨运行漂移给历史耗时标注可信度。"""
    if not backed:
        return "none"
    if p50 is None:
        return "low"
    if sample_count is not None and sample_count < 3:
        return "low"
    if trend == "growing" or (drift_ratio is not None and drift_ratio >= 1.5):
        return "low"
    if p50 > 0 and p95 is not None and p95 / p50 >= 2.5:
        return "low"
    if sample_count is None or sample_count < 5:
        return "medium"
    if p50 > 0 and p95 is not None and p95 / p50 >= 1.5:
        return "medium"
    return "high"


def _confidence_counts(profiles: dict) -> dict:
    counts = {"high": 0, "medium": 0, "low": 0, "none": 0}
    for prof in profiles.values():
        label = prof.get("history_confidence") if isinstance(prof, dict) else None
        if label not in counts:
            label = "none"
        counts[label] += 1
    return counts


def _profile_lane_summary(profiles: dict) -> dict:
    lanes = {
        "python": {"total": 0, "history_backed": 0, "history_duration": 0},
        "blender": {"total": 0, "history_backed": 0, "history_duration": 0},
    }
    for prof in profiles.values():
        if not isinstance(prof, dict):
            continue
        lane = "blender" if prof.get("requires_blender") else "python"
        item = lanes[lane]
        item["total"] += 1
        if prof.get("history_backed"):
            item["history_backed"] += 1
        if prof.get("duration_source") == "history":
            item["history_duration"] += 1
    return lanes


def _int_or_none(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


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
        p95 = _num(h.get("duration_p95"))
        duration_source = "history" if (p50 is not None or p95 is not None) else "weight_estimate"
        failure_rate = _num(h.get("failure_rate"))
        if failure_rate is not None and failure_rate > 1.0:
            failure_rate = failure_rate / 100.0
        timeout = _num(h.get("timeout_seconds"))
        sample_count = _num(h.get("sample_count"))
        drift_ratio = _num(h.get("duration_drift_ratio"))
        trend = h.get("duration_trend") or "unknown"
        if trend not in ("growing", "shrinking", "stable", "unknown"):
            trend = "unknown"
        backed = any(v is not None for v in (p50, p95, failure_rate))
        confidence = _history_confidence(
            backed=backed, p50=p50, p95=p95,
            sample_count=int(sample_count) if sample_count is not None else None,
            drift_ratio=drift_ratio, trend=trend)
        tinfo = test_catalog.get(test) if isinstance(test_catalog.get(test), dict) else {}
        requires_blender = bool(base.get("requires_blender") or tinfo.get("requires_blender"))
        resource_class = h.get("resource_class") or base.get("resource_class")
        if resource_class not in ("light", "heavy"):
            resource_class = "heavy" if requires_blender else "light"
        out[test] = {
            "test": test,
            "duration_estimate_s": round(weight, 4),
            "duration_p50": round(p50, 4) if p50 is not None else None,
            "duration_p95": round(p95, 4) if p95 is not None else None,
            "duration_source": duration_source,
            "failure_rate": round(failure_rate, 4) if failure_rate is not None else None,
            "last_success": h.get("last_success"),
            "requires_blender": requires_blender,
            "resource_class": resource_class,
            "timeout_seconds": int(timeout) if timeout is not None else None,
            "history_backed": backed,
            "history_sample_count": int(sample_count) if sample_count is not None else None,
            "duration_drift_ratio": round(drift_ratio, 4) if drift_ratio is not None else None,
            "duration_trend": trend,
            "history_confidence": confidence,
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


def _estimated_duration(profiles: dict, test: str) -> float:
    prof = _profile(profiles, test)
    p50 = _num(prof.get("duration_p50"))
    if p50 is not None:
        return p50
    return _num(prof.get("duration_estimate_s")) or 0.0


def _layer(profiles: dict, tests: list[str]) -> dict:
    ordered = sorted(set(tests))
    cost = sum(_estimated_duration(profiles, t) for t in ordered)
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
          and _estimated_duration(profiles, t) <= float(fast_threshold_s)]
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
        "params": {"fast_threshold_s": float(fast_threshold_s)},
        "reasons": list(impact.get("reasons") or []),
    }


def _complete_baseline(source) -> tuple[bool, list[str] | None]:
    """只接受显式标记 verified/is_verified=True 的完整测试基准。"""
    if not isinstance(source, dict):
        return False, None
    verified = bool(source.get("verified", source.get("is_verified", False)))
    required = source.get("required_tests", source.get("required"))
    if not isinstance(required, list) or not verified:
        return False, None
    return True, [str(x) for x in required]


def normalize_actual(actual, snapshot: dict | None = None, root=None,
                     complete_baseline=None) -> dict:
    """解析实际执行记录，严格区分 executed / skipped / unknown / failed。

    testrun 报告中的 PASS/FAIL/ERROR 才算 executed；SKIP/ENV 记 skipped，
    其余状态（如 TIMEOUT）记 unknown。没有经过确认的完整基准时 required 为 None，
    不会用本次 executed 冒充必要测试全集。
    """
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

    def _baseline_from(doc):
        if complete_baseline is not None:
            return _complete_baseline(complete_baseline)
        if isinstance(doc, dict):
            if doc.get("complete_baseline") is not None:
                return _complete_baseline(doc.get("complete_baseline"))
            if doc.get("baseline_verified") or doc.get("is_verified"):
                return _complete_baseline(doc)
        return False, None

    if isinstance(actual, (list, tuple, set)):
        executed = sorted({_test_rel(x) for x in actual})
        verified, required = _baseline_from({})
        return {
            "selected": list(executed), "executed": executed, "skipped": [],
            "unknown": [], "failed": [], "required": required,
            "baseline_verified": verified, "duration_s": None,
            "run_id": None, "attempt": None,
        }
    if not isinstance(actual, dict):
        raise ValueError("actual 必须是测试列表或报告字典")
    selected, executed, skipped, unknown = set(), set(), set(), set()
    failed = set()
    rows = actual.get("report")
    if isinstance(rows, list) and actual.get("executed") is None:
        for row in rows:
            if not isinstance(row, dict) or not row.get("file"):
                continue
            test = _test_rel(row["file"])
            selected.add(test)
            status = str(row.get("status") or "").upper()
            if status in ("PASS", "PASS_INLINE", "PASS_RETRY",
                          "FAIL", "ERROR", "KNOWN"):
                executed.add(test)
                if status in ("FAIL", "ERROR", "KNOWN"):
                    failed.add(test)
            elif status in ("SKIP", "ENV"):
                skipped.add(test)
            else:
                unknown.add(test)
    else:
        executed = {_test_rel(x) for x in (actual.get("executed") or [])}
        skipped = {_test_rel(x) for x in (actual.get("skipped") or [])}
        unknown = {_test_rel(x) for x in (actual.get("unknown") or [])}
        selected = {_test_rel(x) for x in (actual.get("selected") or [])} | executed | skipped | unknown
        failed = {_test_rel(x) for x in (actual.get("failed") or [])}
        failed &= executed
    verified, required = _baseline_from(actual)
    required = sorted({_test_rel(x) for x in required}) if required is not None else None
    return {
        "selected": sorted(selected),
        "executed": sorted(executed),
        "skipped": sorted(skipped),
        "unknown": sorted(unknown),
        "failed": sorted(failed),
        "required": required,
        "baseline_verified": verified,
        "duration_s": _num(actual.get("duration_s")),
        "run_id": _int_or_none(actual.get("run_id")),
        "attempt": _int_or_none(actual.get("attempt")),
    }


def combine_actual_records(records, *, run_id=None, attempt=None) -> dict:
    """把同一 run/attempt 的多个分片 testrun 报告合并成影子对照的实际集合。"""
    from infrastructure.ci import ci_history as CH

    selected, executed, skipped, unknown, failed = set(), set(), set(), set(), set()
    seen = set()
    total = 0.0
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
        rid = CH._to_int(meta.get("run_id"))
        att = CH._to_int(meta.get("attempt")) or 1
        if run_id is not None and rid != CH._to_int(run_id):
            continue
        if attempt is not None and att != CH._to_int(attempt):
            continue
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        shard = str(meta.get("shard") or "")
        for row in payload.get("report") or []:
            if not isinstance(row, dict):
                continue
            test = CH.row_test_path(row)
            if not test:
                continue
            key = (shard, test)
            if key in seen:
                continue
            seen.add(key)
            selected.add(test)
            status = str(row.get("status") or "").upper()
            kind = CH.classify_status(status)
            if kind == "executed":
                executed.add(test)
                skipped.discard(test)
                unknown.discard(test)
                if status in CH.FAILED:
                    failed.add(test)
                secs = row.get("_secs")
                if (isinstance(secs, (int, float)) and not isinstance(secs, bool)
                        and secs >= 0 and secs == secs):
                    total += float(secs)
            elif test not in executed:
                if kind == "skipped":
                    skipped.add(test)
                else:
                    skipped.discard(test)
                    unknown.add(test)
    return {
        "selected": sorted(selected),
        "executed": sorted(executed),
        "skipped": sorted(skipped),
        "unknown": sorted(unknown),
        "failed": sorted(failed),
        "duration_s": round(total, 4),
        "run_id": _int_or_none(run_id),
        "attempt": _int_or_none(attempt),
    }


def _same_run(act: dict, complete_baseline) -> bool | None:
    if not isinstance(complete_baseline, dict):
        return None
    a_rid = _int_or_none(act.get("run_id"))
    b_rid = _int_or_none(complete_baseline.get("run_id"))
    if a_rid is None or b_rid is None:
        return None
    a_att = _int_or_none(act.get("attempt")) or 1
    b_att = _int_or_none(complete_baseline.get("attempt")) or 1
    return a_rid == b_rid and a_att == b_att


MISS_REASON_TEXT = {
    "missing_profile": "缺少资源画像",
    "requires_blender": "需要 Blender 原生环境",
    "heavy_resource_class": "资源等级为 heavy",
    "above_fast_threshold": "估算耗时超过快测阈值",
    "not_selected": "其他条件未入选",
    "not_direct_dependency": "变更文件不是该测试的直接依赖",
    "not_in_affected_tests": "静态影响分析未波及该测试",
}


def _l0_membership(profiles: dict, test: str, threshold: float) -> tuple[bool, str | None]:
    """判断测试在给定快测阈值下能否进入 L0，并给出未入选原因。"""
    prof = _profile(profiles, test)
    if not prof:
        return False, "missing_profile"
    if prof.get("requires_blender"):
        return False, "requires_blender"
    if prof.get("resource_class") != "light":
        return False, "heavy_resource_class"
    if _estimated_duration(profiles, test) > float(threshold):
        return False, "above_fast_threshold"
    return True, None


def _tests_cost(profiles: dict, tests) -> float:
    return round(sum(_estimated_duration(profiles, t) for t in tests), 3)


def _failure_miss_attribution(schedule: dict, failed: set[str], threshold: float) -> dict:
    """给每个失败测试做漏检归因：哪一层最先覆盖它，更低层为什么没覆盖。

    只解释已有影子层的集合差异，不改变任何层的定义。
    """
    order = ("L0", "L1", "L2", "L3", "L4")
    raw_layers = schedule.get("layers") or {}
    sets = {n: set((raw_layers.get(n) or {}).get("tests") or []) for n in order}
    profiles = schedule.get("resource_profiles") or {}
    tests = []
    reason_counts = {n: {} for n in order[:4]}
    for test in sorted(failed):
        catching = [n for n in order if test in sets[n]]
        prof = _profile(profiles, test)
        reasons: dict[str, str] = {}
        if test not in sets["L0"]:
            _, why = _l0_membership(profiles, test, threshold)
            reasons["L0"] = why or "not_selected"
        if test not in sets["L1"]:
            reasons["L1"] = "not_direct_dependency"
        if test not in sets["L2"]:
            reasons["L2"] = "not_in_affected_tests"
        if test not in sets["L3"]:
            reasons["L3"] = "requires_blender" if prof.get("requires_blender") else "not_selected"
        for layer, why in reasons.items():
            bucket = reason_counts[layer]
            bucket[why] = bucket.get(why, 0) + 1
        tests.append({
            "test": test,
            "first_catching_layer": catching[0] if catching else None,
            "catching_layers": catching,
            "missed_layers": [n for n in order[:4] if test not in sets[n]],
            "miss_reasons": reasons,
            "miss_reason_text": {k: MISS_REASON_TEXT.get(v, v) for k, v in reasons.items()},
            "estimated_duration_s": round(_estimated_duration(profiles, test), 4),
            "requires_blender": bool(prof.get("requires_blender")),
            "resource_class": prof.get("resource_class"),
        })
    return {"tests": tests, "reason_counts": reason_counts}


def _l0_threshold_sensitivity(schedule: dict, failed: set[str], threshold: float) -> dict:
    """模拟只调高 L0 快测阈值时，覆盖失败测试需要付出多少测试数与耗时。"""
    profiles = schedule.get("resource_profiles") or {}
    raw_layers = schedule.get("layers") or {}
    all_tests = sorted((raw_layers.get("L4") or {}).get("tests") or [])
    cur = round(float(threshold), 4)
    cur_members = {t for t in all_tests if _l0_membership(profiles, t, cur)[0]}
    cur_cost = _tests_cost(profiles, cur_members)
    candidates = {cur}
    blocking = []
    for test in sorted(failed):
        ok, why = _l0_membership(profiles, test, cur)
        if ok:
            continue
        if why == "above_fast_threshold":
            candidates.add(round(_estimated_duration(profiles, test), 4))
        else:
            blocking.append({"test": test, "reason": why})
    rows = []
    for thr in sorted(candidates):
        members = {t for t in all_tests if _l0_membership(profiles, t, thr)[0]}
        cost = _tests_cost(profiles, members)
        covered = sorted(failed & members)
        rows.append({
            "fast_threshold_s": thr,
            "test_count": len(members),
            "predicted_cost_s": cost,
            "covered_failures": len(covered),
            "failure_misses": sorted(failed - members),
            "covers_all_failures": not (failed - members),
            "added_tests_vs_current": len(members) - len(cur_members),
            "added_cost_s_vs_current": round(cost - cur_cost, 3),
        })
    return {
        "current_fast_threshold_s": cur,
        "candidates": rows,
        "blocking_tests": blocking,
        "min_threshold_to_cover_all_failures_s": (
            None if blocking else max(
                [cur] + [round(_estimated_duration(profiles, t), 4) for t in failed])),
    }


def compare_shadow_and_actual(schedule: dict, actual, root=None, complete_baseline=None) -> dict:
    """对照影子预测与实际执行；只有显式 verified 的完整基准才计算 coverage_recall。"""
    snap = {"resource_profile": schedule.get("resource_profiles") or {}, "root": schedule.get("root")}
    act = normalize_actual(actual, snap, root=root, complete_baseline=complete_baseline)
    verified = bool(act["baseline_verified"]) and act["required"] is not None
    required = set(act["required"] or []) if verified else set()
    executed = set(act["executed"])
    failed = set(act["failed"])
    confidence = "VERIFIED" if verified else "UNKNOWN"
    layers, recall = {}, {}
    for name, layer in (schedule.get("layers") or {}).items():
        pred = set(layer.get("tests") or [])
        if verified:
            covered = pred & required
            rec = round(len(covered) / len(required), 4) if required else None
            covered_count = len(covered)
            required_count = len(required)
            missing = sorted(required - pred)
        else:
            rec, covered_count, required_count, missing = None, None, None, None
        recall[name] = rec
        failure_misses = sorted(failed - pred)
        executed_hits = pred & executed
        layers[name] = {
            "count": len(pred),
            "predicted_cost_s": layer.get("predicted_cost_s"),
            "covered_required": covered_count,
            "required_count": required_count,
            "coverage_recall": rec,
            "missing_required": missing,
            "covered_executed": len(executed_hits),
            "executed_count": len(executed),
            "executed_recall": (round(len(executed_hits) / len(executed), 4)
                                if executed else None),
            "missing_executed": sorted(executed - pred),
            "extra_vs_executed": sorted(pred - executed),
            "failure_misses": failure_misses,
            "covered_failures": sorted(failed & pred),
            "failure_miss_rate": (round(len(failure_misses) / len(failed), 4)
                                  if failed else None),
        }
    profiles = schedule.get("resource_profiles") or {}
    threshold = _num((schedule.get("params") or {}).get("fast_threshold_s"))
    if threshold is None:
        threshold = FAST_THRESHOLD_S
    attribution = {"tests": [], "reason_counts": {n: {} for n in ("L0", "L1", "L2", "L3")}}
    sensitivity = None
    if failed:
        attribution = _failure_miss_attribution(schedule, failed, threshold)
        sensitivity = _l0_threshold_sensitivity(schedule, failed, threshold)
        for name in ("L0", "L1", "L2", "L3"):
            if name in layers:
                layers[name]["failure_miss_reasons"] = attribution["reason_counts"].get(name) or {}
    for name, item in layers.items():
        item.setdefault("failure_miss_reasons", {})
    actual_duration = _num(act.get("duration_s"))
    raw_layers = schedule.get("layers")
    l4_layer = raw_layers.get("L4") if isinstance(raw_layers, dict) else None
    predicted_full = (_num(l4_layer.get("predicted_cost_s"))
                      if isinstance(l4_layer, dict) else None)
    cost_layers = {}
    for name, item in layers.items():
        pred_cost = _num(item.get("predicted_cost_s"))
        saving = (round(actual_duration - pred_cost, 3)
                  if actual_duration is not None and pred_cost is not None else None)
        cost_layers[name] = {
            "predicted_test_s": pred_cost,
            "predicted_saving_vs_actual_s": saving,
        }
    calibration = (round(actual_duration / predicted_full, 4)
                   if actual_duration is not None and predicted_full and predicted_full > 0
                   else None)
    predicted_by_lane = {"python": 0.0, "blender": 0.0}
    for test, prof in profiles.items():
        if not isinstance(prof, dict):
            continue
        lane = "blender" if prof.get("requires_blender") else "python"
        predicted_by_lane[lane] += _estimated_duration(profiles, test)
    return {
        "schema": "shadow-comparison/v1",
        "shadow_only": True,
        "official_coverage_unchanged": True,
        "snapshot_id": schedule.get("snapshot_id"),
        "changed": schedule.get("changed") or [],
        "coverage_confidence": confidence,
        "profile_summary": {
            "total": len(profiles),
            "history_backed": sum(1 for p in profiles.values()
                                  if isinstance(p, dict) and p.get("history_backed")),
            "history_duration": sum(
                1 for p in profiles.values()
                if isinstance(p, dict) and p.get("duration_source") == "history"),
            "history_confidence": _confidence_counts(profiles),
            "by_lane": _profile_lane_summary(profiles),
        },
        "actual": {
            "selected_count": len(act["selected"]),
            "executed_count": len(executed),
            "skipped_count": len(act["skipped"]),
            "unknown_count": len(act["unknown"]),
            "required_count": len(required) if verified else None,
            "failed_count": len(failed),
            "failure_miss_evaluable": bool(failed),
            "duration_s": actual_duration,
            "baseline_verified": verified,
            "run_id": act.get("run_id"),
            "attempt": act.get("attempt"),
            "baseline_run_id": (_int_or_none(complete_baseline.get("run_id"))
                                if isinstance(complete_baseline, dict) else None),
            "baseline_attempt": (_int_or_none(complete_baseline.get("attempt"))
                                 if isinstance(complete_baseline, dict) else None),
            "matches_baseline_run": _same_run(act, complete_baseline),
        },
        "cost_summary": {
            "predicted_full_test_s": predicted_full,
            "actual_executed_test_s": actual_duration,
            "actual_over_predicted_ratio": calibration,
            "predicted_by_lane_s": {
                "python": round(predicted_by_lane["python"], 3),
                "blender": round(predicted_by_lane["blender"], 3),
            },
            "layers": cost_layers,
        },
        "layers": layers,
        "coverage_recall": recall,
        "failure_attribution": {
            "evaluable": bool(failed),
            "failed_count": len(failed),
            "tests": attribution["tests"] if failed else [],
            "reason_counts": attribution["reason_counts"] if failed else {},
            "l0_threshold_sensitivity": sensitivity,
        },
    }


def render_summary_markdown(payload: dict) -> str:
    """生成可直接放进 GITHUB_STEP_SUMMARY 的紧凑可读影子评估摘要。"""
    lines = ["## Shadow Evaluation", ""]
    if not isinstance(payload, dict) or payload.get("schema") != "shadow-comparison/v1":
        lines.append(f"- 仅生成预测快照：`{payload.get('schema') if isinstance(payload, dict) else None}`，未执行实际对照。")
        return "\n".join(lines) + "\n"
    actual = payload.get("actual") or {}
    ps = payload.get("profile_summary") or {}
    cost = payload.get("cost_summary") or {}
    lines.append(f"- snapshot: `{payload.get('snapshot_id')}`；changed files: {len(payload.get('changed') or [])}")
    lines.append(
        f"- confidence: **{payload.get('coverage_confidence')}**；baseline verified: {actual.get('baseline_verified')}；"
        f"history backed: {ps.get('history_backed', 0)}/{ps.get('total', 0)}"
        f"（历史耗时 {ps.get('history_duration', 0)}）")
    hc = ps.get("history_confidence")
    if isinstance(hc, dict):
        lines.append(
            f"- history confidence: high={hc.get('high', 0)} medium={hc.get('medium', 0)} "
            f"low={hc.get('low', 0)} none={hc.get('none', 0)}")
    lanes = ps.get("by_lane")
    if isinstance(lanes, dict):
        parts = []
        for lane in ("python", "blender"):
            item = lanes.get(lane)
            if isinstance(item, dict):
                parts.append(f"{lane}={item.get('history_backed', 0)}/{item.get('total', 0)}"
                             f"（耗时历史 {item.get('history_duration', 0)}）")
        if parts:
            lines.append("- history by lane: " + "；".join(parts))
    cost_lanes = (payload.get("cost_summary") or {}).get("predicted_by_lane_s")
    if isinstance(cost_lanes, dict):
        lines.append(
            f"- predicted cost by lane: python={cost_lanes.get('python', 0)}s"
            f"；blender={cost_lanes.get('blender', 0)}s")
    run_note = ""
    if actual.get("run_id") is not None:
        run_note = (f"；actual run={actual.get('run_id')}/{actual.get('attempt')}"
                    f" baseline run={actual.get('baseline_run_id')}/{actual.get('baseline_attempt')}"
                    f" same_run={actual.get('matches_baseline_run')}")
    lines.append(
        f"- actual: executed={actual.get('executed_count')} / required={actual.get('required_count')}；"
        f"failed={actual.get('failed_count')}；skipped={actual.get('skipped_count')}；"
        f"unknown={actual.get('unknown_count')}；duration={actual.get('duration_s')}s{run_note}")
    ratio = cost.get("actual_over_predicted_ratio")
    lines.append(
        f"- cost calibration: L4 预测 {cost.get('predicted_full_test_s')}s，"
        f"实际执行测试耗时合计 {cost.get('actual_executed_test_s')}s，"
        f"实际/预测={'—' if ratio is None else ratio}")
    lines.extend(["", "| 层 | 测试数 | 预测耗时(s) | 完整基准覆盖 | 实际执行覆盖 | 失败漏检 | 较实际节省(s) |",
                  "|---|---:|---:|---:|---:|---:|---:|"])
    cost_layers = cost.get("layers") or {}
    for name in ("L0", "L1", "L2", "L3", "L4"):
        item = (payload.get("layers") or {}).get(name)
        if not isinstance(item, dict):
            continue
        rec = item.get("coverage_recall")
        miss = item.get("failure_misses") or []
        saving = (cost_layers.get(name) or {}).get("predicted_saving_vs_actual_s")
        exec_rec = item.get("executed_recall")
        lines.append(
            f"| {name} | {item.get('count')} | {item.get('predicted_cost_s')} | "
            f"{'—' if rec is None else f'{rec:.4f}'} | "
            f"{'—' if exec_rec is None else f'{exec_rec:.4f}'} | {len(miss)} | "
            f"{'—' if saving is None else saving} |")
    misses = []
    for name in ("L0", "L1", "L2", "L3"):
        item = (payload.get("layers") or {}).get(name) or {}
        for test in item.get("failure_misses") or []:
            if test not in misses:
                misses.append(test)
    if misses:
        shown = ", ".join(f"`{t}`" for t in misses[:10])
        suffix = f" 等 {len(misses)} 项" if len(misses) > 10 else ""
        lines.extend(["", f"- L0–L3 漏检失败测试：{shown}{suffix}"])
    if not actual.get("failure_miss_evaluable"):
        lines.extend(["", "- 本轮实际运行无失败样本，失败漏检暂不可评估。"])
    attr = payload.get("failure_attribution") or {}
    if attr.get("evaluable") and attr.get("tests"):
        lines.extend(["", "### 失败漏检归因", ""])
        for item in attr["tests"][:10]:
            why = "；".join(
                f"{k}={v}（{MISS_REASON_TEXT.get(v, v)}）"
                for k, v in (item.get("miss_reasons") or {}).items()) or "—"
            lines.append(
                f"- `{item.get('test')}`（估算 {item.get('estimated_duration_s')}s）："
                f"首次命中 {item.get('first_catching_layer')}；低层漏检：{why}")
        sens = attr.get("l0_threshold_sensitivity")
        if isinstance(sens, dict) and sens.get("candidates"):
            lines.extend(["", "L0 快测阈值敏感性（仅模拟，不改正式调度）：", "",
                          "| 阈值(s) | L0 测试数 | 预测耗时(s) | 覆盖失败 | 较当前新增测试 | 较当前新增耗时(s) |",
                          "|---:|---:|---:|---:|---:|---:|"])
            for row in sens["candidates"]:
                lines.append(
                    f"| {row.get('fast_threshold_s')} | {row.get('test_count')} | "
                    f"{row.get('predicted_cost_s')} | {row.get('covered_failures')}/{attr.get('failed_count')} | "
                    f"+{row.get('added_tests_vs_current')} | +{row.get('added_cost_s_vs_current')} |")
            if sens.get("min_threshold_to_cover_all_failures_s") is not None:
                lines.append(
                    f"- 仅靠提高阈值覆盖全部失败测试的最小阈值："
                    f"{sens['min_threshold_to_cover_all_failures_s']}s")
            for blk in sens.get("blocking_tests") or []:
                lines.append(
                    f"- `{blk.get('test')}` 无法靠提高阈值进入 L0："
                    f"{blk.get('reason')}（{MISS_REASON_TEXT.get(blk.get('reason'), blk.get('reason'))}）")
    lines.extend(["", "- 正式 CI 仍全量执行；影子调度不改变正式覆盖范围。"])
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="RepoFacts 资源画像 + 影子调度（不改变正式 CI 范围）")
    ap.add_argument("--root", default=str(TOOL_REPO_ROOT))
    ap.add_argument("--snapshot", help="读取已有 RepoFacts 快照；缺省现建")
    ap.add_argument("--changed", action="append", default=[], help="变更文件相对路径，可重复")
    ap.add_argument("--history", help="可选历史画像 JSON 文件")
    ap.add_argument("--actual-json", help="可选 testrun 报告 JSON（用于预测/实际对照）")
    ap.add_argument("--artifacts", nargs="+", help="已下载的 CI 报告目录/JSON（按 run/attempt 合并对照）")
    ap.add_argument("--actual-run-id", type=int,
                    help="可选：用指定 run 的实际报告对照 baseline 的 required_tests（用于验证失败漏检）")
    ap.add_argument("--actual-attempt", type=int,
                    help="可选：指定 actual run 的 attempt；缺省取该 run 最大 attempt")
    ap.add_argument("--baseline", help="可选完整基准 JSON（需 verified=true 与 required_tests）")
    ap.add_argument("--out", help="输出对照 JSON 路径")
    ap.add_argument("--summary-md", help="可选：输出可读 Markdown 摘要（适合 GITHUB_STEP_SUMMARY）")
    ap.add_argument("--fast-threshold", type=float, default=FAST_THRESHOLD_S)
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    snapshot = RF.load_snapshot(args.snapshot) if args.snapshot else RF.build_snapshot(root)
    history = read_json(Path(args.history)) if args.history else None
    schedule = build_shadow_schedule(snapshot, args.changed, history,
                                     fast_threshold_s=args.fast_threshold)
    payload = schedule
    if args.artifacts or args.actual_json:
        baseline = read_json(Path(args.baseline)) if args.baseline else None
        if args.artifacts:
            from infrastructure.ci import ci_history as CH
            records = CH.load_report_records(args.artifacts)
            if args.actual_run_id is not None:
                rid = args.actual_run_id
                att = args.actual_attempt
                if att is None:
                    attempts = []
                    for rec in records:
                        meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
                        if CH._to_int(meta.get("run_id")) == rid:
                            attempts.append(CH._to_int(meta.get("attempt")) or 1)
                    if not attempts:
                        raise ValueError(f"artifacts 中没有 run {rid} 的报告")
                    att = max(attempts)
            else:
                if not isinstance(baseline, dict) or not baseline.get("verified"):
                    raise ValueError("--artifacts 对照需要 verified=true 的 --baseline，"
                                     "或显式提供 --actual-run-id 做失败诊断")
                rid = baseline.get("run_id")
                att = (args.actual_attempt if args.actual_attempt is not None
                       else baseline.get("attempt"))
            actual = combine_actual_records(records, run_id=rid, attempt=att)
        else:
            actual = read_json(Path(args.actual_json))
        payload = compare_shadow_and_actual(
            schedule, actual, root=root, complete_baseline=baseline,
        )
    if args.out:
        write_json(Path(args.out), payload, indent=1)
    if args.summary_md:
        md = Path(args.summary_md)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(render_summary_markdown(payload), encoding="utf-8")
    layers = (payload.get("layers") or {})
    summary = " ".join(f"{k}={v.get('count', v.get('covered_required'))}" for k, v in layers.items())
    extra = ""
    if payload.get("coverage_confidence"):
        ps = payload.get("profile_summary") or {}
        extra = (f" confidence={payload.get('coverage_confidence')}"
                 f" history_backed={ps.get('history_backed', 0)}/{ps.get('total', 0)}")
    print(f"SHADOW snapshot={schedule.get('snapshot_id')} changed={len(schedule.get('changed') or [])} {summary}{extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
