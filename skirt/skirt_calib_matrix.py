"""skirt_calib_matrix.py — 标定采样矩阵的编排器（纯 python，不 import bpy）

它只做三件事：读计划 → 按格调 `skirt_pose_frames.py`（测量口径仍是那一个实现）→ 汇总成矩阵表。
**不做判定**：矩阵里的 delta_mm / max_points 是观测值，不是合格线；阈值仍在
`configs/skirt_pen_gate.json`，本文件一个阈值字面量都不写。

用法:
    python3 skirt/skirt_calib_matrix.py                       # 用默认计划，写默认落点
    python3 skirt/skirt_calib_matrix.py --dry-run             # 只打印将要跑的命令
    python3 skirt/skirt_calib_matrix.py --plan <plan.json> --out <matrix.json>
    python3 skirt/skirt_calib_matrix.py --asset miko_full_body_skirt

为什么是编排而不是另写一份测量：`skirt_pose_frames` 已经钉了驱动曲线与逐顶点深度口径，
再写一份「矩阵专用」的驱动就是第二把尺，两把尺的读数以后没法并排。
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent           # _rigcheck/skirt/
ROOT = HERE.parent                               # _rigcheck/
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

DEFAULT_PLAN = ROOT / "configs" / "skirt_calib_matrix.json"
DEFAULT_OUT = ROOT / "baselines" / "skirt_calib_matrix.json"
POSE_FRAMES = HERE / "skirt_pose_frames.py"

REQUIRED_PLAN_KEYS = ("skeleton_family", "min_assets_for_calibration", "pose_classes",
                      "directions", "measurements", "quality_labels", "assets", "reference_rule")
REQUIRED_POSE_IDS = ("rest", "mild", "medium", "severe")
REQUIRED_DIRECTIONS = ("left", "right")


class PlanError(ValueError):
    """计划文件缺项 / 与裁决要求不符 —— 不降级、不猜。"""


def load_plan(path):
    p = Path(path)
    if not p.is_file():
        raise PlanError(f"缺标定矩阵计划：{p}")
    return json.loads(p.read_text(encoding="utf-8"))


def plan_errors(plan):
    """计划自检：返回错误列表（空列表 = 可跑）。纯数据校验，不碰 Blender。"""
    errs = []
    missing = [k for k in REQUIRED_PLAN_KEYS if k not in plan]
    if missing:
        return [f"计划缺键 {missing}"]
    ids = [c.get("id") for c in plan["pose_classes"]]
    miss = [i for i in REQUIRED_POSE_IDS if i not in ids]
    if miss:
        errs.append(f"姿势档位缺 {miss}（裁决要求 rest/mild/medium/severe 四档）")
    if ids and ids[0] != "rest":
        errs.append("rest 必须是第一档（基准先采，后续档位都以它算 Δ）")
    dirs = [d.get("id") for d in plan["directions"]]
    miss = [i for i in REQUIRED_DIRECTIONS if i not in dirs]
    if miss:
        errs.append(f"方向缺 {miss}（裁决要求左右双侧）")
    for d in plan["directions"]:
        if not d.get("bone"):
            errs.append(f"方向 {d.get('id')} 缺驱动骨名")
    try:
        n = int(plan["min_assets_for_calibration"])
    except Exception:
        errs.append("min_assets_for_calibration 必须是整数")
        n = 5
    if n < 5:
        errs.append(f"min_assets_for_calibration={n} < 5（2026-12-14 裁决的启动线）")
    assets = plan["assets"]
    if not isinstance(assets, list) or not assets:
        errs.append("assets 必须是非空列表")
    seen = set()
    for a in assets:
        if a.get("asset_id") in seen:
            errs.append(f"asset_id 重复：{a.get('asset_id')}")
        seen.add(a.get("asset_id"))
        for k in ("asset_id", "blend", "objs", "legs", "legbones"):
            if not a.get(k):
                errs.append(f"资产条目缺 {k}：{a.get('asset_id')}")
    rr = plan["reference_rule"]
    if rr.get("source") != "undriven_pose":
        errs.append("reference_rule.source 必须是 undriven_pose（禁用驱动帧当基准）")
    if not rr.get("all_frames_min_is_diagnostic_only"):
        errs.append("reference_rule 必须声明 all_frames_min_is_diagnostic_only=true（全段最小值只作诊断）")
    if rr.get("on_mismatch") != "report_difference":
        errs.append("reference_rule.on_mismatch 必须是 report_difference（不许静默挑较小值）")
    frames = rr.get("frames") or []
    if len(frames) < 2:
        errs.append("reference_rule.frames 至少要两帧（f1/f12 互校）")
    return errs


def command_for(blender, blend, asset, bone, angle, tag):
    """一格一条命令：测量口径全部交给 skirt_pose_frames，编排层不碰几何。"""
    return [blender, "-b", str(blend), "--factory-startup", "-P", str(POSE_FRAMES), "--",
            tag, "THRESH=10.0", "--objs", asset["objs"], "--legs", asset["legs"],
            "--legbones", asset["legbones"], "--bone", bone, "--angle", str(angle)]


def summarize(rows, rest_mm, rest_frame=1):
    """把 60 帧读数压成矩阵单元：峰值、峰值帧、Δ、点数、两条曲线。"""
    peak = max(rows, key=lambda r: r["depth"])
    low = min(rows, key=lambda r: r["depth"])
    return {
        "peak_mm": round(peak["depth"], 3),
        "peak_frame": peak["f"],
        "max_points": peak["n"],
        "delta_mm": round(peak["depth"] - rest_mm, 3),
        "absolute_curve": [round(r["depth"], 3) for r in rows],
        "delta_curve": [round(r["depth"] - rest_mm, 3) for r in rows],
        "diagnostic_all_frames_min": {"f": low["f"], "depth_mm": round(low["depth"], 3),
                                      "note": "只作诊断：全段最小值不是 rest 基准"},
        "frames_sampled": len(rows),
    }


def _run(blender, cmd, tag, timeout=900):
    with tempfile.TemporaryDirectory() as td:
        r = subprocess.run(cmd, cwd=td, capture_output=True, text=True, timeout=timeout)
        dep = Path(td) / ("dep_%s.json" % tag)
        if not dep.is_file():
            raise RuntimeError("测量没产出 dep json（rc=%d）：%s" % (
                r.returncode, ((r.stdout or "")[-300:] + (r.stderr or "")[-300:])))
        return json.loads(dep.read_text(encoding="utf-8"))


def build_matrix(plan, blender, only_asset=None, log=print):
    rr = plan["reference_rule"]
    tol = float(rr.get("consistency_tolerance_mm", 0.15))
    rest_frames = [int(f) for f in rr["frames"]]
    rest_cls = [c for c in plan["pose_classes"] if c["id"] == "rest"][0]
    cells_plan = [c for c in plan["pose_classes"] if c["id"] != "rest"]
    out_assets, skipped = [], []
    for a in plan["assets"]:
        aid = a["asset_id"]
        if only_asset and aid != only_asset:
            continue
        blend = REPO / a["blend"]
        if not blend.is_file():
            skipped.append({"asset_id": aid, "reason": "blend 不可访问：%s" % a["blend"]})
            log("SKIP %s（%s）" % (aid, a["blend"]))
            continue
        bone_rest = plan["directions"][0]["bone"]
        rows = _run(blender, command_for(blender, blend, a, bone_rest, rest_cls["angle_deg"],
                                        "calib_%s_rest" % aid), "calib_%s_rest" % aid)
        reads = [{"f": f, "depth_mm": next(r["depth"] for r in rows if r["f"] == f)}
                 for f in rest_frames]
        spread = max(x["depth_mm"] for x in reads) - min(x["depth_mm"] for x in reads)
        consistent = spread <= tol
        rest_mm = next(x["depth_mm"] for x in reads if x["f"] == rest_frames[0])
        rec = {
            "asset_id": aid,
            "blend": a["blend"],
            "evidence": a.get("evidence"),
            "quality_label": a.get("quality_label"),
            "reference": {
                "source": rr["source"],
                "frames": rest_frames,
                "selection_rule": rr["selection_rule"],
                "reads": reads,
                "spread_mm": round(spread, 3),
                "consistent": consistent,
                "selected_frame": rest_frames[0],
                "selected_mm": round(rest_mm, 3),
                "note": ("两帧未驱动读数不一致 → 只报告差异，不选较小值，本资产不参与 Δ 计算"
                         if not consistent else "f%d/f%d 互校一致" % tuple(rest_frames[:2]))
            },
            "cells": [],
            "diagnostic_all_frames_min": summarize(rows, rest_mm)["diagnostic_all_frames_min"],
        }
        if not consistent:
            rec["status"] = "reference_inconsistent"
            out_assets.append(rec)
            log("!! %s 未驱动帧读数不一致：%s" % (aid, reads))
            continue
        for pose in cells_plan:
            for d in plan["directions"]:
                tag = "calib_%s_%s_%s" % (aid, pose["id"], d["id"])
                rows_c = _run(blender, command_for(blender, blend, a, d["bone"],
                                                  pose["angle_deg"], tag), tag)
                cell = summarize(rows_c, rest_mm)
                cell.update({"pose_class": pose["id"], "direction": d["id"],
                             "angle_deg": pose["angle_deg"], "bone": d["bone"]})
                rec["cells"].append(cell)
                log("CELL %s %-6s %-5s peak=%.2f@f%d Δ=%.2f pts=%d" % (
                    aid, pose["id"], d["id"], cell["peak_mm"], cell["peak_frame"],
                    cell["delta_mm"], cell["max_points"]))
        rec["status"] = "sampled"
        out_assets.append(rec)

    filled = len([x for x in out_assets if x.get("status") == "sampled"])
    need = int(plan["min_assets_for_calibration"])
    return {
        "_note": "标定采样矩阵（观测值，不是合格线）。阈值仍在 configs/skirt_pen_gate.json。",
        "name": plan["name"],
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "plan": "configs/skirt_calib_matrix.json",
        "skeleton_family": plan["skeleton_family"],
        "pose_classes": plan["pose_classes"],
        "directions": plan["directions"],
        "measurements": plan["measurements"],
        "quality_labels": plan["quality_labels"],
        "reference_rule": rr,
        "assets": out_assets,
        "skipped_assets": skipped,
        "coverage": {"assets_sampled": filled, "assets_required": need,
                     "pose_classes": len(plan["pose_classes"]),
                     "directions": len(plan["directions"]),
                     "cells_expected": filled * len(cells_plan) * len(plan["directions"])},
        "calibration_status": "insufficient_evidence" if filled < need else "ready_for_review",
        "calibration_status_note": ("未达 %d 件独立资产：矩阵只作证据积累，不进入阈值标定讨论。"
                                    % need if filled < need else
                                    "已达启动线：仍需每件资产的人工质量标签，才可讨论阈值。"),
        "thresholds": {"source": "configs/skirt_pen_gate.json",
                       "max_delta_mm": None, "max_absolute_mm": None,
                       "note": "本表不产生阈值，也不从读数分布取 P95/均值。"}
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=str(DEFAULT_PLAN))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--asset", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    plan = load_plan(a.plan)
    errs = plan_errors(plan)
    if errs:
        for e in errs:
            print("× %s" % e)
        return 2
    import blender_path
    bl = blender_path.try_find()
    if not bl:
        print("× blender_path.try_find() 没找到 Blender")
        return 2
    if a.dry_run:
        for asset in plan["assets"]:
            for pose in [c for c in plan["pose_classes"] if c["id"] != "rest"]:
                for d in plan["directions"]:
                    print(" ".join(command_for(bl, REPO / asset["blend"], asset, d["bone"],
                                               pose["angle_deg"], "dry")))
        return 0
    m = build_matrix(plan, bl, only_asset=a.asset)
    out = Path(a.out)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(m, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    print("MATRIX %s assets=%d/%d status=%s" % (
        out, m["coverage"]["assets_sampled"], m["coverage"]["assets_required"],
        m["calibration_status"]))
    return 0 if m["coverage"]["assets_sampled"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
