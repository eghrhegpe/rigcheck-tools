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
sys.path.insert(0, str(HERE.parent))             # 引导：先让 paths_hash 可导入
sys.path.insert(0, str(HERE))
from proc_io import read_json, run_capture, write_json  # noqa: E402
from core.blender_path import blender_argv  # noqa: E402
from paths_hash import REPO_ROOT, TOOL_REPO_ROOT, sha256_file  # noqa: E402  主仓/工具仓根与文件摘要唯一实现
ROOT = TOOL_REPO_ROOT                            # _rigcheck/
REPO = REPO_ROOT                                 # 资产库根

import skirt_calib_matrix as M  # noqa: E402
import skirt_anatomical_side as AS  # noqa: E402
import skirt_experiment_identity as XI  # noqa: E402
import skirt_follow as F        # noqa: E402
import skirt_protocol as P      # noqa: E402

DEFAULT_OUT = ROOT / "baselines" / "skirt_follow_experiment.json"
DEFAULT_LOCK = ROOT / "baselines" / "skirt_identity_lock_v3.json"
MODES = ("static", "bone_follow")
DRIVER_REVISION = "bf-2"
COLLISION_MODE = "none"


def _rest_mm(blender, blend, asset, plan, frame):
    rows = M._run(blender, M.command_for(blender, blend, asset, plan["directions"][0]["bone"],
                                        0.0, "fx_rest_%s" % asset["asset_id"]),
                  "fx_rest_%s" % asset["asset_id"])
    return next(r["depth"] for r in rows if r["f"] == frame)


