# -*- coding: utf-8 -*-
"""split_dispatch.py — 整模拆件策略的**唯一决策点**

为什么要有（2026-12-17 蕾娜混元整模实测）：同一次试绑里，`bind_flow` 只调 `part_split`
（按连通岛拆；单壳整模只能出 1 件，随后被长壳规则判成 hair_long），而 `run.py bindchain`
早就接好「zone_split 优先、被单壳守卫挡回再 part_split --merge-zones」。两套编排各写
一份决策 → 新会话摸到哪条全凭运气；上次报告里「最大瓶颈」一半是路由问题，不是算法。

口径（两编排共用，改这里就够）：
  1. 先 `zone_split`：自带「最大壳 ≥50%」守卫；非单壳资产被挡回 rc=2，**不改场景**
  2. 再 `part_split`：按连通岛拆；单壳整模由 `WholeBodyShell` 拒跑 rc=2

调用方：`bind/bind_flow.py` 的 split 段（`split_inprocess`）、`run.py bindchain --split`
（`run_via_blender`）。防回潮：`tests/test_split_dispatch.py` 钉住两个编排都走这里。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保仓库根在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))  # noqa: E402
from proc_io import run_capture  # noqa: E402
from infrastructure.registry.blender_path import blender_argv  # noqa: E402


import os

ZONE_SCRIPT = "tools/part/zone_split.py"
SHELL_SCRIPT = "part_split.py"


def choose_mode(vertex_counts, min_share=0.5):
    """一组绑定壳顶点数 → "zones"（最大壳 ≥ min_share，单壳资产）| "shells"（按连通岛）。"""
    counts = list(vertex_counts or [])
    if not counts:
        return "shells"
    return "zones" if (max(counts) / float(sum(counts))) >= min_share else "shells"


def split_inprocess(out_blend, out_json=None, mode="auto", hair_chain=None, segments=None):
    """在当前 bpy 场景里拆件（bind_flow 用）。→ (rc, tool)

    mode: auto（默认：zone 先，被守卫挡回 rc=2 再 shells）/ zones / shells。
    """
    from tools.part import zone_split
    from part import part_split
    mode = str(mode or "auto").lower()
    if mode in ("auto", "zones"):
        extra = ["--json", out_json] if out_json else []
        zrc = int(zone_split.main(["--out", out_blend, *extra]))
        if zrc == 0 and os.path.exists(out_blend):
            return 0, "zone_split"
        if mode == "zones" or zrc != 2:
            return (zrc or 1), "zone_split"
    args = ["--", "--out", out_blend]
    if hair_chain:
        args += ["--hair-chain", hair_chain, "--segments", str(segments)]
    rc = int(part_split.main(args))
    return rc, "part_split"


def run_via_blender(blender_exe, resolve_script, src_blend, out_blend, out_json, mode="auto"):
    """子进程里拆件（run.py bindchain 用）。→ (ok, rc, log, tool)"""
    import subprocess
    mode = str(mode or "auto").lower()

    def _run(script, extra):
        r = run_capture(blender_argv(str(blender_exe), str(resolve_script(script)), "--out", str(out_blend), *extra, blend=str(src_blend), exit_code=None, python_flag='--python'))
        ok = bool(r.returncode == 0 and os.path.exists(str(out_blend)))
        return ok, int(r.returncode), (r.stdout + r.stderr)

    if mode in ("auto", "zones"):
        ok, rc, log = _run(ZONE_SCRIPT, ["--json", str(out_json)])
        if ok:
            return True, rc, log, "zone_split"
        if mode == "zones" or rc != 2:
            return False, rc, log, "zone_split"
        # rc=2 = NO_SINGLE_SHELL 守卫挡回 → 退回按壳拆
    ok, rc, log = _run(SHELL_SCRIPT, ["--merge-zones", "--json", str(out_json)])
    return ok, rc, log, "part_split"