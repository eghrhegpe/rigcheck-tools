"""skirt_calib_matrix.py — 标定采样矩阵的编排器（纯 python，不 import bpy）

只做四件事：读计划 → 按格调 `skirt_pose_frames.py` → 汇总（L3 测量，单一实现）→ 出证据报告。
**不做判定**：矩阵里的 delta_mm / 点数是观测值，不是合格线；阈值仍在
`configs/skirt_pen_gate.json`，本文件一个阈值字面量都不写。

四层结构（2026-12-14 裁决）：
  L1 资产身份：plan.registry（骨架目标 + 已知资产指纹），独立性判定见 skirt_calib_audit
  L2 协议：skirt_protocol 出 family_id / protocol_id，逐格记录，禁止跨协议摊平
  L3 测量：每格都调同一个 skirt_pose_frames.py，rest 与运动格同函数
  L4 证据：asset/pose-cell 两级质量标签 + 左右诊断 + 资格审计（INSUFFICIENT/READY/…）

用法:
    python3 skirt/skirt_calib_matrix.py --dry-run
    python3 skirt/skirt_calib_matrix.py --plan <plan.json> --out <matrix.json>
    python3 skirt/skirt_calib_matrix.py --asset miko_full_body_skirt

为什么是编排而不是另写一份测量：`skirt_pose_frames` 已经钉了驱动曲线与逐顶点深度口径，
再写一份「矩阵专用」的驱动就是第二把尺，两把尺的读数以后没法并排。
"""
import argparse
import datetime
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent           # _rigcheck/skirt/
sys.path.insert(0, str(HERE.parent))             # 引导：先让 paths_hash 可导入
sys.path.insert(0, str(HERE))
from proc_io import read_json, write_json, run_capture  # noqa: E402
from core.blender_path import blender_argv  # noqa: E402
from paths_hash import REPO_ROOT, TOOL_REPO_ROOT, sha256_file  # noqa: E402  主仓/工具仓根与文件摘要唯一实现
ROOT = TOOL_REPO_ROOT                            # _rigcheck/
REPO = REPO_ROOT                                 # 资产库根

DEFAULT_PLAN = ROOT / "configs" / "skirt_calib_matrix.json"
DEFAULT_OUT = ROOT / "baselines" / "skirt_calib_matrix.json"
POSE_FRAMES = HERE / "skirt_pose_frames.py"

REQUIRED_PLAN_KEYS = ("skeleton_family", "min_assets_for_calibration", "pose_classes",
                      "directions", "measurements", "quality_labels", "assets",
                      "reference_rule", "protocol", "registry")
REQUIRED_POSE_IDS = ("rest", "mild", "medium", "severe")
REQUIRED_DIRECTIONS = ("left", "right")
REQUIRED_PROTOCOL_KEYS = ("frame_range", "frame_step", "measurement_version", "coordinate")


class PlanError(ValueError):
    """计划文件缺项 / 与裁决要求不符 —— 不降级、不猜。"""


def load_plan(path):
    p = Path(path)
    if not p.is_file():
        raise PlanError(f"缺标定矩阵计划：{p}")
    return read_json(p)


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
    if not isinstance(rr.get("max_spread_mm"), (int, float)):
        errs.append("reference_rule.max_spread_mm 必须是数字（不给代码默认放行）")
    frames = rr.get("frames") or []
    if len(frames) < 2:
        errs.append("reference_rule.frames 至少要两帧（f1/f12 互校）")
    proto = plan["protocol"]
    miss = [k for k in REQUIRED_PROTOCOL_KEYS if k not in proto]
    if miss:
        errs.append(f"protocol 缺字段 {miss}（协议不完整就不许采）")
    if not (isinstance(proto.get("frame_range"), (list, tuple)) and len(proto.get("frame_range") or []) == 2):
        errs.append("protocol.frame_range 必须是 [start, end]")
    sc = plan.get("scope") or {}
    if not sc.get("motion_families"):
        errs.append("scope.motion_families 缺失：不许把读数隐含成覆盖全部运动类别")
    if not sc.get("excluded_motion_families"):
        errs.append("scope.excluded_motion_families 必须显式列出（空列表也要写），未采样 ≠ 不需要")
    for a in plan.get("assets", []):
        if a.get("geometry_status") != "GEOMETRY_DISTINCT":
            errs.append("资产 %s 缺 geometry_status=GEOMETRY_DISTINCT（几何不同才有资格谈独立）"
                        % a.get("asset_id"))
        if "provenance_status" not in a:
            errs.append("资产 %s 缺 provenance_status（pending/human_verified；来源核验是独立资格闸）"
                        % a.get("asset_id"))
    fl = plan.get("follow")
    if fl is not None:
        import skirt_protocol as _P
        bad = [m for m in (fl.get("modes") or []) if m not in _P.FOLLOW_MODES]
        if bad:
            errs.append(f"follow.modes 含未知模式 {bad}（只收 {list(_P.FOLLOW_MODES)}）")
        if fl.get("default_mode") not in _P.FOLLOW_MODES:
            errs.append("follow.default_mode 必须是 FOLLOW_MODES 之一")
        if not fl.get("config_id_rule"):
            errs.append("follow.config_id_rule 必须声明（参数不同 = 协议身份不同）")
    reg = plan["registry"]
    if not reg.get("target_skeleton"):
        errs.append("registry.target_skeleton 缺失：独立性判定没有基准体系")
    if not isinstance(reg.get("assets"), list):
        errs.append("registry.assets 必须是列表（可为空，表示还没登记过已知资产）")
    return errs


