"""Plan and reconcile CI regression shards without changing test coverage."""
from __future__ import annotations
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path

SHARDS = 3
ROLES = ("docs", "tools", "reports", "dist", "assets")
NATIVE_BLENDER_TESTS = (
    "tests/test_edge_weights_action.py",
    "tests/test_bone_p0_blender.py",
    "tests/test_bone_p0_blender_cover_trim.py",
    "tests/test_bone_p0_blender_live_map.py",
    "tests/test_anim_defect_sweep.py",
    "tests/test_anim_oracle_blender.py",
    "tests/test_anim_blender_semantics.py",
    "tests/test_anim_gait_blender.py",
    "tests/test_bind_gate_blender.py",
    "tests/test_bind_probe_deform.py",
    "tests/test_bind_flow_blender.py",
    "tests/test_bind_views_blender.py",
    "tests/test_pose_state_blender.py",
    "tests/test_pose_shot_blender.py",
    "tests/test_pose_transaction_blender.py",
    "tests/test_multi_arm_audit_blender.py",
    "tests/test_euler_action_audit_blender.py",
    "tests/test_nla_matrix_blender.py",
    "tests/test_animated_time_audit_blender.py",
    "tests/test_rigify_mixed_blender.py",
    "tests/test_nla_blend_blender.py",
    "tests/test_nla_combo_blender.py",
    "tests/test_rigify_nla_blender.py",
    # 2026-12-21 第二轮细化：含真实 Blender LSCM 重摊断言（以前分片车道无 CLI 时裸 return
    # 假装通过；本机 5.2.5 实测 12.7s 通过）。native 车道提供锁版 CLI，分片车道禁系统探测。
    "tests/test_uv_semantic_seam.py",
)

# Existing unavailable cases from the serial baseline (Actions #582).
# These aren't passes. A new ENV/SKIP must be investigated instead of quietly
# shrinking coverage after a change of workspace or test ordering.
BASELINE_ENV = {
    "test_asset_perf.py", "test_gate_regression.py", "test_piece_snapshot.py",
    "test_pose_canonical.py", "test_pose_negative.py", "test_seam_relax.py",
    "test_uv_regen.py", "test_baseline_store.py", "test_part_override.py",
    "test_ledger_reach.py", "test_texture_source_ledger.py", "test_viewer_thumb.py",
    "test_vrt_report.py",
    # 需要 reports/legacy/r21f2_*_glb_anim.json + 8 件 GLB 本体（二进制不进库）：
    # CI 克隆里读数在盘但 GLB 不在 → 测试自报跳过，testrun 记 ENV（2026-12-18 run #644 实测）。
    "test_nested_rigcheck_guard.py",
    # 需要真 blender 可执行文件（bpy 模块不够）：回归分片环境不装 Blender → 自报 ENV。
    # （test_uv_semantic_seam.py 已移入 NATIVE_BLENDER_TESTS，不再靠基线豁免。）
    "test_uv_regen_read_obj.py",
    # 2026-12-20 排查：同样要真 Blender 可执行文件（分片回归环境没有；native-blender lane 另跑）。
    "test_skirt_depth_frames_override.py", "test_chain_p0_blender.py",
    "test_export_assert_blender.py",
    # 需要本地 .work/trials 中间产物（不入库，清空 .work 后无料可跑）。
    "test_shell_bbox_match.py", "test_b1probe_repack.py",
    # 渲染复现性默认不跑（需 EYEDIAG_BLEND 指向真实 blend + 起两次 Blender 约 2 分钟）。
    "test_eyediag_render.py",
    # 2026-12-20 第二轮排查：同样是环境/外部输入缺失（CI 分片没有真实 Blender 或本地归档料），
    # 测试自报跳过或 unittest 全跳；不是在验证失败，但不登记会被汇总当成新 ENV 拒判。
    "test_smoke_start.py",          # 需要真 blender 可执行文件（blender 不在本机）
    "test_chain_gate_blender.py",   # 需要真 blender 可执行文件（native-blender lane 另跑）
    "test_skirt_pen_core.py",       # 需要真 blender 可执行文件（unittest 全跳：blender not found）
    "test_skirt_pen_baseline.py",   # 需要 _archive 本地资产（不入 git）
    "test_reference_green.py",      # 参照 blend 只在成品区/本机，CI 缺输入时脚本自报跳过
    "test_eyediag_snapshot.py",     # 默认不跑：需 EYEDIAG_BLEND + EYEDIAG_GOLDEN 快照输入
    "test_resolution_plan.py",      # 校准件 lian_tri_atlas_animated.glb 已删除（§二十.151），缺料显式跳过
    "test_skirt_pose_frames.py",    # miko card1_chain_skirt.blend 在 _archive（不入 git），CI 无料
    # 2026-12-21 CI #1244 实测：分片环境无 blender 可执行文件 → unittest 全跳或自报 ENV。
    "test_chain_gap_blender.py", "test_skirt_guard_blender.py",
    "test_weight_geodesic_bind_blender.py", "test_uv_pipeline_params.py",
    "test_p1_blender.py",
    # 2026-12-21 CI #1254 实测：同样是无 blender 可执行文件或本机缺输入的 ENV。
    "test_chain_p1_blender.py", "test_limb_probe_blender.py", "test_p0_blender.py",
    "test_pmx_fit_blender.py", "test_skirt_zero_cross_nomeasure.py",
    "test_uv_ledger_probe.py",
}
BASELINE_BPY = {
    "test_a0.py", "test_bind_flow.py", "test_bind_views.py", "test_bind_views_iso.py",
    "test_foot_rigid.py", "test_hand_views.py", "test_repose.py", "test_snapshot.py",
    # 函数内 import bpy 后要开 REF blend：回归分片环境不装 bpy → SKIP(needs bpy)。
    "test_reference_green.py",
    # 2026-12-21 CI #1244：模块顶层 import bpy，纯 Python 分片环境 SKIP(needs bpy)。
    "test_hand_phase4_smoke.py", "test_hand_finger_bones_smoke.py", "test_hand_web_smoke.py",
}


