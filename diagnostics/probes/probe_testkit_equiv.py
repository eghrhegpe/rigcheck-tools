# -*- coding: utf-8 -*-
"""probe_testkit_equiv.py — 把 25 个 test_*.py 的 runner 换成 testkit 之后，逐字节对账。

钉的是**可观测行为**，不是源码长相：同一份文件的两个版本（git HEAD 与工作区），
在同一 cwd、同一真实路径下各跑一次，比较 stdout+stderr+退出码，必须逐字节相同。

两个必须踩过的坑（都曾让这个探针假绿/假红）：
1. **cwd 与 `__file__` 位置都会改结果**。`test_eye_island` 用
   `Path(__file__).resolve().parents[1]` 找真树资产——把 HEAD 版本丢到 `/tmp` 跑，
   它会走"跳过"分支，diff 只报一行缺失，看起来像改坏了。所以基线副本必须放回
   `_rigcheck/` 下（`_abh_<name>.py`），跑完即删。
2. **临时目录名每次都变**。`test_shell_slice` 把 tmpdir 路径打进 stdout，
   必须先把 `/tmp/tmpXXXXXXXX` 归一成 `/tmp/TMP` 再比。

用法：
    python _rigcheck/probe_testkit_equiv.py            # 全量
    python _rigcheck/probe_testkit_equiv.py -- <name…>  # 只比这几件（不带 .py）
退出码：0 全同 / 1 有差异 / 3 git 取不到基线。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402


import re
import shutil
import subprocess
import sys
from pathlib import Path

from paths_hash import TOOL_REPO_ROOT  # noqa: E402  工具仓根唯一来源
HERE = TOOL_REPO_ROOT
BASE = "HEAD"
TMPDIR_RE = re.compile(r"/tmp/tmp[A-Za-z0-9_]+")
# 时间戳天生随运行时刻变（test_gate_snapshot 会打"盘上一条 <mtime>"），比之前先归一
TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")
# test_gate_snapshot 是**状态相关**的测试（读当前树）；同版本连跑两次输出就不同（已实测），
# 所以只比它的 runner 语义（✓/× 行、末行结论、退出码），数量类行先归一。
STATE_RE = re.compile(r"(变化|快照) \d+ 项")

CASES = """test_hand_accept test_hand_pose test_hand_web_blend test_hand_web_cut test_weight_cross
test_bone_views test_hand_finger_bones test_mesh_guard test_run_hand test_hand_views
test_uv_hot_view test_body_meter test_split_gate test_metrics_pure test_shot_pixgate
test_eye_island test_glb_morph test_bind_audit test_bind_flow test_defrig_build
test_head_follow test_part_split test_shell_slice test_weight_rebind test_probe_policy
test_gate_cache test_gate_snapshot test_tool_registry""".split()

# 状态相关件：输出本身随树状态变（同版本连跑两次就不同），只能比"跑表语义"——
# 用例名集合、每条 ✓/×、末行结论、退出码。比正文等于比两次不同的树。
STRUCT_ONLY = {"test_gate_snapshot"}
TIMEOUT = 300


def _run(path: Path):
    try:
        p = run_capture([sys.executable, str(path)], cwd=str(HERE), timeout=TIMEOUT)
        out, code = p.stdout + p.stderr, p.returncode
    except subprocess.TimeoutExpired:
        out, code = "<timeout>", -9
    out = STATE_RE.sub(r"\1 <N> 项", TS_RE.sub("<TS>", TMPDIR_RE.sub("/tmp/TMP", out)))
    return out, code


def _fold(name, res):
    out, code = res
    if name in STRUCT_ONLY:
        keep = [ln for ln in out.splitlines() if ln[:1] in ("✓", "×") or ln.startswith("结果：")]
        return "\n".join(keep), code
    return out, code


def _head_text(name: str):
    try:
        return run_capture(["git", "show", f"{BASE}:{name}.py"], cwd=str(HERE), check=True).stdout
    except subprocess.CalledProcessError:
        return None


def check(name: str):
    src = _head_text(name)
    if src is None:
        return "NOBASE", "git 无 %s:%s.py" % (BASE, name)
    tmp = HERE / ("_abh_" + name + ".py")
    tmp.write_text(src, encoding="utf-8")
    try:
        a = _run(tmp)
    finally:
        tmp.unlink(missing_ok=True)
    a = _fold(name, a)
    b = _fold(name, _run(HERE / (name + ".py")))
    if a == b:
        return "SAME", "exit=%d 行=%d" % (a[1], len(a[0].splitlines()))
    la, lb = a[0].splitlines(), b[0].splitlines()
    first = next((i for i in range(max(len(la), len(lb)))
                  if (la[i] if i < len(la) else None) != (lb[i] if i < len(lb) else None)), -1)
    detail = "exit %d→%d，首个差异行 %d: %r → %r" % (
        a[1], b[1], first + 1,
        la[first] if 0 <= first < len(la) else "<EOF>",
        lb[first] if 0 <= first < len(lb) else "<EOF>")
    return "DIFF", detail


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    names = argv or CASES
    bad = nobase = 0
    for n in names:
        st, detail = check(n)
        if st == "DIFF":
            bad += 1
        elif st == "NOBASE":
            nobase += 1
        print("%-6s %-24s %s" % (st, n, detail))
    print("\n%d/%d 逐字节相同，%d 差异，%d 取不到基线" % (len(names) - bad - nobase, len(names), bad, nobase))
    if nobase:
        return 3
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