def command_for(blender, blend, asset, bone, angle, tag, axis="world_y", axis2=None, angle2=None,
                follow="static"):
    """一格一条命令：测量口径全部交给 skirt_pose_frames，编排层不碰几何。

    `axis` 必须显式传给驱动件：默认 world_y 几何上是外展，`lat` 才是屈曲。
    轴变了就是另一类运动，读数不许跨轴比较。
    """
    return blender_argv(blender, str(POSE_FRAMES), tag, "THRESH=%.1f" % _legacy_gate_mm(), "--objs", asset["objs"], "--legs", asset["legs"], "--legbones", asset["legbones"], "--bone", bone, "--angle", str(angle), "--axis", axis, "--follow", follow, blend=str(blend), factory_startup=True, exit_code=None) + (
        ["--axis2", axis2, "--angle2", str(angle2)] if axis2 else [])


def summarize(rows, rest_mm, rest_frame=1):
    """把 60 帧读数压成矩阵单元：峰值、峰值帧、Δ、点数（峰值帧 / 全段最大分开）、三曲线。

    深度与范围是两个维度：峰值帧的点数 ≠ 全段最大点数（card1 mild 左向 99 点出现在 f53，
    峰值帧不是它）。只存一个数就会漏证据，所以两个都记，且都带帧号。
    """
    peak = max(rows, key=lambda r: r["depth"])
    low = min(rows, key=lambda r: r["depth"])
    mx_pts = max(rows, key=lambda r: r["n"])
    return {
        "peak_mm": round(peak["depth"], 3),
        "peak_frame": peak["f"],
        "peak_point_count": peak["n"],
        "max_point_count": mx_pts["n"],
        "max_point_count_frame": mx_pts["f"],
        "max_points": mx_pts["n"],
        "points_at_peak_frame": peak["n"],
        "max_depth": {"value_mm": round(peak["depth"], 3), "frame": peak["f"],
                      "point_count": peak["n"]},
        "max_extent": {"point_count": mx_pts["n"], "frame": mx_pts["f"]},
        "delta_mm": round(peak["depth"] - rest_mm, 3),
        "absolute_curve": [round(r["depth"], 3) for r in rows],
        "delta_curve": [round(r["depth"] - rest_mm, 3) for r in rows],
        "point_curve": [int(r["n"]) for r in rows],
        "diagnostic_all_frames_min": {"f": low["f"], "depth_mm": round(low["depth"], 3),
                                      "note": "只作诊断：全段最小值不是 rest 基准"},
        "frames_sampled": len(rows),
    }


def _run(blender, cmd, tag, timeout=900):
    with tempfile.TemporaryDirectory() as td:
        r = run_capture(cmd, cwd=td, timeout=timeout)
        dep = Path(td) / ("dep_%s.json" % tag)
        if not dep.is_file():
            raise RuntimeError("测量没产出 dep json（rc=%d）：%s" % (
                r.returncode, ((r.stdout or "")[-300:] + (r.stderr or "")[-300:])))
        return read_json(dep)


def _legacy_gate_mm():
    """计数线只许来自 PenGate 的 legacy 单点线——矩阵不另设阈值。"""
    import skirt_thresholds as TH
    return float(TH.pen_gate().max_mm)