def discover(root):
    """Same two discovery locations for whole-suite and sharded runs.

    Worker 持有当前仓库的 RepoFacts 快照时直接读 tests 清单；无快照/根不匹配时
    回退文件系统扫描，两个来源必须给出同一清单。
    """
    from core.repo_facts import repo_facts_for_current_worker
    root = Path(root).resolve()
    snap = repo_facts_for_current_worker()
    if snap and snap.get("root"):
        try:
            snap_root = Path(snap["root"]).resolve()
        except (OSError, ValueError):
            snap_root = None
        if snap_root == root:
            return sorted((snap.get("tests") or {}).keys())
    return [p.relative_to(root).as_posix()
            for d in (root, root / "tests") for p in sorted(d.glob("test_*.py"))
            if p.is_file()]


def plan(root, paths):
    """Read relative cost estimates; every discovered test stays in the plan."""
    profile = read_json(root / "baselines" / "ci_regression_weights.json")
    default = profile["default_seconds"]
    weights = profile["seconds"]
    costs = {p: weights.get(p, default) for p in paths}
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0 for v in costs.values()):
        raise ValueError("分片耗时权重必须是有限正数")
    return split(paths, costs)


def split(paths, weights, count=SHARDS):
    """Greedy longest-first balancing, then preserve ordinary order in each shard."""
    groups = [[] for _ in range(count)]
    effort = [0] * count
    order = lambda p: (p.startswith("tests/"), p)
    for path in sorted(paths, key=lambda p: (-weights.get(p, 1), order(p))):
        idx = min(range(count), key=lambda n: (effort[n], len(groups[n]), n))
        groups[idx].append(path)
        effort[idx] += weights.get(path, 1)
    return [sorted(g, key=order) for g in groups]


