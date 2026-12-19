# -*- coding: utf-8 -*-
"""bind/flow_support.py — bind_flow 阶段生命周期纯逻辑（不 import bpy，可单测）。

2026-12-19（锐评整改 P0）从 bind_flow.main() 抽出：
  - `run_report`  跑会写 JSON 的阶段：先删旧报告，只认这次新写出的文件
                  （复用 work 目录时，失败阶段不再读上一次运行残留的 03_audit/04_gate）；
  - `report_rc`   rc=0 但报告没产出 → 按失败收口（不许静默当成功）；
  - `old_rc_of`   最终退出码聚合：闸门(4) > 审计(3) > 视图(3) > 0；
  - `versioned_path`  自愈阶段产物不覆盖旧文件（manifest 里每个 sha 都对应一份可复现产物）。
"""
import os
import sys

from proc_io import read_json
from paths_hash import sha256_file as _sha256_file


def run_report(fn, args, path):
    """跑阶段 fn(args) 并读 path 的 JSON。返回 (rc, doc|None)。

    先删旧文件：若 fn 没写出新报告，doc 为 None（调用方用 report_rc 收口），
    绝不把上一次运行留下的同名报告当本次读数。
    """
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError as e:
        print(f"[WARN][PARSER] 清理旧报告失败 {os.path.basename(path)}：{e}", file=sys.stderr)
    rc = fn(args)
    if not os.path.isfile(path):
        print(f"[WARN][PARSER] {os.path.basename(path)} 未产出（rc={rc}）", file=sys.stderr)
        return rc, None
    try:
        return rc, read_json(path)
    except Exception as e:
        print(f"[WARN][PARSER] {os.path.basename(path)} 读取失败：{type(e).__name__}: {e}",
              file=sys.stderr)
        return rc, None


def report_rc(rc, doc):
    """阶段退出码：报告缺失/读坏时即使 rc=0 也按失败（4）收口。"""
    if doc is None:
        return rc if rc else 4
    return rc


def old_rc_of(rc, grc, views_enabled, vrc):
    """最终退出码（未启用严格六档时）：闸门(4) > 审计(3) > 视图(3) > 0。"""
    if grc != 0:
        return 4
    if rc != 0:
        return 3
    if views_enabled and vrc != 0:
        return 3
    return 0


def file_sha256(path):
    """文件完整 SHA-256（64 位 hex）。manifest 里所有叫 `sha256` 的字段都必须走这里，
    不得再用 sha16_file 的 16 位短指纹冒充。"""
    return _sha256_file(path)


# 端到端流默认全量转发给 bind_gate 的选项：闸门里真正的覆盖/模式开关不能再被
# bind_flow 的白名单吃掉（历史事故：flow 默认只扫两根上臂骨，腿/腰/前臂全盲）。
# 路径类参数（--json）由 gate_cli_args 自己给，不在此表里。
GATE_PASSTHROUGH = (
    "max-share", "min-cov", "min-move-mm", "min-moved-verts", "max-owner",
    "rigid-accessory-ext", "rigid-warn", "rigid-fail", "rigid-exempt-distal", "rigid-part-min",
    "deform-bones", "deform-check", "deform-x", "deform-z", "deform-model",
    "limit-skin", "limit-hair", "limit-cloth", "g6-abs-mm",
    "torso-check", "torso-bones", "torso-classes", "torso-deg", "torso-skin",
    "torso-abs-floor", "torso-spike-rate",
    "chain-mode", "finger-mode", "finger-expect", "finger-geo-ref", "finger-geo-tol",
    "finger-merge",
    "pen-check", "pen-hair-max", "pen-near",
    "clip-check", "clips", "clip-pick", "clip-step", "clip-dead", "clip-wild",
    "clip-max", "clip-min-bone-mm",
    "probe-bones", "probe-deg", "probe-empty", "part-min-verts", "tags", "arm",
    "union", "union-class", "engine", "hair-arm-exempt",
    "section-matrix", "section-px", "section-scale",
)


def gate_cli_args(o, gate_json):
    """组装 bind_gate 参数：保留旧白名单全部项，并转发探针/模式/阈值选项。

    未设置或空串的项不转发，让 bind_gate 使用自己的默认值（当前默认探针 wide）。
    """
    args = ["--", "--json", gate_json, "--quiet"]
    for k in GATE_PASSTHROUGH:
        v = o.get(k)
        if v is not None and str(v) != "":
            args += ["--" + k, str(v)]
    return args


def versioned_path(path, tag):
    """阶段产物版本化路径：`02_reheat.blend` + `rigid` → `02_reheat_rigid.blend`。"""
    root, ext = os.path.splitext(path)
    return f"{root}_{tag}{ext}"