def _protocol_parts(plan, asset, bone, angle, axis="world_y", motion_family=None,
                    axis2=None, angle2=None, follow_mode="static", follow_config_id=None):
    import skirt_protocol as P
    proto = plan["protocol"]
    return {
        "drive_script_sha256": sha256_file(POSE_FRAMES),
        "frame_range": list(proto["frame_range"]),
        "frame_step": proto["frame_step"],
        "measurement_version": proto["measurement_version"],
        "thresh_mm": _legacy_gate_mm(),
        "coordinate": proto["coordinate"],
        "count_semantics": P.COUNT_SEMANTICS,
        "skeleton_fingerprint": asset.get("skeleton_signature"),
        "mesh_fingerprint": asset.get("mesh_fingerprint"),
        "angle_deg": angle, "bone": bone, "axis": axis,
        "motion_family": motion_family, "axis2": axis2, "angle2_deg": angle2 or 0.0,
        "objs": asset["objs"], "legs": asset["legs"], "legbones": asset["legbones"],
        # v2 工况身份：历史 36 格是 static_diagnostic，不许悄悄升级成 runtime
        "follow_mode": follow_mode,
        "follow_config_id": follow_config_id,
        "collision_mode": "none",
        "driver_revision": "none" if follow_mode == "static" else "bf-2",
        "baseline_class": "runtime" if follow_mode != "static" else "static_diagnostic",
    }


