"""skirt_motion_validity.py — 旧工况记录退场标记（第十轮 P2）

裁决（2026-12-14）：`motion_identity_invalid` **挂在单条工况记录上**，不挂在整个 baseline 全局。
理由：同一个文件里同时存在有效工况（`hip_flexion` 用 lat 轴，正确）和失效工况
（`hip_abduction` 用 world_y，对右腿实为内收；`combined_motion` 继承了轴向与侧别错误）。
全局标废会把仍然有效的工况一起丢掉。

边界（写死在输出里）：
  · 旧结果「在原协议下可复核」，不是算错 —— 保留原始数据、digest、判定；
  · 只是不能作为新运动身份下的比较证据 → `historical_evidence: true`；
  · 不覆盖原文件：本脚本只写一份带注释的副本，并在副本里记下原文件的 sha256。

    python3 skirt/skirt_motion_validity.py \
        --in baselines/skirt_follow_experiment.json \
        --out baselines/skirt_follow_experiment_v1_annotated.json
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))             # 引导：先让 paths_hash 可导入
sys.path.insert(0, str(HERE))
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import REPO_ROOT, TOOL_REPO_ROOT, sha256_file  # noqa: E402  主仓/工具仓根与文件摘要唯一实现
ROOT = TOOL_REPO_ROOT

import skirt_experiment_identity as XI  # noqa: E402

# 需要退场的轴：world_y 对右腿是内收（骨 R 在 x=-0.031、travel +X 朝中线），
# 第十轮起外展族统一用 abduct（右绕 +Y / 左绕 -Y）。
INVALID_AXES = ("world_y",)

RULES = {
    "hip_abduction": {
        "reason": "MOTION_AXIS_SEMANTICS_CHANGED",
        "why": "外展族原用 world_y，对右腿实为内收；左右运动身份不一致",
        "superseded": {"motion_axis": "abduct", "protocol_id": None,
                       "note": "第十轮 P5 用 abduct 重采后回填 protocol_id"},
    },
    "combined_motion": {
        "reason": "INHERITED_AXIS_AND_SIDE_MAPPING_ERRORS",
        "why": "第二轴继承 world_y（内收），并继承同版侧别映射错误",
        "superseded": {"motion_axis": "abduct", "protocol_id": None,
                       "note": "第十轮 P5 与 abduct 一并重采，保留屈曲/外展分量证据"},
    },
}


def cell_invalid(cell):
    """返回 (是否需要退场, 原因码, 说明)；只看这条工况自己的轴，不看文件全局。"""
    fam = cell.get("motion_family")
    axes = [a for a in (cell.get("axis"), cell.get("axis2")) if a]
    if fam in RULES and any(a in INVALID_AXES for a in axes):
        return True, RULES[fam]["reason"], RULES[fam]["why"]
    return False, None, None


def annotate(exp, source_sha):
    out = {"schema": "skirt_motion_validity/1",
           "source": {"file": None, "sha256": source_sha},
           "policy": {
               "scope": "per_case_record",
               "codes": ["MOTION_IDENTITY_INVALID"],
               "keeps": ["原始数据", "原始 digest", "原始判定"],
               "forbids": ["覆盖原文件", "混入新协议统计"],
               "meaning": "旧结果在原协议下可复核，但不能作为新运动身份下的比较证据",
           },
           "assets": []}
    n_inv = n_ok = 0
    for a in exp.get("assets", []):
        na = {"asset_id": a.get("asset_id"), "cells": []}
        for c in a.get("cells", []):
            bad, reason, why = cell_invalid(c)
            nc = dict(c)
            if bad:
                n_inv += 1
                rule = RULES[c["motion_family"]]
                nc["validity"] = {"status": "INVALID", "code": "MOTION_IDENTITY_INVALID",
                                  "reason": reason, "detail": why}
                nc["superseded_by"] = dict(rule["superseded"])
                nc["historical_evidence"] = True
            else:
                n_ok += 1
                nc["validity"] = {"status": "VALID", "code": None, "reason": None}
                nc["historical_evidence"] = False
            na["cells"].append(nc)
        out["assets"].append(na)
    out["counts"] = {"cells": n_inv + n_ok, "invalid": n_inv, "valid": n_ok}
    out["note"] = ("带 validity 的副本；原文件未改动。新协议统计只许用 validity=VALID 的工况，"
                   "INVALID 的只作历史证据。")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    src = Path(a.src)
    before = sha256_file(src)
    exp = read_json(src)
    out = annotate(exp, before)
    out["source"]["file"] = src.name
    after = sha256_file(src)
    if before != after:                       # 只读是硬要求，不是承诺
        print("× 源文件在读取过程中被改动：%s != %s" % (before[:12], after[:12]))
        return 2
    dst = Path(a.out)
    write_json(dst, out, indent=1, newline=True)
    print("MOTIONVALID %s cells=%d invalid=%d valid=%d sha=%s" % (
        dst.name, out["counts"]["cells"], out["counts"]["invalid"], out["counts"]["valid"],
        before[:12]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