def asset_identity(blender, blend):
    """用 blender 侧的三身份脚本取 skeleton/geometry/weight/binding_revision。"""
    import subprocess
    import tempfile
    tmp = Path(tempfile.mkdtemp()) / "id.json"
    run_capture(blender_argv(str(blender), str(HERE / "skirt_binding_identity.py"), str(blend), "--json", str(tmp), factory_startup=True, exit_code=None),
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    d = read_json(tmp)
    return {"skeleton_identity": d["skeleton"]["identity"],
            "geometry_identity": d["geometry"]["identity"],
            "weight_identity": d["weight"]["identity"],
            "binding_revision": d["binding_revision"],
            "asset_sha256": sha256_file(blend)}


def _cell_identity(lock, ident, proto_id, fam_id, mode, follow_id, axis):
    """单格运行时身份快照 + 严格比对。返回 (snapshot, status, error)。"""
    actual = dict(ident)
    actual.update({
        "driver_revision": DRIVER_REVISION,
        "follow_config_id": None if mode == "static" else follow_id,
        "collision_mode": COLLISION_MODE,
        "baseline_class": "static_diagnostic" if mode == "static" else "runtime",
        "protocol_id": proto_id,
        "family_id": fam_id,
        "motion_axis": axis,
    })
    expected = XI.expected_from_lock(lock, proto_id, fam_id, mode,
                                     driver_revision=DRIVER_REVISION,
                                     collision_mode=COLLISION_MODE,
                                     follow_config_id=follow_id)
    try:
        XI.validate_identity(expected, actual)
        return actual, "OK", None
    except XI.IdentityError as e:
        return actual, "IDENTITY_REJECTED", {"code": e.code, "key": e.key, "detail": e.detail}


def _cell(blender, blend, asset, plan, fam, pose, d, mode):
    tag = "fx_%s_%s_%s_%s_%s" % (asset["asset_id"], fam["id"], pose["id"], d["id"], mode)
    rows = M._run(blender, M.command_for(blender, blend, asset, d["bone"], pose["angle_deg"], tag,
                                         axis=fam["axis"], axis2=fam.get("axis2"),
                                         angle2=pose.get("angle2_deg"), follow=mode), tag)
    return rows


def run(plan, blender, only_asset=None, log=print, identity_lock=None, require_identity=False,
        side_table=None):
    follow_id = F.config_id()
    lock = XI.load_lock(identity_lock) if require_identity else None
    sides = AS.load(side_table) if side_table else None
    out = {"schema": "skirt_follow_experiment/1",
           "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
           "drive_script_sha256": sha256_file(M.POSE_FRAMES),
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
        ident = asset_identity(blender, blend) if require_identity else None
        rest = _rest_mm(blender, blend, a, plan, rest_frame)
        rec = {"asset_id": aid, "blend": a["blend"], "mesh_fingerprint": a.get("mesh_fingerprint"),
               "skeleton_signature": a.get("skeleton_signature"),
               "identity": ident,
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
                        snap, st, err = (None, "UNCHECKED", None)
                        if require_identity:
                            snap, st, err = _cell_identity(lock, ident, proto["protocol_id"],
                                                           fam["id"], mode, follow_id, fam["axis"])
                            if sides is not None and st == "OK":
                                try:
                                    sf = AS.identity_side_fields(sides, d["id"])
                                    AS.check_identity(sf, dict(sf))
                                    snap = dict(snap, **sf)
                                except AS.SideError as se:
                                    st = "IDENTITY_REJECTED"
                                    err = {"code": se.code, "key": "anatomical_side", "detail": str(se)}
                        modes[mode] = {
                            "status": st, "identity": snap, "identity_error": err,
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
                    if require_identity:
                        rej = [m for m in modes.values() if m.get("status") == "IDENTITY_REJECTED"]
                        if rej:
                            cell["status"] = "IDENTITY_REJECTED"
                            cell["identity_error"] = rej[0]["identity_error"]
                    rec["cells"].append(cell)
        out["assets"].append(rec)
    out["identity_gate"] = {
        "required": bool(require_identity),
        "lock": (sha256_file(identity_lock) if require_identity else None),
        "lock_path": (str(identity_lock) if require_identity else None),
    }
    out["summary"] = _summary(out)
    out["summary"]["status"] = _status(out)
    out["summary"]["reproducibility"] = _repro_digest(out)
    return out


def _status(exp):
    cells = [c for a in exp["assets"] for c in a["cells"]]
    if any(c.get("status") == "IDENTITY_REJECTED" for c in cells):
        return "IDENTITY_REJECTED"
    return "MEASURED"


def _repro_digest(exp):
    """两个 digest 各证一件事，不合并：
      measurement_digest = 数值（峰值/点数/protocol_id）→ 证明「测出来的数没变」
      identity_digest    = 身份块（资产三身份 + 逐格工况身份 + 侧别字段）→ 证明「测的是同一件东西」
    只加身份字段时：measurement 不变、identity 必变；这才是正确的组合。
    """
    measurement = {"cells": [{"asset": a["asset_id"], "fam": c["motion_family"],
                              "pose": c["pose_class"], "dir": c["direction"],
                              "peak": {m: c["modes"][m]["peak_mm"] for m in MODES},
                              "pts": {m: c["modes"][m]["points_at_peak"] for m in MODES},
                              "proto": {m: c["modes"][m]["protocol_id"] for m in MODES}}
                             for a in exp["assets"] for c in a["cells"]]}
    identity = {"assets": [{"asset": a["asset_id"], "id": a.get("identity")} for a in exp["assets"]],
                "cells": [{"asset": a["asset_id"], "fam": c["motion_family"],
                           "pose": c["pose_class"], "dir": c["direction"],
                           "ident": {m: c["modes"][m].get("identity") for m in MODES}}
                          for a in exp["assets"] for c in a["cells"]]}
    return {"measurement_digest": XI.digest(measurement),
            "identity_digest": XI.digest(identity),
            "how": ("同参重跑：measurement_digest 必须相同；换身份（含侧别字段）时 identity_digest 必须变。"
                    "两个 digest 不许互相顶替")}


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
    ap.add_argument("--require-identity", action="store_true",
                    help="严格身份门禁：缺字段/null/格式坏/值不符都失败，实验标 IDENTITY_REJECTED")
    ap.add_argument("--identity-lock", default=str(DEFAULT_LOCK),
                    help="绑定身份锁（默认第九轮 v3）")
    ap.add_argument("--side-table", default=None,
                    help="静置几何审计得到的侧别表；给了就在每格身份块里带 direction_id+anatomical_side")
    ap.add_argument("--expect-identity-digest", default=None,
                    help="给了就要求 identity_digest 与之一致（换身份时应当不同，故意用来看差异）")
    ap.add_argument("--expect-digest", default=None,
                    help="重跑校验：给定 digest 必须复现，否则退出码 4")
    a = ap.parse_args(argv)
    plan = M.load_plan(a.plan)
    errs = M.plan_errors(plan)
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
            for fam in plan["motion_families"]:
                for pose in fam["pose_levels"]:
                    for d in plan["directions"]:
                        for mode in MODES:
                            print(" ".join(M.command_for(
                                bl, REPO / asset["blend"], asset, d["bone"], pose["angle_deg"],
                                "dry", axis=fam["axis"], axis2=fam.get("axis2"),
                                angle2=pose.get("angle2_deg"), follow=mode)))
        return 0
    lock = a.identity_lock
    if a.require_identity and not Path(lock).is_file():
        print("× 身份锁不存在：%s（拒绝在无锁情况下做身份门禁实验）" % lock)
        return 2
    exp = run(plan, bl, only_asset=a.asset, require_identity=a.require_identity,
              identity_lock=(lock if a.require_identity else None), side_table=a.side_table)
    out = Path(a.out)
    write_json(out, exp, indent=1, newline=True)
    rep = exp["summary"]["reproducibility"]
    print("FOLLOWX %s cells=%d worst_static=%.2f worst_follow=%.2f status=%s measurement=%s identity=%s" % (
        out, exp["summary"].get("cells", 0),
        exp["summary"]["worst_static"]["peak_mm"], exp["summary"]["worst_bone_follow"]["peak_mm"],
        exp["summary"]["status"], rep["measurement_digest"], rep["identity_digest"]))
    if env_digest := a.expect_digest:
        got = exp["summary"]["reproducibility"]["measurement_digest"]
        if got != env_digest:
            print("× 重跑不可复现：期望 %s，实得 %s" % (env_digest, got))
            return 4
    if a.expect_identity_digest and exp["summary"]["reproducibility"]["identity_digest"] != a.expect_identity_digest:
        print("× 身份 digest 不符：期望 %s，实得 %s" % (
            a.expect_identity_digest, exp["summary"]["reproducibility"]["identity_digest"]))
        return 4
    if exp["summary"]["status"] == "IDENTITY_REJECTED":
        bad = [(c["motion_family"], c["pose_class"], c["direction"], c.get("identity_error"))
               for aa in exp["assets"] for c in aa["cells"] if c.get("status") == "IDENTITY_REJECTED"]
        for b in bad[:5]:
            print("× IDENTITY_REJECTED %s" % (b,))
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