def lane_plan(root, paths):
    """Keep the existing three-way assignment; only move the opt-in CLI inventory."""
    native = list(NATIVE_BLENDER_TESTS)
    if not set(native) <= set(paths) or len(set(native)) != len(native):
        raise ValueError("Blender CLI 清单有文件缺失或重复")
    groups = plan(root, paths)
    targets = set(native)
    return [[p for p in group if p not in targets] for group in groups], native


def native_errors(payload):
    if payload.get("lane") != "native-blender" or not re.fullmatch(
            r"\d+\.\d+\.\d+", str(payload.get("blender_version") or "")):
        return ["Blender CLI 缺少任务身份或可执行版本"]
    rows = payload.get("report") or []
    expected = list(NATIVE_BLENDER_TESTS)
    if payload.get("expected") != expected or [r.get("path") for r in rows] != expected:
        return ["Blender CLI 执行清单不一致"]
    errors = []
    for r in rows:
        if (r.get("status") == "PASS" and type(r.get("n")) is int
                and r["n"] > 0 and r.get("unittest_skips", 0) == 0):
            continue
        why = r.get("detail") or r.get("why")
        if isinstance(why, (list, tuple)):
            parts = []
            for item in why:
                if isinstance(item, (list, tuple)):
                    item = ": ".join(str(x) for x in item)
                parts.append(str(item))
            why = "；".join(parts)
        suffix = f"；{str(why)[:300]}" if why else ""
        errors.append(f"{r['path']}: Blender CLI 未实际全过（{r.get('status')}, "
                      f"n={r.get('n')}, unittest_skips={r.get('unittest_skips', 0)}）{suffix}")
    return errors


def verify(expected, pins, reports, *, native=None):
    if set(reports) != set(range(1, SHARDS + 1)):
        raise ValueError("需要三份同一运行批次的分片报告")
    seen = Counter()
    tally = Counter()
    errors = []
    for n, (payload, actual) in reports.items():
        if actual != pins:
            errors.append(f"shard {n}: 跨仓提交不一致")
        rows = payload.get("report") or []
        paths = [row.get("path") for row in rows]
        if (payload.get("shard"), payload.get("count")) != (n, SHARDS):
            errors.append(f"shard {n}: 分片身份不一致")
        if not paths or paths != payload.get("expected") or len(paths) != len(set(paths)):
            errors.append(f"shard {n}: 执行清单与计划不一致或为空")
        if payload.get("notest_new"):
            errors.append(f"shard {n}: 新增无判据文件 {payload['notest_new']}")
        for row, rel in zip(rows, paths):
            if not isinstance(rel, str):
                errors.append(f"shard {n}: 缺少测试路径")
                continue
            status = row.get("status")
            seen[rel] += 1
            tally[status] += 1
            if status in ("PASS", "PASS_INLINE", "PASS_RETRY", "NOTEST"):
                continue
            if status == "ENV" and Path(rel).name in BASELINE_ENV:
                continue
            if status == "SKIP" and Path(rel).name in BASELINE_BPY and row.get("why") == "needs bpy":
                continue
            why = row.get("detail") or row.get("why") or ""
            if isinstance(why, (list, tuple)):
                why = "；".join(str(x)[:200] for x in why)
            errors.append(f"{rel}: {status} ({str(why)[:300]})")
    if native is not None:
        payload, actual = native
        if actual != pins:
            errors.append("Blender CLI 跨仓提交不一致")
        errors.extend(native_errors(payload))
        for row in payload.get("report") or []:
            path = row.get("path")
            if isinstance(path, str):
                seen[path] += 1
                tally[row.get("status")] += 1
    missing = sorted(set(expected) - set(seen))
    extra = sorted(set(seen) - set(expected))
    duplicate = sorted(p for p, c in seen.items() if c > 1)
    if missing or extra or duplicate:
        errors.append(f"覆盖不守恒：缺={missing} 多={extra} 重复={duplicate}")
    if errors:
        raise ValueError("\n".join(errors))
    return tally


