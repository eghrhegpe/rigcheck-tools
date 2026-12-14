"""skirt_follow_experiment.py — static vs bone_follow 对照实验（同一批 36 格动作，只改跟随层）

    python3 skirt/skirt_follow_experiment.py            # 全量：2 资产 × 36 格 × 2 工况
    python3 skirt/skirt_follow_experiment.py --dry-run
    python3 skirt/skirt_follow_experiment.py --asset miko_card2_full_body_skirt

为什么要有（2026-12-14 裁决 SKIRT-FOLLOW-GATE-V1）：89mm 是 static 工况读数，接跟随驱动后
能消掉多少、剩下的穿透落在哪，直接决定下一轮该投「跟随」还是「列间/碰撞」。本脚本只做对照：

  ① 每格跑两次（static / bone_follow），驱动曲线、角度、轴、资产完全相同；
  ② 两次的 follow_mode / follow_config_id 进协议 → 两个 protocol_id，读数不许互相顶替；
  ③ 汇总逐格 Δ 与降幅百分比，**不拟合任何阈值**（两条阈值仍 null）。

口径限制：bone_follow 是确定性驱动层（无惯性/无碰撞），所以本实验回答的是
「基础跟随能消掉多少相对运动穿透」，不回答「列间缝和动态接触怎么解」。
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent           # _rigcheck/skirt/
ROOT = HERE.parent                               # _rigcheck/
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import skirt_calib_matrix as M  # noqa: E402
import skirt_follow as F        # noqa: E402
import skirt_protocol as P      # noqa: E402

DEFAULT_OUT = ROOT / "baselines" / "skirt_follow_experiment.json"
MODES = ("static", "bone_follow")


def _rest_mm(blender, blend, asset, plan, frame):
    rows = M._run(blender, M.command_for(blender, blend, asset, plan["directions"][0]["bone"],
                                        0.0, "fx_rest_%s" % asset["asset_id"]),
                  "fx_rest_%s" % asset["asset_id"])
    return next(r["depth"] for r in rows if r["f"] == frame)


def _cell(blender, blend, asset, plan, fam, pose, d, mode):
    tag = "fx_%s_%s_%s_%s_%s" % (asset["asset_id"], fam["id"], pose["id"], d["id"], mode)
    rows = M._run(blender, M.command_for(blender, blend, asset, d["bone"], pose["angle_deg"], tag,
                                         axis=fam["axis"], axis2=fam.get("axis2"),
                                         angle2=pose.get("angle2_deg"), follow=mode), tag)
    return rows


def run(plan, blender, only_asset=None, log=print):
    follow_id = F.config_id()
    out = {"schema": "skirt_follow_experiment/1",
           "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
           "drive_script_sha256": P.sha256_file(M.POSE_FRAMES),
           "follow": {"driver": "skirt_follow.apply", "params": F.DEFAULT_PARAMS,
                      "config_id": follow_id, "modes": list(MODES)},
           "assets": []}
    for a in plan["assets"]:
        aid = a["asset_id"]
        if only_asset and aid != only_asset:
            continue
        blend = REPO / a["blend"]
        if not blend.is_file():
            log("SKIP %s" % aid)
            continue
        rest_frame = int(plan["reference_rule"]["frames"][0])
        rest = _rest_mm(blender, blend, a, plan, rest_frame)
        rec = {"asset_id": aid, "blend": a["blend"], "mesh_fingerprint": a.get("mesh_fingerprint"),
               "skeleton_signature": a.get("skeleton_signature"),
               "rest_ref_mm": round(rest, 3), "rest_frame": rest_frame, "cells": []}
        for fam in plan["motion_families"]:
            for pose in fam["pose_levels"]:
                for d in plan["directions"]:
                    cell = {"motion_family": fam["id"], "pose_class": pose["id"],
                            "direction": d["id"], "angle_deg": pose["angle_deg"],
                            "axis": fam["axis"], "axis2": fam.get("axis2"),
                            "angle2_deg": pose.get("angle2_deg")}
                    modes = {}
                    for mode in MODES:
                        rows = _cell(blender, blend, a, plan, fam, pose, d, mode)
                        sm = M.summarize(rows, rest)
                        proto = P.build(M._protocol_parts(
                            plan, a, d["bone"], pose["angle_deg"], axis=fam["axis"],
                            motion_family=fam["id"], axis2=fam.get("axis2"),
                            angle2=pose.get("angle2_deg"),
                            follow_mode=mode,
                            follow_config_id=None if mode == "static" else follow_id),
                            schema=P.SCHEMA_V2)
                        modes[mode] = {
                            "peak_mm": sm["peak_mm"], "peak_frame": sm["peak_frame"],
                            "points_at_peak": sm["peak_point_count"],
                            "max_points": sm["max_points"],
                            "max_points_frame": sm["max_point_count_frame"],
                            "delta_mm": round(sm["peak_mm"] - rest, 3),
                            "protocol_id": proto["protocol_id"],
                            "follow_config_id": None if mode == "static" else follow_id,
                        }
                        log("CELL %s %-13s %-6s %-5s %-11s peak=%.2f@f%d pts=%d" % (
                            aid, fam["id"], pose["id"], d["id"], mode,
                            sm["peak_mm"], sm["peak_frame"], sm["peak_point_count"]))
                    s, b = modes["static"], modes["bone_follow"]
                    cell["modes"] = modes
                    cell["effect"] = {
                        "reduction_mm": round(s["peak_mm"] - b["peak_mm"], 3),
                        "reduction_pct": (round((s["peak_mm"] - b["peak_mm"]) / s["peak_mm"] * 100.0, 1)
                                          if s["peak_mm"] > 1e-6 else None),
                        "points_delta": b["points_at_peak"] - s["points_at_peak"],
                        "protocol_id_changed": s["protocol_id"] != b["protocol_id"],
                    }
                    rec["cells"].append(cell)
        out["assets"].append(rec)
    out["summary"] = _summary(out)
    return out


def _summary(exp):
    rows = [c for a in exp["assets"] for c in a["cells"]]
    if not rows:
        return {}
    reds = [c["effect"]["reduction_pct"] for c in rows if c["effect"]["reduction_pct"] is not None]
    worst_static = max(rows, key=lambda c: c["modes"]["static"]["peak_mm"])
    worst_follow = max(rows, key=lambda c: c["modes"]["bone_follow"]["peak_mm"])
    return {
        "cells": len(rows),
        "cells_all_changed_protocol": all(c["effect"]["protocol_id_changed"] for c in rows),
        "reduction_pct_min": min(reds), "reduction_pct_median": sorted(reds)[len(reds) // 2],
        "reduction_pct_max": max(reds),
        "worst_static": {"asset_id": next(a["asset_id"] for a in exp["assets"] if worst_static in a["cells"]),
                         "motion_family": worst_static["motion_family"],
                         "pose_class": worst_static["pose_class"],
                         "direction": worst_static["direction"],
                         "peak_mm": worst_static["modes"]["static"]["peak_mm"],
                         "points": worst_static["modes"]["static"]["points_at_peak"]},
        "worst_bone_follow": {"asset_id": next(a["asset_id"] for a in exp["assets"] if worst_follow in a["cells"]),
                              "motion_family": worst_follow["motion_family"],
                              "pose_class": worst_follow["pose_class"],
                              "direction": worst_follow["direction"],
                              "peak_mm": worst_follow["modes"]["bone_follow"]["peak_mm"],
                              "points": worst_follow["modes"]["bone_follow"]["points_at_peak"]},
        "note": ("只做对照：本文件不产生阈值。static 格是 static_diagnostic，"
                 "bone_follow 格是 runtime；两者 protocol_id 必须不同。"),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=str(M.DEFAULT_PLAN))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--asset", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    plan = M.load_plan(a.plan)
    errs = M.plan_errors(plan)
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
            for fam in plan["motion_families"]:
                for pose in fam["pose_levels"]:
                    for d in plan["directions"]:
                        for mode in MODES:
                            print(" ".join(M.command_for(
                                bl, REPO / asset["blend"], asset, d["bone"], pose["angle_deg"],
                                "dry", axis=fam["axis"], axis2=fam.get("axis2"),
                                angle2=pose.get("angle2_deg"), follow=mode)))
        return 0
    exp = run(plan, bl, only_asset=a.asset)
    out = Path(a.out)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(exp, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(out)
    print("FOLLOWX %s cells=%d worst_static=%.2f worst_follow=%.2f" % (
        out, exp["summary"].get("cells", 0),
        exp["summary"]["worst_static"]["peak_mm"], exp["summary"]["worst_bone_follow"]["peak_mm"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())