def build_matrix(plan, blender, only_asset=None, log=print):
    import skirt_protocol as P
    import skirt_calib_audit as A
    rr = plan["reference_rule"]
    tol = float(rr["max_spread_mm"])
    rest_frames = [int(f) for f in rr["frames"]]
    rest_cls = [c for c in plan["pose_classes"] if c["id"] == "rest"][0]
    families = plan["motion_families"]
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
        asset_meta = dict(a, exists=True)
        bone_rest = plan["directions"][0]["bone"]
        rest_proto = P.build(_protocol_parts(plan, asset_meta, bone_rest, rest_cls["angle_deg"],
                                             axis="none", motion_family="rest"),
                             schema=P.SCHEMA_V2)
        rows = _run(blender, command_for(blender, blend, a, bone_rest, rest_cls["angle_deg"],
                                        "calib_%s_rest" % aid, axis="world_y"),
                    "calib_%s_rest" % aid)
        reads = [{"f": f, "depth_mm": next(r["depth"] for r in rows if r["f"] == f)}
                 for f in rest_frames]
        spread = max(x["depth_mm"] for x in reads) - min(x["depth_mm"] for x in reads)
        consistent = spread <= tol
        rest_mm = next(x["depth_mm"] for x in reads if x["f"] == rest_frames[0])
        diag = summarize(rows, rest_mm)["diagnostic_all_frames_min"]
        rec = {
            "asset_id": aid,
            "blend": a["blend"],
            "evidence": a.get("evidence"),
            "file_sha256": a.get("file_sha256"),
            "mesh_fingerprint": a.get("mesh_fingerprint"),
            "geometry_status": a.get("geometry_status"),
            "provenance_status": a.get("provenance_status"),
            "independence": a.get("independence"),
            "provenance_evidence": a.get("provenance_evidence"),
            "provenance_note": a.get("provenance_note"),
            "skeleton_signature": a.get("skeleton_signature"),
            "source_geometry_id": a.get("source_geometry_id"),
            "quality_label": a.get("quality_label"),
            "reference_id": "%s_rest_v1" % aid,
            "reference": {
                "reference_id": "%s_rest_v1" % aid,
                "source": rr["source"],
                "frames": rest_frames,
                "selection_rule": rr["selection_rule"],
                "reads": reads,
                "spread_mm": round(spread, 3),
                "max_spread_mm": tol,
                "consistent": consistent,
                "selected_frame": rest_frames[0],
                "selected_mm": round(rest_mm, 3),
                "protocol": rest_proto,
                "note": ("两帧未驱动读数不一致 → 只报告差异，不选较小值，本资产不参与 Δ 计算"
                         if not consistent else "f%d/f%d 互校一致（容差 %.2fmm）"
                         % (rest_frames[0], rest_frames[1], tol)),
            },
            "cells": [],
            "diagnostic_all_frames_min": diag,
        }
        if not consistent:
            rec["status"] = "reference_inconsistent"
            out_assets.append(rec)
            log("!! %s 未驱动帧读数不一致：%s" % (aid, reads))
            continue
        cell_labels = (a.get("cell_quality_labels") or {})
        for fam in families:
            for pose in fam["pose_levels"]:
                for d in plan["directions"]:
                    tag = "calib_%s_%s_%s_%s" % (aid, fam["id"], pose["id"], d["id"])
                    rows_c = _run(blender, command_for(blender, blend, a, d["bone"],
                                                      pose["angle_deg"], tag, axis=fam["axis"],
                                                      axis2=fam.get("axis2"),
                                                      angle2=pose.get("angle2_deg")), tag)
                    cell = summarize(rows_c, rest_mm)
                    proto = P.build(_protocol_parts(plan, asset_meta, d["bone"], pose["angle_deg"],
                                                    axis=fam["axis"], motion_family=fam["id"],
                                                    axis2=fam.get("axis2"),
                                                    angle2=pose.get("angle2_deg")),
                                    schema=P.SCHEMA_V2)
                    key = "%s/%s/%s" % (fam["id"], pose["id"], d["id"])
                    cell.update({"motion_family": fam["id"], "axis": fam["axis"],
                                 "axis2": fam.get("axis2"), "angle2_deg": pose.get("angle2_deg"),
                                 "pose_class": pose["id"], "direction": d["id"],
                                 "status": "MEASURED",
                                 "rest_ref_mm": round(rest_mm, 3),
                                 "protocol_id": proto["protocol_id"],
                                 "protocol_family_id": proto["family_id"],
                                 "angle_deg": pose["angle_deg"], "bone": d["bone"],
                                 "reference_id": rec["reference_id"],
                                 "protocol": proto,
                                 "quality_label": cell_labels.get(key)})
                    rec["cells"].append(cell)
                    log("CELL %s %-13s %-6s %-5s peak=%.2f@f%d Δ=%.2f pts=%d/%d" % (
                        aid, fam["id"], pose["id"], d["id"], cell["peak_mm"], cell["peak_frame"],
                        cell["delta_mm"], cell["peak_point_count"], cell["max_point_count"]))
        rec["asymmetry"] = {fam["id"]: A.analyze_direction_asymmetry(rec["cells"], fam["id"])
                            for fam in families}
        rec["status"] = "sampled"
        out_assets.append(rec)

    matrix = {
        "_note": "标定采样矩阵（观测值，不是合格线）。阈值仍在 configs/skirt_pen_gate.json。",
        "schema_version": 2,
        "name": plan["name"],
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "plan": "configs/skirt_calib_matrix.json",
        "skeleton_family": plan["skeleton_family"],
        "pose_classes": plan["pose_classes"],
        "motion_families": plan["motion_families"],
        "directions": plan["directions"],
        "measurements": plan["measurements"],
        "quality_labels": plan["quality_labels"],
        "reference_rule": rr,
        "scope": plan.get("scope"),
        "calibration_evidence": {
            fam: {"status": (((plan.get("scope") or {}).get("status_by_motion") or {}).get(fam)
                             or "NOT_SAMPLED"),
                  "priority": ((plan.get("scope") or {}).get("priority") or {}).get(fam),
                  "observed_max_deg": ((plan.get("scope") or {}).get("observed_max_deg") or {}).get(fam),
                  "assets": []}
            for fam in ((plan.get("scope") or {}).get("motion_families", []) or [])
            + ((plan.get("scope") or {}).get("excluded_motion_families", []) or [])
        },
        "protocol_spec": plan["protocol"],
        "registry": plan["registry"],
        "assets": out_assets,
        "skipped_assets": skipped,
        "thresholds": {"source": "configs/skirt_pen_gate.json",
                       "max_delta_mm": None, "max_absolute_mm": None,
                       "note": "本表不产生阈值，也不从读数分布取 P95/均值。"},
    }
    audit = A.assess_readiness(matrix, plan)
    matrix["audit"] = audit
    matrix["coverage"] = {"assets_sampled": audit["assets_sampled"],
                          "assets_geometry_distinct": audit["assets_geometry_distinct"],
                          "assets_provenance_unknown": audit["assets_provenance_unknown"],
                          "assets_required": audit["assets_required"],
                          "pose_classes": len(plan["pose_classes"]),
                          "directions": len(plan["directions"]),
                          "cells_measured": sum(len(a["cells"]) for a in out_assets),
                          "protocol_families": len(audit["protocol_families"])}
    matrix["calibration_status"] = audit["calibration_status"]
    matrix["calibration_status_note"] = audit["status_note"]
    return matrix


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
    from core import blender_path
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
    write_json(out, m, indent=1, newline=True)
    print("MATRIX %s assets=%d/%d status=%s families=%d" % (
        out, m["coverage"]["assets_sampled"], m["coverage"]["assets_required"],
        m["calibration_status"], m["coverage"]["protocol_families"]))
    return 0 if m["coverage"]["assets_sampled"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