def weight_drift(profile, measured, *, ratio=3.0, min_missing_secs=1.0, min_abs=0.25):
    """实测耗时 vs 权重表：返回 (path, prev, now) 列表，按 now 降序。

    两类要人看一眼（2026-12-21：表覆盖 73/879、meta.source_files=759 已落后 120 个新文件）：
    - 已登记但实测 > prev*ratio 且绝对增量 > min_abs（表值严重低估，超时余量守卫会失真）；
    - 未登记但实测 >= min_missing_secs（新重测试被 default_seconds=0.14 吞掉）。
    """
    old = profile.get("seconds") or {}
    default = float(profile.get("default_seconds", 0.14))
    rows = []
    for path, secs in measured.items():
        if not isinstance(secs, (int, float)) or secs <= 0:
            continue
        prev = old.get(path)
        if prev is None:
            if secs >= max(min_missing_secs, default * ratio):
                rows.append((path, None, round(float(secs), 2)))
        elif secs > prev * ratio and secs - prev >= min_abs:
            rows.append((path, prev, round(float(secs), 2)))
    return sorted(rows, key=lambda r: (-r[2], r[0]))


def weight_candidate(profile, measured, *, expected=None, source_run=None):
    """把一轮完整实测（三分片 + native）折成新的权重表候选（纯函数，不写盘）。

    - 本轮实测到的文件用实测值；
    - 没实测到的旧条目在给定 expected 时按清单裁掉（防陈旧键），否则保留旧值。
    """
    old = dict(profile.get("seconds") or {})
    expected_set = set(expected) if expected is not None else None
    merged = {k: v for k, v in old.items() if expected_set is None or k in expected_set}
    measured_hit = 0
    for path, secs in measured.items():
        if isinstance(secs, (int, float)) and secs > 0:
            merged[path] = round(float(secs), 2)
            measured_hit += 1
    meta = dict(profile.get("meta") or {})
    if source_run is not None:
        meta["source_run"] = str(source_run)
    meta["source_files"] = measured_hit
    return {"meta": meta, "default_seconds": profile.get("default_seconds", 0.14),
            "seconds": dict(sorted(merged.items()))}


SHARD_DIR_RX = re.compile(r"^regression-(\d+)-(\d+|native-blender)$")


