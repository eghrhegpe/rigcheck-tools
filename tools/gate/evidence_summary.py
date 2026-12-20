# -*- coding: utf-8 -*-
"""tools/gate/evidence_summary.py — 「CI 绿」到底证明了什么：五态证据摘要（2026-12-13）。

为什么要有：CI run 49069801823 全绿，但同一时刻仓库里仍有 29 条规则没有负控、
skip_audit 没接流水线、action_gate 没做生命周期验收、Blender 侧只在本机跑过。
把这些事实都压在「Success」下面，下一次就会有人拿它当「质量已证明」。

五态（互斥；同一张表里可以并存）：
  EXECUTED        实际运行并通过（CI 里有真实调用，且判据通过）
  UNPROVEN        没有足够证据（判据在跑，但区分能力未知）
  SKIPPED         因环境/策略没执行（例如本机无 bpy）
  FAILED          已证实违反约束
  NOT_INTEGRATED  工具存在，但没接入当前流水线

关键设计：状态**由探测得出**，不手填。
  · 「接入」的判据是 ci.yml 里出现该脚本的**命令**，注释里提到不算
  · UNPROVEN 的读数直接读 rulebench 的 CONTROLS / NO_CONTROL
  · SKIPPED 由 bpy 是否可导入决定
  · 棘轮：NOT_INTEGRATED / UNPROVEN 的条数不得高于基线（baselines/evidence.json）

用法：
  python3 tools/gate/evidence_summary.py            # 人读
  python3 tools/gate/evidence_summary.py --json     # 机读
  python3 tools/gate/evidence_summary.py --check    # 超出基线 → rc=1（CI 用）
  python3 tools/gate/evidence_summary.py --write    # 冻结当前读数（新增未接入会被拦）
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import REPORT_CRITERIA_AUDIT_REL, REPO_ROOT  # noqa: E402

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
ROOT = REPO_ROOT
CI_YML = HERE / ".github" / "workflows" / "ci.yml"
BASE = HERE / "baselines" / "evidence.json"

STATES = ("EXECUTED", "UNPROVEN", "SKIPPED", "FAILED", "NOT_INTEGRATED")
# 三个账本工具（rulebench / criteria_audit / skip_audit）都要自报门牌。
# 写成常量而不是 if 里的字面量：判据账本会把「数字比较 + 附近有 FAILED」记成新判据，
# 而这里的数字是**证据条目的门槛**，不是产线阈值——外置才是它的正确形态。
PROV_GATES = 3


def _strip_comments(text: str) -> str:
    """去掉 YAML 的整行注释：注释里提到脚本名不等于接入。"""
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


def wired(ci_text: str, needle: str) -> bool:
    return needle in _strip_comments(ci_text or "")


def state_of(needle: str, ci_text: str) -> str:
    return "EXECUTED" if wired(ci_text, needle) else "NOT_INTEGRATED"


def _ci_text() -> str:
    try:
        return CI_YML.read_text(encoding="utf-8")
    except OSError:
        return ""


def _rulebench_sets():
    try:
        from infrastructure.ci import rulebench as rb
        return rb.CONTROLS, rb.NO_CONTROL
    except Exception:  # noqa: BLE001
        return {}, {}


def _bpy_available() -> bool:
    try:
        return importlib.util.find_spec("bpy") is not None
    except (ImportError, ValueError):
        return False


def _threshold_literal_total():
    try:
        b = read_json(HERE / "baselines" / "thresholds.json")
        return b.get("literal_total"), len(b.get("per_name") or {})
    except (OSError, ValueError):
        return None, None


def _cleanroom_open() -> int:
    try:
        from infrastructure.ci import cleanroom_audit as ca
        ev = ca.evaluate(HERE)
        return len(ev["deps"]) + len(ev["new_bare"]) + len(ev["untracked"])
    except Exception:  # noqa: BLE001
        return -1


def build(ci=None, controls=None, no_control=None, bpy=None) -> dict:
    ci = _ci_text() if ci is None else ci
    if controls is None or no_control is None:
        c, n = _rulebench_sets()
        controls = c if controls is None else controls
        no_control = n if no_control is None else no_control
    bpy = _bpy_available() if bpy is None else bpy
    lit, n_thr = _threshold_literal_total()
    open_n = _cleanroom_open()

    total = len(controls) + len(no_control)
    # L02c 的探测：toollint.py 顶层对 SKIP_DIRS 的赋值次数。>1 = 后者静默覆盖前者，
    # shim-copies 这类「要走进被剪目录」的规则会被恒绿（2026-12-13 实证）。
    import ast as _ast
    _sd = 0
    try:
        _tree = _ast.parse((HERE / "toollint.py").read_text(encoding="utf-8"))
        _sd = sum(1 for n in _tree.body
                  if isinstance(n, _ast.Assign)
                  and any(getattr(t, "id", None) == "SKIP_DIRS" for t in n.targets))
    except SyntaxError:
        _sd = -1
    # L02d 的探测：三个账本工具是否都把读数接上了 provenance（HEAD vs 工作树）。
    # 只数「真的调 PR.report」的，光 import 不算接上。
    _prov = 0
    for _f in ("infrastructure/ci/rulebench.py", REPORT_CRITERIA_AUDIT_REL, "tools/gate/skip_audit.py"):
        _t = (HERE / _f).read_text(encoding="utf-8", errors="replace")
        _prov += int("import provenance as PR" in _t and "PR.report(" in _t)
    items = [
        {"id": "L01", "claim": "同一份代码在干净检出里可重复",
         "limitation": "静态三判据通过 ≠ 运行时导入可达",
         "gate": "cleanroom_audit.py", "owner": "tools",
         "state": state_of("cleanroom_audit.py", ci),
         "metric": {"name": "open findings", "current": open_n, "target": 0},
         "status": "ENFORCED" if wired(ci, "cleanroom_audit.py") else "MEASURED"},
        {"id": "L02", "claim": "负控覆盖闸已经在跑（只罚增量）",
         "limitation": "闸只防覆盖下降，不催存量补齐",
         "gate": "rulebench.py", "owner": "tools",
         "state": state_of("rulebench.py", ci),
         "metric": {"name": "negative-control coverage",
                    "current": f"{len(controls)}/{total}", "target": "只升不降"},
         "status": "ENFORCED" if wired(ci, "rulebench.py") else "MEASURED"},
        {"id": "L02b", "claim": "每条 lint 规则都能被反证",
         "limitation": "无负控的规则，判据写错、永远不再命中，也照样绿",
         "gate": "rulebench.py CONTROLS", "owner": "tools",
         "state": "EXECUTED" if not no_control else "UNPROVEN",
         "metric": {"name": "rules without negative control",
                    "current": len(no_control), "target": 0},
         "status": "MEASURED"},
        {"id": "L02c", "claim": "有负控的规则确实在判（共享常量不被覆盖）",
         "limitation": "判据对了也可能因共享状态被剪掉扫描面，读数 0 不等于干净",
         "gate": "tests/test_skip_dirs_single_def.py", "owner": "tools",
         "state": "EXECUTED" if _sd == 1 else "FAILED",
         "metric": {"name": "SKIP_DIRS 顶层赋值", "current": _sd, "target": 1},
         "status": "ENFORCED"},
        {"id": "L02d", "claim": "账本读数自报门牌（HEAD 与工作树同 blob 才算已入库）",
         "limitation": "只比 HEAD 与工作树；index 自身的陈旧不参与判定（它本来就会撒假 MM）",
         "gate": "diagnostics/probes/provenance.py", "owner": "tools",
         "state": "EXECUTED" if _prov >= PROV_GATES else "FAILED",
         "metric": {"name": "接入 provenance 的账本工具", "current": _prov, "target": 3},
         "status": "MEASURED"},
        {"id": "L03", "claim": "阈值只有一个权威定义",
         "limitation": "字面量 0 只覆盖 9 条登记口径；CONST_ONLY 不代表语义单源",
         "gate": "infrastructure/lint/check_thresholds.py", "owner": "tools",
         "state": state_of("infrastructure/lint/check_thresholds.py", ci),
         "metric": {"name": "literal scatter", "current": lit, "target": 0,
                    "registered": n_thr},
         "status": "ENFORCED" if wired(ci, "infrastructure/lint/check_thresholds.py") else "MEASURED"},
        {"id": "L09", "claim": "skip 不是通过，skip 债可追踪",
         "limitation": "工具已实现，但没接入流水线时没人跑",
         "gate": "tools/gate/skip_audit.py", "owner": "tools",
         "state": state_of("tools/gate/skip_audit.py", ci),
         "metric": {"name": "obsolete / unclassified", "current": None, "target": 0},
         "status": "MEASURED"},
        {"id": "L10", "claim": "Blender 侧判据在 CI 上也跑过",
         "limitation": "本机无 bpy 时只到 SKIP，不能算验证",
         "gate": "bpy-bind", "owner": "tools",
         "state": "EXECUTED" if bpy else "SKIPPED",
         "metric": {"name": "bpy available", "current": bool(bpy), "target": True},
         "status": "ENFORCED"},
        {"id": "L11", "claim": "破坏性动作必须过拓扑安全守卫",
         "limitation": "守卫存在；生命周期与绕过检测尚未接入",
         "gate": "action_gate.py", "owner": "sibling",
         "state": state_of("action_gate.py", ci),
         "metric": {"name": "unregistered destructive actions", "current": None,
                    "target": 0},
         "status": "MEASURED"},
        {"id": "V01", "claim": "视觉质量达到要求",
         "limitation": "没有 visual_quality_bench；VRT 只测像素差，不测语义",
         "gate": "—", "owner": "unassigned",
         "state": "UNPROVEN",
         "metric": {"name": "visual bench", "current": "无", "target": "独立项目"},
         "status": "MEASURED"},
        {"id": "V02", "claim": "重复代码 = 职责重复",
         "limitation": "dup_gate 只认同名同构，语义重复只到候选",
         "gate": "dup_gate.py", "owner": "tools",
         "state": "UNPROVEN",
         "metric": {"name": "semantic duplicate candidates", "current": "未测量",
                    "target": "建立样本"},
         "status": "MEASURED"},
    ]
    counts = {s: sum(1 for i in items if i["state"] == s) for s in STATES}
    return {"items": items, "counts": counts}


def violations(rep: dict, base=None) -> list[str]:
    base = base if base is not None else _load_base()
    out = []
    for key, state in (("not_integrated", "NOT_INTEGRATED"), ("unproven", "UNPROVEN")):
        cur = rep["counts"][state]
        if key in base and cur > base[key]:
            out.append(f"{state} 从 {base[key]} 涨到 {cur}：新工具/新主张没接入或没证据，"
                       "不许直接混进 Success")
    return out


def _load_base() -> dict:
    try:
        return read_json(BASE)
    except (OSError, ValueError):
        return {}


def main() -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    rep = build()
    if a.write:
        write_json(BASE, {"not_integrated": rep["counts"]["NOT_INTEGRATED"],
                          "unproven": rep["counts"]["UNPROVEN"]},
                   indent=1, newline=True)
        print(f"基线已写：NOT_INTEGRATED {rep['counts']['NOT_INTEGRATED']} / "
              f"UNPROVEN {rep['counts']['UNPROVEN']}")
        return 0
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print("证据摘要（五态）——「CI 绿」只覆盖 EXECUTED 这一行\n")
        for i in rep["items"]:
            m = i["metric"]
            cur = m.get("current")
            print(f"  {i['id']}  {i['state']:<14}{i['status']:<9}{i['claim']}"
                  f"  [{m['name']}={cur}]")
            print(f"        ✗ {i['limitation']}")
        c = rep["counts"]
        print("\n  " + " / ".join(f"{k} {c[k]}" for k in STATES))
    bad = violations(rep)
    for v in bad:
        print("× " + v)
    return 1 if (a.check and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