def select_shard_dirs(reports: Path, attempt=None) -> dict:
    """按 artifact 目录名给每个分片选报告目录。

    「Re-run failed jobs」只重跑失败 job：未重跑的分片仍留在较小 attempt 的 artifact 里，
    所以同一分片出现多个 attempt 目录时取「不大于当前 attempt 的最大 attempt」；
    当前 attempt 的分片报告一旦存在就优先于旧 attempt（失败也会被选中，不拿旧绿盖新红）。
    """
    found = {}
    root = Path(reports)
    if not root.is_dir():
        return {}
    cap = int(attempt) if attempt is not None else None
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        m = SHARD_DIR_RX.match(d.name)
        if not m:
            continue
        att = int(m.group(1))
        shard = m.group(2)
        if shard != "native-blender" and not (1 <= int(shard) <= SHARDS):
            continue
        if cap is not None and att > cap:
            continue
        cur = found.get(shard)
        if cur is None or att > cur[0]:
            found[shard] = (att, d)
    return found


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reports", type=Path, required=True)
    p.add_argument("--attempt", default=None,
                   help="当前 run attempt（可选）：只接受不大于它的分片报告；缺省取各分片最大 attempt")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--native-blender", action="store_true",
                   help="同时验收独立 Blender CLI 的执行报告与五仓凭据")
    p.add_argument("--weights-out", type=Path, default=None,
                   help="把本轮实测耗时折成权重表候选写到该路径（仅候选，不自动入库）")
    a = p.parse_args()
    import os
    pins = {key: os.environ[f"PIN_{key.upper()}"] for key in ROLES}
    found = select_shard_dirs(a.reports, a.attempt)
    if not found:
        raise ValueError(f"{a.reports} 下没有任何 regression-<attempt>-<shard> 报告目录")
    reports = {}
    measured = {}
    for n in range(1, SHARDS + 1):
        hit = found.get(str(n))
        if hit is None:
            raise ValueError(f"缺少分片 {n} 的报告目录（已找到：{sorted(found)}）")
        att, d = hit
        payload = read_json(d / "regression.json")
        receipt = read_json(d / "workspace.json")
        reports[n] = (payload, {key: row["sha"] for key, row in receipt["repositories"].items()})
        for row in payload.get("report") or []:
            if isinstance(row.get("path"), str) and isinstance(row.get("_secs"), (int, float)):
                measured[row["path"]] = row["_secs"]
        pool = sorted(payload.get("report", []), key=lambda row: -row.get("_secs", 0))
        print(f"shard {n} (attempt {att}): {len(pool)} 文件 / 净运行 {payload.get('elapsed_s')}s，"
              + "最慢 " + ", ".join(f"{row.get('path')} {row.get('_secs', 0)}s" for row in pool[:4]))
    native = None
    if a.native_blender:
        hit = found.get("native-blender")
        if hit is None:
            raise ValueError("缺少 native-blender 的报告目录（已找到：" + str(sorted(found)) + "）")
        att, d = hit
        receipt = read_json(d / "workspace.json")
        native_payload = read_json(d / "regression.json")
        native = (native_payload,
                  {key: row["sha"] for key, row in receipt["repositories"].items()})
        for row in native_payload.get("report") or []:
            if isinstance(row.get("path"), str) and isinstance(row.get("_secs"), (int, float)):
                measured[row["path"]] = row["_secs"]
        print(f"native-blender (attempt {att}) 报告已读取")
    # 实测耗时 vs 权重表漂移：写进日志和 GitHub Step Summary（不改仓库，刷新走人工/PR）。
    try:
        profile = read_json(Path(a.root) / "baselines" / "ci_regression_weights.json")
    except (OSError, ValueError):
        profile = {}
    drift = weight_drift(profile, measured)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        lines = ["### 回归权重漂移（实测 vs baselines/ci_regression_weights.json）", ""]
        if drift:
            lines += [f"- `{p}`：表值 {'无' if prev is None else str(prev) + 's'} → 实测 {now}s"
                      for p, prev, now in drift[:10]]
            if len(drift) > 10:
                lines.append(f"- ……另有 {len(drift) - 10} 条")
        else:
            lines.append(f"- 无漂移（实测 {len(measured)} 个文件）")
        try:
            with open(summary_path, "a", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
        except OSError as exc:
            print(f"权重漂移摘要未写入 GITHUB_STEP_SUMMARY：{exc}")
    if drift:
        print(f"权重漂移 {len(drift)} 条（实测 > 3x 表值 或 未登记且 >=1s）：")
        for p, prev, now in drift[:10]:
            print(f"  {p}: 表值 {'无' if prev is None else str(prev) + 's'} → 实测 {now}s")
    if a.weights_out:
        cand = weight_candidate(profile, measured, expected=discover(a.root),
                                source_run=os.environ.get("GITHUB_RUN_ID"))
        a.weights_out.write_text(json.dumps(cand, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
        print(f"权重候选已写 {a.weights_out}（{len(cand['seconds'])} 条）")
    tally = verify(discover(a.root), pins, reports, native=native)
    print(f"TESTRUN MERGED {sum(tally.values())} 文件 | " +
          " ".join(f"{key}={val}" for key, val in sorted(tally.items())))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, TypeError, ValueError) as exc:
        msg = f"回归汇总拒判：{exc}"
        if _rjo.environ.get("GITHUB_ACTIONS"):
            # 拒判明细原本只在 job 日志里，run 页只看到 workflow 的通用 ::error::；
            # 逐行发注解，红的时候不用登录翻日志也能看到是哪条（2026-12-18 实测）。
            for line in msg.splitlines():
                print(f"::error::{line}")
        raise SystemExit(msg) from exc
