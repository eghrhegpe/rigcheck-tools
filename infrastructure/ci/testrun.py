# -*- coding: utf-8 -*-
"""testrun.py — 全仓测试统一入口：unittest 与 pytest 裸 assert 两种风格都能跑。

为什么需要它：仓里 109 个文件是 unittest.TestCase，44 个是 pytest 风格的
「裸 assert + test_ 函数」，而环境里没有 pytest。结果是后者长期没有被跑过，
判据分叉（uv_overlap 4.90% 假阳）就是在这个盲区里活了两周。

2026-12-11 补的第二层盲区：310 个 test_*.py 里有 92 个的判据全在 main() 里——
CI 的 discover 找不到用例、这里报 PASS_INLINE n=0，两边都绿、一条断言没跑
（core.verdict 的唯一测试 test_verdict.py 就在其中）。现在按 AST 分档：
  模块级有判据 → inline PASS（n 记真数，不重跑，那批带副作用）
  只在 main 里 → 子进程 `python file.py` 跑一次（mode=main）
  什么都没有   → NOTEST（存量进 testrun_notest_baseline.txt，新增判红）
  缺本机件（.work / rigcheck-dist）→ ENV（单独一档，带缺失路径，不混进 FAIL）

用法：
    python3 testrun.py                      # 全部（约 3 分钟，310 个文件）
    python3 testrun.py test_split_gate ...  # 指定文件（可略 .py）
    python3 testrun.py --staged             # **提交期用这个**：只跑 staged 同名 + 三个核心（实测 2~9s）
    python3 testrun.py --fast               # 只跑 baseline 里没登记 slow 的（仍要 3 分钟，不是快速门禁）
    python3 testrun.py --fast --budget 30   # 给 fast 一个上界：超预算的记 SKIP(budget)，rc=2
    python3 testrun.py --list               # 只列不跑
    python3 testrun.py --json /tmp/t.json
退出码：0 本轮通过（含既有环境豁免），1 有 FAIL/ERROR，2 找不到所选测试或运行未完成。

注：`--fast` 名字有误导——它只跳过 baseline 的 slow（约 14 个 bpy 件，占 4%），
310 个里 296 个照跑。真正的「快」是 `--staged`。全量回归请配 `--budget` 或交给 CI。
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from proc_io import append_jsonl  # noqa: E402
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import argparse
import ast
import atexit
import concurrent.futures
import importlib.util
import os
import subprocess
import tempfile
import textwrap
import time
import inspect
import io
import json
import math
import re
import sys
import traceback
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

# 从 `_rigcheck/infrastructure/ci/` 回到工具仓根。
ROOT = TOOL_REPO_ROOT
from rigcheck_util import VOLUME_ASSETS, VOLUME_DIST, get_roots  # noqa: E402
BASELINE = get_roots(tool_root=ROOT).reports_root / "testrun_baseline.json"
NOTEST_BASELINE = ROOT / "testrun_notest_baseline.txt"

#: `--blender` 档：把 `needs bpy` 的测试改用真 Blender 子进程跑。
#: 2026-12-11 实测：不加这一档，7 个 bpy 测试在本机 testrun 里**永不被覆盖**，
#: 而其中一个（test_repose）一跑就是 rc=2（unittest.main() 吃 blender argv，一个都没跑），
#: 另一个（test_bind_views_iso）有两个测试类定义在 __main__ 之后。盲区里真睡着东西。
#: 代价：每个 ~10~30s，全量 7 个约 1~2 分钟，所以默认关、显式开。
_BLENDER_MODE = False
# 内置默认：reports/ 被 .gitignore 忽略，外置基线可能不随仓库走，故写死一份兜底
DEFAULT_SLOW = ("test_archive.py", "test_baseline_store.py", "test_code_index.py",
                "test_gate_snapshot.py", "test_regression.py", "test_reports_root.py",
                "test_vrt_report.py", "test_xatlas_pack.py")
# known_fail 基线：只在 `--known-fails` 下生效，且必须写清为什么。空 = 一条都不容忍。
# 2026-12-11：test_comment_budget 已转绿（改棘轮 + 清 14 处引用），从名单移出。
DEFAULT_KNOWN = ()

# 分层（2026-12-11 实测，本机 4 核、串行）：319 个测试里
#   ≤1s   194 个 / 88s        ← 轻量层
#   >3s    19 个 / 258s(66%)  ← HEAVY 层
# 全量串行约 8.7 分钟（3 分钟那个数是 --jobs 4 的，而并行会假红——见 --jobs 的 help）。
# HEAVY 不是「不跑」，是「不在 --quick 跑」：默认层与 CI 照跑，只是在 --quick 下明确
# 打印「HEAVY=n 未跑」，不做成静默消失（那正是 DEFAULT_SLOW 踩过的坑）。
DEFAULT_HEAVY = (
    "test_view_selfcheck.py", "test_pose_negative.py",            # 逐像素 / 大循环
    "test_side.py", "test_deliver_rc.py",                          # rglob 全仓读 1131 个文件
    "test_gate_cache.py", "test_gate_refreeze.py", "test_gate_snapshot.py",
    "test_shot_base.py", "test_shot_contract.py",
    "test_facing_tripo.py", "test_content_energy.py", "test_doctor_readonly.py",
    "test_obj_three_uv.py", "test_ledger_metrics.py", "test_ledger_reach.py",
    "test_toollint_scripts_increment.py", "test_cli_json.py", "test_g1gate_glb.py",
    # 2026-12-20 实测：这三件起大量真 Blender 子进程（116s / 45s / 33s），
    # 不在 quick 的 HEAVY 层里会把 --quick 直接拖到 3 分钟以上；默认层/CI 照跑。
    "test_bone_p0_blender.py", "test_bone_p0_blender_cover_trim.py",
    "test_bone_p0_blender_live_map.py",
    "test_argv_scanners_spec.py", "test_b1probe_eye_width.py",
    # chain_*_blender 四件各起多次真 Blender 子进程（test_chain_gap_blender 实测 54s）；
    # test_cli_fuzz 逐个起 24 个子进程（实测 25s）。
    "test_chain_gap_blender.py", "test_chain_gate_blender.py",
    "test_chain_p0_blender.py", "test_chain_p1_blender.py", "test_cli_fuzz.py",
    # 2026-12-20 预算实测 >8s 的活跃测试（此前漏登记，--quick 会在它们身上卡住）。
    "test_p0_blender.py", "test_p1_blender.py", "test_parse_argv_spec.py",
    "test_json_write_unified.py", "test_cross_family_import.py",
    "test_foot_pose_shared.py", "test_bypass_log.py", "test_cleanroom_audit.py",
    "test_cli_fail_shared.py", "test_gate_regression.py",
    "test_provenance_wiring.py", "test_proc_io_git.py", "test_path_portability.py",
    "test_riglib_single_def.py", "test_proc_io_run_capture.py",
    "test_scene_boot_shared.py", "test_skirt_zero_cross_nomeasure.py",
    "test_shadow_import_gate.py", "test_sha256_unified.py",
    "test_skirt_depth_frames_override.py",
)

# These enforce real repository contracts, not fixture behavior.
# Even an external heavy profile must not put them back on the quick path.
LIVE_TREE_TESTS = frozenset({"test_path_architecture_live.py", "test_toollint_family_live.py"})

# 断言「墙钟耗时」的测试：它们验的是单次调用 <3s、2048 耗时 ≥ 2×512 这类时间关系。
# 并行抢核时同一段代码会慢 2~4 倍，这类断言在 --jobs>1 下必然红，而且红得没有信息量
# （不是被测逻辑变了，是机器被别的进程占着）。所以并行档直接不跑，并打印原因。
# 这是「性能断言与并行不兼容」的分类，不是「它红了所以躲开它」。
WALLCLOCK_TESTS = ("test_uv_gutter_resolution.py",)
from proc_io import write_json, read_json, run_capture, git_argv, py_argv  # noqa: E402

# 超时阶段诊断：子进程把极少量阶段点写到临时 jsonl（由父进程设置环境变量），
# 父进程超时后据此区分「导入卡住 / 测试执行卡住 / 子进程等待」，并用 faulthandler
# 在超时前 2s 打出 Python 栈尾。默认不写盘：只有 testrun 自己拉起的隔离 worker 才带环境变量。
_TRACE_PATH = os.environ.get("RIGCHECK_TESTRUN_TRACE")
_TRACE_T0 = time.monotonic()
_TRACE_WARNED = False


def _trace(event):
    global _TRACE_WARNED
    if not _TRACE_PATH:
        return
    try:
        append_jsonl(_TRACE_PATH, {"event": event,
                                   "at": round(time.monotonic() - _TRACE_T0, 3)},
                     ensure_ascii=False)
    except OSError as e:
        if not _TRACE_WARNED:
            print(f"testrun 阶段追踪写入失败（{e}），本轮超时诊断可能缺阶段信息", file=sys.stderr)
            _TRACE_WARNED = True


def _read_trace(path):
    events = []
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return events
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("event"):
            events.append(item)
    return events


def _raw_text(raw):
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return str(raw)


def _stack_lines(blob, limit=4):
    lines = [ln.strip() for ln in (blob or "").splitlines() if ln.strip()]
    frames = [ln for ln in lines if ln.startswith('File "')]
    # faulthandler 先打最内层（卡住的那一帧），取前几帧才能保留真正的热点函数。
    picked = frames[:limit]
    last = lines[-1] if lines else ""
    if last and not last.startswith('File "') and last not in picked:
        picked.append(last[:180])
    if not picked:
        picked = [ln[:180] for ln in lines[-3:]]
    return [ln[:200] for ln in picked]


def _timeout_diag(trace_events, blob, timeout):
    last = trace_events[-1] if trace_events else {}
    phase = last.get("event") or "unknown"
    low = (blob or "").lower()
    if phase == "import_start":
        suspect = "python_import"
    elif "blender" in low:
        suspect = "blender_startup"
    elif any(tok in low for tok in ("subprocess", "run_capture", "waitpid", "popen", "git ")):
        suspect = "subprocess_wait"
    elif phase == "import_done":
        suspect = "test_execution"
    elif phase == "worker_start":
        suspect = "test_bootstrap"
    else:
        suspect = "unknown"
    diag = {"phase": phase, "suspected_bottleneck": suspect,
            "timeout_s": timeout, "events": trace_events[-12:]}
    if isinstance(last.get("at"), (int, float)):
        diag["last_event_at_s"] = last["at"]
    stack = _stack_lines(blob)
    if stack:
        diag["stack_excerpt"] = stack
    tail = [ln.strip()[:200] for ln in (blob or "").splitlines() if ln.strip()][-3:]
    if tail:
        diag["output_tail"] = tail
    return diag


def _enrich_timeout(rep, timeout):
    diag = dict(rep.get("diag") or {})
    diag["timeout_s"] = timeout
    if "_secs" in rep:
        diag["wall_s"] = rep["_secs"]
    if "_queue_s" in rep:
        diag["queue_s"] = rep["_queue_s"]
    at = diag.get("last_event_at_s")
    if isinstance(at, (int, float)) and isinstance(rep.get("_secs"), (int, float)):
        diag["since_last_event_s"] = round(max(0.0, rep["_secs"] - at), 2)
    rep["diag"] = diag
    return rep


def _exc_text(exc):
    parts = []
    for raw in (getattr(exc, "stderr", None), getattr(exc, "stdout", None)):
        text = _raw_text(raw)
        if text:
            parts.append(text)
    return "\n".join(parts)


def _cp_text(cp):
    parts = []
    for raw in (getattr(cp, "stderr", None), getattr(cp, "stdout", None)):
        text = _raw_text(raw)
        if text:
            parts.append(text)
    return "\n".join(parts)


def _load(path):
    name = path.stem
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _needs_bpy(exc):
    txt = repr(exc) + str(exc)
    return "bpy" in txt or "bmesh" in txt or "mathutils" in txt


def _run_via_blender(path, report, timeout):
    """`--blender` 档：真 Blender 跑该测试，rc≠0 就是 FAIL。

    用 `--python-exit-code 1` 让脚本内异常不被 Blender 吞成 rc=0（这正是本轮补的那批）。
    """
    from infrastructure.registry import blender_path
    exe = blender_path.try_find()
    if not exe:
        report.append({"file": path.name, "status": "SKIP", "why": "needs bpy（本机无 blender）", "n": 0})
        return "SKIP"
    try:
        cp = run_capture(blender_path.blender_argv(exe, str(path), factory_startup=True,
                                                   exit_code="1", python_flag="--python"),
                         cwd=str(ROOT), timeout=timeout)
    except subprocess.TimeoutExpired:
        report.append({"file": path.name, "status": "TIMEOUT", "n": 0,
                       "why": f">{timeout}s（blender）"})
        return "TIMEOUT"
    blob = (cp.stdout or "") + (cp.stderr or "")
    n = len(re.findall(r"^(?:ok |PASS |\.\.\. ok)", blob, re.M))
    if cp.returncode == 0:
        if "跳过（不算通过）" in blob:
            report.append({"file": path.name, "status": "ENV", "n": n, "mode": "blender",
                           "why": "自报跳过（本机缺输入，拒绝算通过）"})
            return "ENV"
        report.append({"file": path.name, "status": "PASS", "n": n, "mode": "blender"})
        return "PASS"
    env = _env_missing(blob)
    if env:
        report.append({"file": path.name, "status": "ENV", "n": n, "mode": "blender",
                       "why": env})
        return "ENV"
    tail = [l for l in (cp.stdout or "").strip().split("\n") if l.strip()][-3:]
    report.append({"file": path.name, "status": "FAIL", "n": n, "mode": "blender",
                   "detail": tail or [blob.strip().split("\n")[-1][:120]]})
    return "FAIL"


_MAIN_JUDGE = ("check", "ok", "ck", "fail", "assert_", "expect")


def _judgement_counts(path):
    """(模块级判据数, __main__ 块内判据数)，函数调用按 2 跳闭包计入。

    按 AST 数，不按「跑没跑」看：内联 import 会执行模块级语句，但 main() 不会。
    2026-12-11 实测：92 个 test_*.py 的判据全在 main() 里（多为 `def main(): …assert…` +
    `if __name__: main()` 两段式），两个闸门都报绿、一条断言没跑——core.verdict 的唯一
    测试 test_verdict.py 就在其中，testrun 报 PASS_INLINE n=0。
    所以这里必须把「main() 里调的 check_all() 里才有 assert」也算进来，否则刚好漏掉最常见那种。
    """
    try:
        t = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, OSError, UnicodeDecodeError):
        return 0, 0

    def _direct(nodes):
        n = 0
        for node in nodes:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Assert):
                    n += 1
                elif isinstance(sub, ast.Call):
                    f = sub.func
                    if (getattr(f, "id", "") or getattr(f, "attr", "")) in _MAIN_JUDGE:
                        n += 1
        return n

    def _calls(nodes):
        out = set()
        for node in nodes:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    nm = getattr(sub.func, "id", None)
                    if nm:
                        out.add(nm)
        return out

    funcs = {}
    for node in t.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = [n for n in node.body]
            funcs[node.name] = (_direct(body), _calls(body))
    score = {k: v[0] for k, v in funcs.items()}
    for _ in range(2):                                  # 两跳足够 main→check_all→assert
        score = {k: funcs[k][0] + sum(score.get(c, 0) for c in funcs[k][1] if c != k)
                 for k in funcs}

    # 2026-12-15 修假绿：原来 `len(live)` 把「模块级调了本文件里任意一个函数」当判据入口，
    # 于是造夹具的 `V(...)` / `png(...)` / `case(...)` 也能顶替一个真判据 → mod_n≥1 →
    # 走 PASS_INLINE 不重跑，而断言全在 main() 里由 `if __name__` 调起，一条都没执行
    # （实测 8 个文件：test_image_size 改期望值直接跑 rc=1，门禁仍报 PASS_INLINE=1）。
    # 现在只有「能产生判定后果」的被调函数才算入口：
    #   assert / 判据名调用 / exit|SystemExit / 往 FAIL|BAD|WRONG|ERR 列表累积。
    # 判据助手常被包装两层（main → check_all → assert），所以仍做两跳闭包；
    # 内嵌函数（main() 里定义的 t_*）原来是漏算的，这里一并展开。
    _LIST_SUFFIX = ("FAIL", "BAD", "WRONG", "ERR")

    def _judging_body(fn):
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Assert):
                return True
            if isinstance(sub, ast.Raise) and "SystemExit" in ast.unparse(sub):
                return True
            if isinstance(sub, ast.Call):
                f = sub.func
                nm = getattr(f, "id", "") or getattr(f, "attr", "")
                if nm in _MAIN_JUDGE or nm == "exit":
                    return True
                tgt = (getattr(getattr(f, "value", None), "id", "") or "").upper()
                if nm in ("append", "add", "extend") and tgt.endswith(_LIST_SUFFIX):
                    return True
        return False

    _all_fn = {}
    for node in ast.walk(t):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _all_fn.setdefault(node.name, node)          # 内嵌同名取第一处，够用
    judging = {n for n, fn in _all_fn.items() if _judging_body(fn)}
    for _ in range(2):                                   # main → helper → 判据，两跳
        judging |= {n for n, fn in _all_fn.items()
                    if any(c in judging for c in _calls([fn]))}

    def _block(nodes, strict=False):
        # 「调了东西」也算判据入口：test_toollint_banner 是 `ok = fn()` 自己累加 bad，
        # 既无 assert 也无 check()，只看那两样会误判成 NOTEST（2026-12-11 实测）。
        # 但入口必须真有判定后果（见上），否则造夹具的函数会把文件顶成 inline 假绿。
        live = [c for c in _calls(nodes) if c in judging]      # 调本文件的判据函数
        bare = [c for c in _calls(nodes) if c in funcs and c not in judging]
        loops = sum(1 for n in nodes for _ in ast.walk(n) if isinstance(n, ast.For))
        # `testkit.sweep(globals(), …)` 第三种约定：扫本模块所有函数跑（test_body_meter 7 例
        # 21 个 assert 就藏在 t_* 里，既不是 test_ 前缀也没有循环——只数前三种会误判 NOTEST）
        # 但必须真的是 sweep：`rebind_snapshots(globals())` 也收 globals()，它只重绑夹具路径，
        # 一条判据都不跑（test_bone_census / test_rig_health 5 个文件就靠它顶成 inline 假绿）。
        sweeps = sum(1 for n in nodes for c in ast.walk(n)
                     if isinstance(c, ast.Call) and "sweep" in (
                         (getattr(c.func, "id", "") or getattr(c.func, "attr", "")).lower())
                     for a in c.args if isinstance(a, ast.Call)
                     and getattr(a.func, "id", "") == "globals")
        # strict：模块级「只调了非判据函数」不算判据。module 侧用 strict，__main__ 侧不用——
        # `main()` 里 `for fn in [...]: fn()` 这种动态调用 AST 认不出判据，只有真跑才知道，
        # 而 __main__ 块本来就是「退子进程真跑」的依据，宁可多跑一次也不能判成 NOTEST。
        return (_direct(nodes) + len(live) + sum(score.get(c, 0) for c in live)
                + loops + sweeps + (0 if strict else len(bare)))

    mod, in_main = 0, 0
    for node in t.body:
        if isinstance(node, ast.If):
            try:
                src = ast.unparse(node.test)
            except Exception:                           # noqa: BLE001
                src = ""
            if "__name__" in src:
                in_main += _block(node.body)
                continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        mod += _block([node], strict=True)
    return mod, in_main


_ENV_PATH_RE = re.compile(r"(?:No such file or directory|is not a file): ['`]([^'`]+)['`]")


def _env_missing(blob):
    """输出里的缺件是不是本机环境缺（.work 脚手架 / rigcheck-dist 大仓），返回缺失路径。

    2026-12-11：7 个终于会跑的测试红的不是代码——.work 里的快照已随工作区清仓、
    或要 rigcheck-dist 里 131MB 的 GLB。判 ENV 而不是 FAIL：它们在任何没有那批件的机器上
    都红，红的不是这次改动；但也不许静默成 PASS——tally 单独一档、带缺失路径。
    """
    # 先认「料不进库」的仓位名：判词里带这条路径就说明缺的是环境，
    # 不管它以什么句式出现（FileNotFoundError / ValueError / 自造消息都行）。
    for mark in ("reports/fixtures/", f"{VOLUME_ASSETS}/", f"{VOLUME_DIST}/", "/.work/",
                 "vendor/three", "/asset.json"):
        if not blob:
            continue
        if mark == "/asset.json":
            # 只认主仓根的 `/asset.json`；不能把 `/tmp/xxx/asset.json` 这种别的路径误判成缺料
            if re.search(r"(?<![A-Za-z0-9_./-])/asset\.json(?![A-Za-z0-9_./-])", blob):
                return f"缺料：{mark}…（料不进库，docs/219）"
            continue
        if mark in blob:
            return f"缺料：{mark}…（料不进库，docs/219）"
    for m in _ENV_PATH_RE.finditer(blob or ""):
        p = m.group(1)
        # 「料不进库」的四个仓位（docs/219）：这些路径在任何只 clone 三仓的机器上都不存在，
        # 缺它们是环境，不是判据坏了。12-12 CI 首次全跑：glb_cloud / piece_snapshot /
        # viewer_thumb / nested_rigcheck_guard / gate_cache 全栽在这里。
        if any(k in p for k in ("/.work/", f"{VOLUME_DIST}/", f"{VOLUME_ASSETS}/",
                                "reports/fixtures/", "vendor/three")):
            return p
    if "零覆盖" in (blob or "") and "GLB" in blob:      # 一件 GLB 侧报告都没读到（本机没有 dist 产物）
        return "缺 GLB 侧报告（rigcheck-dist 产物）"
    if "跳过（不算通过）" in (blob or ""):              # 仓里 fail-closed 的自报口径：宁可不绿
        return "自报跳过（本机缺输入，拒绝算通过）"
    if "缺 fixture，测试前提不成立" in (blob or ""):
        return "测试自报缺 fixture（前提不成立，不算红）"
    if "No module named 'bpy'" in (blob or "") or "缺 bpy" in (blob or ""):
        return "缺 bpy（Blender 侧运行时；CI 的 bpy-bind job 装）"
    # 要**真 blender 可执行文件**的测试（不是 bpy 模块）：它们调 blender_path.find() 起子进程，
    # 没有就 SystemExit。CI 只装了 bpy，所以这类在 CI 上是「这台机器没有」而不是「判据坏了」——
    # 判 ENV 并带上原因，别混进 FAIL 让所有人以为回归网在响（12-11 首次全跑实测 4 件）。
    if "找不到 blender" in (blob or ""):
        return "缺 blender 可执行文件（要真二进制，bpy 模块不够）"
    return ""


def _run_main(path, report, n, timeout=60):
    """判据在 __main__ 里的文件只有 `python file.py` 这一种跑法。"""
    try:
        cp = run_capture(py_argv(path), cwd=str(ROOT), env=_CHILD_ENV, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        blob = _exc_text(e)
        diag = {"phase": "main", "suspected_bottleneck": "main_execution",
                "timeout_s": timeout}
        if blob.strip():
            diag["output_tail"] = [ln.strip()[:200] for ln in blob.splitlines()
                                   if ln.strip()][-3:]
        report.append({"file": path.name, "status": "TIMEOUT", "n": 0,
                       "why": f">{timeout}s", "diag": diag})
        return "TIMEOUT"
    blob = (cp.stdout or "") + (cp.stderr or "")
    if "No module named 'bpy'" in blob or "No module named 'bmesh'" in blob:
        if _BLENDER_MODE:
            return _run_via_blender(path, report, timeout)
        report.append({"file": path.name, "status": "SKIP", "why": "needs bpy", "n": 0})
        return "SKIP"
    if cp.returncode == 0:
        # 自报「跳过（不算通过）」还 exit 0 的（仓里 fail-closed 口径），
        # 旧代码先判 rc==0 就记 PASS —— 等于把「这机器没料」洗成绿。
        if "跳过（不算通过）" in blob:
            report.append({"file": path.name, "status": "ENV", "n": n, "mode": "main",
                           "why": "自报跳过（本机缺输入，拒绝算通过）"})
            return "ENV"
        report.append({"file": path.name, "status": "PASS", "n": n, "mode": "main"})
        return "PASS"
    env = _env_missing(blob)
    if env:
        report.append({"file": path.name, "status": "ENV", "n": n, "mode": "main", "why": env})
        return "ENV"
    lines = [l.strip() for l in (cp.stdout or "").strip().split("\n") if l.strip()]
    # 2026-12-14：只留末 3 行会把「判据自己打出来的差异行」挤掉——parser 快照的 _diff
    # 输出是 `+`/`-`/`~` 开头的行，末尾却总跟着「改了 add_argument 就更新基线」的提示，
    # 于是 CI 的 job summary 永远只看到那句提示，看不出到底哪条参数不同。
    diag = [l for l in lines if l.startswith(("+", "-", "~", "×", "*"))][:4]
    tail = diag or lines[-3:]
    report.append({"file": path.name, "status": "FAIL", "n": n, "mode": "main", "detail": tail})
    return "FAIL"


def _is_bare_early_return(stmt):
    """`if <cond>: return`（无 else、无返回值）——测试函数里最典型的静默空过形态。"""
    return (isinstance(stmt, ast.If) and not stmt.orelse and bool(stmt.body)
            and all(isinstance(b, ast.Return) and b.value is None for b in stmt.body))


def vacuous_return_sites(src):
    """AST 扫描：测试函数（顶层函数或类方法）首层出现条件裸 return 的位置（相对行号）。

    2026-12-21 实测：全仓 5339 个测试函数里仅 `test_uv_semantic_seam.py` 一处，
    `if not blender: return` 被 run_file 计成 ran+=1、skipped=None，报告里像真跑过。
    守卫测试要求全仓 0 处；运行期由 run_file 的 trace 判定实际是否只走了早退分支。
    """
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    out = []

    def _scan(fn):
        for stmt in fn.body:
            if _is_bare_early_return(stmt):
                out.append((fn.name, stmt.lineno))

    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test"):
            _scan(n)
        elif isinstance(n, ast.ClassDef):
            for m in n.body:
                if (isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and m.name.startswith("test")):
                    _scan(m)
    return out


def _guard_branch_lines(fn):
    """函数首层条件裸 return 的头行/return 行绝对行号集合；供 trace 判定空过。"""
    try:
        src = textwrap.dedent(inspect.getsource(fn))
        tree = ast.parse(src)
        first = fn.__code__.co_firstlineno
    except (OSError, TypeError, SyntaxError):
        return set()
    fn_node = next((n for n in tree.body
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))), None)
    if fn_node is None:
        return set()
    shift = first - fn_node.lineno
    allowed = set()
    for stmt in fn_node.body:
        if not _is_bare_early_return(stmt):
            continue
        for ln in range(stmt.lineno, (stmt.test.end_lineno or stmt.lineno) + 1):
            allowed.add(ln + shift)
        for b in stmt.body:
            allowed.add(b.lineno + shift)
    return allowed


def run_file(path, report):
    """返回 'PASS' / 'FAIL' / 'ERROR' / 'SKIP'。"""
    timeout = SLOW_TIMEOUT.get(path.name, 300)   # --blender 档要用；blender 起进程本身就 10s+
    _trace("import_start")
    try:
        mod = _load(path)
    except SystemExit:
        _trace("script_retry")
        return None            # 交给调用方按脚本模式重跑（无守卫的脚本式测试）
    except AssertionError as e:
        _trace("script_retry_assert")
        return {"__script_retry__": True, "why": str(e)[:120]}
    except BaseException as e:                     # noqa: BLE001 - import 期什么都可能抛
        _trace("import_error")
        if _needs_bpy(e):
            if _BLENDER_MODE:
                return _run_via_blender(path, report, timeout)
            report.append({"file": path.name, "status": "SKIP", "why": "needs bpy", "n": 0})
            return "SKIP"
        env = _env_missing(f"{type(e).__name__}: {e}")
        if env:
            report.append({"file": path.name, "status": "ENV", "why": env, "n": 0})
            return "ENV"
        report.append({"file": path.name, "status": "ERROR", "why": f"{type(e).__name__}: {e}",
                       "n": 0, "tb": traceback.format_exc(limit=3)})
        return "ERROR"
    _trace("import_done")

    # --- unittest 风格 ---
    suite = unittest.defaultTestLoader.loadTestsFromModule(mod)
    if suite.countTestCases():
        buf = io.StringIO()
        res = unittest.TextTestRunner(stream=buf, verbosity=0).run(suite)
        n = res.testsRun
        if res.failures or res.errors:
            det = [(str(t), "".join(tb).strip().split("\n")[-1]) for t, tb in
                   res.failures + res.errors]
            # 只有**全部**失败都归因于缺料才判 ENV。一条缺料 + 一条真红时判 ENV
            # 会把真红藏掉（12-12 实测：test_regression 里一条提了 fixtures 路径，
            # 整件 354 条判据差点被一起跳过）。
            _whys = [_env_missing(d[1]) for d in det]
            if det and all(_whys):
                report.append({"file": path.name, "status": "ENV", "n": n,
                               "why": "；".join(dict.fromkeys(_whys))[:200]})
                return "ENV"
            if all("bpy" in d[1] or "bmesh" in d[1] or "mathutils" in d[1] for d in det):
                if _BLENDER_MODE:
                    return _run_via_blender(path, report, timeout)
                report.append({"file": path.name, "status": "SKIP", "why": "needs bpy", "n": n})
                return "SKIP"
            report.append({"file": path.name, "status": "FAIL", "n": n, "detail": det[:5]})
            return "FAIL"
        if res.skipped:
            # unittest 的 skipTest / skipUnless 以前被静默吞掉：res.failures/errors 都没有，
            # 直接落进下面的 PASS——全跳过的文件也算绿。全部跳过按 ENV（没覆盖），
            # 部分跳过仍 PASS 但把 skipped 留在报告里，汇总会点名。
            _sk = [(str(t), str(why).strip().split("\n")[-1]) for t, why in res.skipped]
            if len(_sk) >= res.testsRun:
                why = "；".join(dict.fromkeys(w for _, w in _sk))[:200]
                report.append({"file": path.name, "status": "ENV", "n": 0,
                               "unittest_skips": len(_sk), "why": f"unittest 全部跳过：{why}"})
                return "ENV"
            report.append({"file": path.name, "status": "PASS", "n": n, "unittest_skips": len(_sk),
                           "skipped": [f"{t}: {w}" for t, w in _sk][:5]})
            return "PASS"
        report.append({"file": path.name, "status": "PASS", "n": n})
        return "PASS"

    # --- pytest 裸 assert 风格 ---
    fns = [n for n, o in vars(mod).items()
           if n.startswith("test_") and inspect.isfunction(o)]
    if not fns:
        mod_n, main_n = _judgement_counts(path)
        if mod_n == 0 and main_n > 0:
            # 判据全在 main() 里：内联 import 一条都没跑。只有这种文件退回子进程跑一次；
            # 模块级有判据的那批不能重跑（它们带副作用：起 serve / 写盘）。
            return _run_main(path, report, main_n, SLOW_TIMEOUT.get(path.name, 60))
        if mod_n == 0 and main_n == 0:
            report.append({"file": path.name, "status": "NOTEST", "n": 0,
                           "why": "无判据：无 TestCase、无 test_ 函数、main 里也没有 assert/check"})
            return "NOTEST"
        # import 期顶层判据已经跑完且没抛：inline PASS（n = 模块级判据数，不再是 0）。
        report.append({"file": path.name, "status": "PASS_INLINE", "n": mod_n, "mode": "inline"})
        return "PASS_INLINE"
    bad, ran = [], 0
    for n in sorted(fns):
        f = getattr(mod, n)
        if inspect.signature(f).parameters:      # pytest fixture 参数，无法无参调用
            bad.append((n, "needs fixture"))
            continue
        out, err = io.StringIO(), io.StringIO()
        guard_lines = _guard_branch_lines(f)
        hit = set()

        def _vac_trace(frame, event, arg, _code=f.__code__, _hit=hit):
            if event == "line" and frame.f_code is _code:
                _hit.add(frame.f_lineno)
            return _vac_trace

        prev_trace = sys.gettrace()
        try:
            if guard_lines:
                sys.settrace(_vac_trace)
            try:
                with redirect_stdout(out), redirect_stderr(err):
                    f()
            finally:
                if guard_lines:
                    sys.settrace(prev_trace)
            # 只走到首层「条件裸 return」分支：一条判据都没执行，不许计 ran（也就不会
            # 让 n 虚增或静默算 PASS）。记 skip，让报告 skipped 明细与汇总点名。
            if guard_lines and hit and hit <= guard_lines:
                bad.append((n, "skip: vacuous：条件不满足即裸 return，未执行任何判据"))
                continue
            ran += 1
        except unittest.SkipTest as e:
            # 测试自己说「这机器没有料」：记 skip，不是 FAIL。以前它落进下面的
            # BaseException 分支，`SkipTest: 缺 fixtures/shots` 被当成红（12-12 实测）。
            bad.append((n, f"skip: {e}"))
            continue
        except BaseException as e:               # noqa: BLE001
            if _needs_bpy(e):
                bad.append((n, "needs bpy"))
                continue
            # 缺料（大件不在盘）在这一档以前直接算 FAIL——unittest 套件和脚本模式都查过
            # _env_missing，唯独这条最常用的函数循环没查（12-12 CI 实测：vrt/gate_cache 中招）。
            if _env_missing(f"{type(e).__name__}: {e}"):
                bad.append((n, f"skip: {_env_missing(f'{type(e).__name__}: {e}')}"))
                continue
            bad.append((n, f"{type(e).__name__}: {e}"))
    # 先判真实失败；没有执行任何判据时，未支持的 fixture 不能伪装成环境缺料。
    failures = [(name, why) for name, why in bad
                if why not in ("needs bpy", "needs fixture") and not why.startswith("skip: ")]
    if not ran:
        failures.extend((name, why) for name, why in bad if why == "needs fixture")
    if failures:
        report.append({"file": path.name, "status": "FAIL", "n": ran, "detail": failures[:5]})
        return "FAIL"
    if not ran:
        if all(why == "needs bpy" for _, why in bad):
            report.append({"file": path.name, "status": "SKIP", "n": 0, "why": "needs bpy"})
            return "SKIP"
        reasons = dict.fromkeys(why.removeprefix("skip: ") for _, why in bad)
        report.append({"file": path.name, "status": "ENV", "n": 0,
                       "why": "；".join(reasons)[:160]})
        return "ENV"
    report.append({"file": path.name, "status": "PASS", "n": ran,
                   "skipped": [b for b in bad] or None})
    return "PASS"


SCRIPT_MARK = ("check", "ok", "ck", "fail", "assert_", "expect")


def is_script_style(path):
    """无 __main__ 守卫 + 顶层直接执行 = 脚本式测试（仓里有 68 个）。

    它们原生跑法就是 `python test_x.py`，末尾 `raise SystemExit(1 if FAIL else 0)`。
    import 它们必然抛 SystemExit —— 不是坏文件，是跑法不对。
    """
    try:
        src = path.read_text(encoding="utf-8")
        t = ast.parse(src)
    except (SyntaxError, UnicodeDecodeError, OSError):
        return False
    if "__name__" in src:
        return False
    for n in ast.walk(t):
        if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call) \
                and getattr(n.exc.func, "id", "") == "SystemExit":
            return True
    for n in t.body:
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call):
            f = n.value.func
            name = getattr(f, "id", "") or getattr(f, "attr", "")
            if name in SCRIPT_MARK:
                return True
    return False


def _run_script(path, timeout):
    """脚本式测试：子进程直跑，只看退出码。"""
    try:
        cp = run_capture(py_argv(path), cwd=str(ROOT), env=_CHILD_ENV, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        blob = _exc_text(e)
        diag = {"phase": "script", "suspected_bottleneck": "script_execution",
                "timeout_s": timeout}
        if blob.strip():
            diag["output_tail"] = [ln.strip()[:200] for ln in blob.splitlines()
                                   if ln.strip()][-3:]
        return {"file": path.name, "status": "TIMEOUT", "n": 0,
                "why": f">{timeout}s", "diag": diag}
    tail = (cp.stdout or "").strip().split("\n")[-1:] or [""]
    blob = (cp.stdout or "") + (cp.stderr or "")
    # 三种「要 bpy」的形态都算：
    #  ① 裸 import 崩（No module named 'bpy'）；
    #  ② 文件头 `except ImportError: raise SkipTest("缺 bpy…")` —— test_bind_views 等
    #     用这个模式，旧判据只认 ①，于是把它当 FAIL 而不是 SKIP；
    #  ③ mathutils 缺失。
    needs_bpy = ("No module named 'bpy'" in blob or "No module named 'bmesh'" in blob
                 or "No module named 'mathutils'" in blob
                 or ("SkipTest" in blob and "bpy" in blob))
    if needs_bpy:
        if _BLENDER_MODE:
            _rep = []
            st = _run_via_blender(path, _rep, timeout)
            return _rep[0] if _rep else {"file": path.name, "status": st, "n": 0}
        return {"file": path.name, "status": "SKIP", "why": "needs bpy", "n": 0}
    if cp.returncode == 0:
        if "跳过（不算通过）" in blob:     # 同上：rc=0 也先看这句，别洗成 PASS
            return {"file": path.name, "status": "ENV", "n": 0,
                    "why": "自报跳过（本机缺输入，拒绝算通过）",
                    "last": tail[0][:120]}
        return {"file": path.name, "status": "PASS", "n": 0, "mode": "script", "last": tail[0][:120]}
    env = _env_missing(blob)
    if env:
        return {"file": path.name, "status": "ENV", "n": 0, "mode": "script", "why": env}
    stderr_tail = (cp.stderr or "").strip().split("\n")[-1]
    # A success-looking stdout footer must not hide the actual failure on stderr.
    detail = list(dict.fromkeys(line[:160] for line in (stderr_tail, tail[0]) if line))
    return {"file": path.name, "status": "FAIL", "n": 0, "mode": "script", "detail": detail or [""]}


def _run_isolated(path, timeout):
    """每个文件独立子进程跑：部分 test_*.py 在 import 期就有副作用（起 serve、写
    reports/checks、调 run.py 检查），同一进程里批量 import 会互相污染甚至挂死。"""
    fd, tmp = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    tfd, trace = tempfile.mkstemp(suffix=".trace.jsonl")
    os.close(tfd)
    try:
        cmd = py_argv(__file__, "--single", path, "--json", tmp)
        if _BLENDER_MODE:
            cmd.append("--blender")     # 子进程不继承全局开关，必须显式带过去
        env = dict(_CHILD_ENV)
        env["RIGCHECK_TESTRUN_TRACE"] = trace
        # 在父进程强杀前留栈：faulthandler 退出时把当前线程栈写进 stderr。
        if timeout and float(timeout) > 1.0:
            env["RIGCHECK_STACK_DUMP_AT"] = str(max(1.0, float(timeout) - 2.0))
        cp = run_capture(cmd, timeout=timeout, env=env)
        tmp_text = Path(tmp).read_text(encoding="utf-8").strip() if Path(tmp).exists() else ""
        if cp.returncode == 124 or (cp.returncode and not tmp_text):
            diag = _timeout_diag(_read_trace(trace), _cp_text(cp), timeout)
            return {"file": path.name, "status": "TIMEOUT", "n": 0,
                    "why": f">{timeout}s", "diag": diag,
                    "out": (cp.stdout or "")[-300:]}
        data = json.loads(tmp_text or "{}")
        rep = (data.get("report") or [{}])[0]
        if not rep or rep.get("__script_retry__"):
            return _run_script(path, timeout)
        if rep.get("status") == "TIMEOUT":
            base = _timeout_diag(_read_trace(trace), "", timeout)
            rep["diag"] = {**base, **(rep.get("diag") or {})}
        return rep
    except subprocess.TimeoutExpired as e:
        diag = _timeout_diag(_read_trace(trace), _exc_text(e), timeout)
        return {"file": path.name, "status": "TIMEOUT", "n": 0,
                "why": f">{timeout}s", "diag": diag}
    finally:
        Path(tmp).unlink(missing_ok=True)
        Path(trace).unlink(missing_ok=True)


def _set_blender_mode(a):
    """`--blender` → 开 needs-bpy 真跑。写成函数是为了 `.` 之后还能 update（--single 子进程）。"""
    global _BLENDER_MODE
    _BLENDER_MODE = bool(getattr(a, "blender", False))


def _single(path):
    _trace("worker_start")
    timer = None
    dump_at = os.environ.get("RIGCHECK_STACK_DUMP_AT")
    if dump_at:
        try:
            import faulthandler
            # 只打印栈，不提前退出：测试仍享有完整 timeout，不因诊断缩短预算。
            faulthandler.dump_traceback_later(float(dump_at))
            timer = faulthandler
        except (ImportError, ValueError, RuntimeError, OSError):
            timer = None
    try:
        report = []
        r = run_file(Path(path), report)
        if r is None:
            report = [{"__script_retry__": True}]
        return report
    finally:
        if timer is not None:
            try:
                timer.cancel_dump_traceback_later()
            except Exception as e:  # noqa: BLE001 - 清理不能覆盖真正的测试结果
                print(f"testrun: faulthandler 定时器清理失败（{type(e).__name__}: {e}）",
                      file=sys.stderr)


CORE_TESTS = ("test_geo_readout", "test_uv_parity", "test_split_gate")


def _prepare_repo_facts(root=ROOT):
    """父进程构建一次不可变仓库事实快照，并通过环境变量交给 Worker 只读消费。"""
    from infrastructure.ci import repo_facts as rf
    t0 = time.monotonic()
    snap, path = rf.build_and_write(root)
    _CHILD_ENV[rf.SNAPSHOT_ENV] = str(path)
    _CHILD_ENV[rf.SNAPSHOT_ID_ENV] = snap["snapshot_id"]
    return {
        "snapshot_id": snap["snapshot_id"],
        "stats": snap["stats"],
        "build_s": round(time.monotonic() - t0, 2),
        "path": str(path),
    }


def _parallel_order(paths, weights=None, default=0.14):
    """并行档按既有 CI 耗时权重降序派发（LPT），输出顺序仍由调用方保留。

    权重来自 `baselines/ci_regression_weights.json`（与 CI 分片同一份实测权重），
    只影响提交顺序，不改变测试集合、判据或报告顺序。权重缺失/非法时按 default 排。
    """
    if weights is None:
        try:
            profile = read_json(ROOT / "baselines" / "ci_regression_weights.json")
            weights = profile.get("seconds") or {}
            d = profile.get("default_seconds", default)
            default = float(d) if isinstance(d, (int, float)) and math.isfinite(d) and d > 0 else 0.14
        except (OSError, ValueError, TypeError):
            weights, default = {}, 0.14

    def _cost(p):
        try:
            rel = p.relative_to(ROOT).as_posix()
        except ValueError:
            rel = p.as_posix() if not p.is_absolute() else p.name
        w = weights.get(rel, weights.get(p.name, default))
        if not isinstance(w, (int, float)) or not math.isfinite(w) or w <= 0:
            w = default
        return (-float(w), p.name)

    return sorted(paths, key=_cost)

# 单文件超时覆盖：慢但会结束的测试。不要塞进 DEFAULT_SLOW——那是「整文件不跑」，
# 等于又变成看不见（test_side 25 条判据就是这么被藏起来的）。
# 串行时 240s 够用；--jobs 4 下这两件因抢核翻倍（实测 240.5s 双双踩线），单独放宽到 600。
# tests/ 里的件 sys.path[0] 是 tests/，够不到根目录的 finger_count / core / saliency。
# 一条 PYTHONPATH 解决，340 个文件一个都不用再写 sys.path.insert。
_PYPATH = [str(ROOT), str(ROOT / "tests")]
if os.environ.get("PYTHONPATH"):
    _PYPATH.append(os.environ["PYTHONPATH"])
# 提交期跑测试时，git 会往环境里塞 GIT_DIR / GIT_INDEX_FILE / GIT_WORK_TREE。
# 子测试若自己 `git -C <tmp> add/commit`，这些变量会**盖掉** -C，写进正在提交的那个仓的 index ——
# 2026-12-15 实测：测试建了临时仓，结果本仓 index 里多出一条 `baselines/big.json` 指向不存在对象，
# 提交当场报 `error: invalid object ... Error building trees`。测试只该改自己的临时仓。
_GIT_ENV_LEAK = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_COMMON_DIR")
_CHILD_ENV = {k: v for k, v in {**os.environ, "PYTHONPATH": os.pathsep.join(_PYPATH)}.items()
              if k not in _GIT_ENV_LEAK}


SLOW_TIMEOUT = {"test_side.py": 180, "test_gate_cache.py": 120, "test_regression.py": 600, "test_archive.py": 240,
                # 真 blender 起子进程 + 多视图回放：--jobs 4 下实测 >60s（12-12 TIMEOUT）
                "test_gate_regression.py": 300,
                "test_baseline_store.py": 240, "test_code_index.py": 240,
                "test_gate_snapshot.py": 600, "test_reports_root.py": 240,
                "test_view_selfcheck.py": 240, "test_xatlas_pack.py": 240,
                # Windows 下 15 个用例各起一次临时仓 + 真钩子，实测 ~32s，30s 默认值会误判 TIMEOUT
                "test_bypass_log.py": 90,
                # 2026-12-19：骨架工具族缺陷注入回归——每个用例起真 Blender 子进程（~3.5s/次），
                # 三件拆分后单件实测 core 84s / cover+trim 33s / live+map 30s，默认 90s 太贴边。
                "test_bone_p0_blender.py": 450,
                "test_bone_p0_blender_cover_trim.py": 180,
                "test_bone_p0_blender_live_map.py": 180,
                # chain_*_blender 同样起多次真 Blender：gap 单跑 54s，并发/慢盘下 90s 会误判 TIMEOUT。
                "test_chain_gap_blender.py": 180, "test_chain_gate_blender.py": 180,
                "test_chain_p0_blender.py": 180, "test_chain_p1_blender.py": 180,
                "test_p0_blender.py": 180, "test_p1_blender.py": 180,
                # 2026-12-21：步态基线 7 用例各起真 Blender 生成/跑 walk+run，本机实测 99s，默认 90s 必 TIMEOUT。
                "test_anim_gait_blender.py": 360,
                # 2026-12-21：CI 脆弱性实测，两件 live 测试权重 30.76s / 23.65s，
                # 并发默认 60s 只有 ~2x 余量，机器抖动就会误判 TIMEOUT；抬高到 3x 以上。
                "test_toollint_family_live.py": 180, "test_path_architecture_live.py": 150,
                # 2026-12-21 本机 xvfb+Blender 5.2.5 native 车道 24 件全 PASS 实测：以下 4 件 >20s，
                # 按下限 3x 余量补/抬 SLOW_TIMEOUT（上面 bone_p0 127.6s→450、anim_gait 100.0s→360）。
                "test_edge_weights_action.py": 180, "test_anim_defect_sweep.py": 180,
                "test_rigify_mixed_blender.py": 120, "test_rigify_nla_blender.py": 120}


def staged_tests():
    """staged 的 .py → 对应测试文件，外加三个核心判据测试。

    提交期只跑这些：全量 296 文件要 3-4 分钟，塞进钩子只会被人 SKIP 掉。
    2026-12-20：补两类漏选——
      · `git mv` 的 R 状态此前被 --diff-filter=ACM 漏掉；
      · 直接修改 `tests/test_x.py` 时 stem=test_x，旧逻辑去找 `test_test_x.py`，
        改的测试反而不会在提交期跑。现在命中测试件本身直接入列。
    """
    cp = run_capture(git_argv(None, "diff", "--cached", "-M", "-z", "--name-only",
                              "--diff-filter=ACMRT"), cwd=ROOT)
    rels = [x for x in (cp.stdout or "").split("\0") if x]
    stems = [Path(x).stem for x in rels if x.endswith(".py")]
    out = []

    def _add(q):
        if q.exists() and q not in out:
            out.append(q)

    def _pick(name):
        for d in (ROOT, ROOT / "tests"):
            _add(d / name)

    for rel in rels:
        nm = Path(rel).name
        if nm.endswith(".py") and (nm.startswith("test_") or nm.endswith("_test.py")):
            _add(ROOT / rel)
    for st in stems:
        _pick(f"test_{st}.py")
        _pick(f"{st}_test.py")
    for c in CORE_TESTS:
        _pick(f"{c}.py")
    return out


def unbaselined_notest(report):
    """NOTEST 里不在基线名单中的文件。基线是「存量豁免」，新增一律判红。

    2026-12-11 加：92 个 test_*.py 的判据全在 main() 里，testrun 报 PASS_INLINE n=0、
    CI 的 discover 找不到用例——两边都绿，却一条断言没跑。存量 24 个纯打印件进基线，
    以后新增的没有判据就红，免得这类文件再长出来。
    """
    notest = sorted(r["file"] for r in report if r.get("status") == "NOTEST")
    ok = set()
    if NOTEST_BASELINE.exists():
        ok = {l.strip() for l in NOTEST_BASELINE.read_text(encoding="utf-8").splitlines()
              if l.strip() and not l.startswith("#")}
    return [n for n in notest if n not in ok]


def main():
    from rigcheck_util import ensure_utf8_stdio

    ensure_utf8_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--single")
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--no-retry-timeouts", action="store_true",
                    help="--jobs>1 时不给 TIMEOUT 做单跑复核（默认复核一次：预算 3×，"
                         "过的记 PASS_RETRY 并写单跑秒数）")
    ap.add_argument("--known-fails", action="store_true",
                    help="baseline 里登记为 known_fail 的不计红，新增失败才红")
    ap.add_argument("--fast", action="store_true",
                    help="跳过 baseline 里登记为 slow 的文件（跑不完的不算过也不算错）")
    ap.add_argument("--quick", action="store_true",
                    help="--fast 再加一层：跳过 DEFAULT_HEAVY（>3s 的 19 个，占全量 66%% 耗时）。"
                         "跳过数会明确打印，不做成静默消失")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--staged", action="store_true",
                    help="只跑与 staged .py 同名的 test_*.py + 三个核心（提交期用，快）")
    ap.add_argument("--json")
    ap.add_argument("--no-repo-facts", action="store_true",
                    help="不构建 RepoFactsSnapshot；默认父进程本轮采集一次，Worker 只读共享")
    ap.add_argument("--shard", type=int, choices=(1, 2, 3),
                    help="CI：同一全量列表按预计耗时分为三份，独立工作区内串行执行")
    ap.add_argument("--native-blender", action="store_true",
                    help="配 --shard 时移出 Blender CLI 清单；独立任务只跑这份清单")
    ap.add_argument("--jobs", type=int, default=1,
                    help="并行子进程数。默认 1=串行。**并行会假红**：部分测试共享磁盘上的 "
                         "reports/ 与 reports/checks，同时跑会互相覆盖（实测 test_cli_json "
                         "在 --jobs 4 下报 FileNotFoundError、串行则 PASS）。仅在确认无共享副作用的"
                         "子集上使用")
    ap.add_argument("--budget", type=float, default=0,
                    help="总预算秒数（仅串行生效）。超预算后还没开跑的记 SKIP(budget)")
    ap.add_argument("--blender", action="store_true",
                    help="把 needs bpy 的测试改用真 Blender 子进程跑。默认 SKIP——"
                         "这批在普通 testrun 里**永不覆盖**，2026-12-11 实测 7 个里就有一个"
                         "（test_repose）一跑 rc=2、一个（test_bind_views_iso）两个类从不执行。"
                         "代价每个 10~30s")
    a = ap.parse_args()
    _set_blender_mode(a)
    from core import ci_regression
    if (a.shard or a.native_blender) and (not a.json or a.files or a.single or a.staged or a.fast or a.quick
                    or a.jobs != 1 or a.budget or a.list or a.blender or a.known_fails):
        ap.error("分片与独立 Blender CLI 都只接受标准串行档，且必须写 --json")

    native_version = None
    if a.native_blender and not a.shard:
        from infrastructure.registry import blender_path
        exe = blender_path.try_find()
        version, note = blender_path._probe_version(exe) if exe else (None, "找不到 Blender 可执行文件")
        if version is None:
            ap.error(note)
        native_version = ".".join(map(str, version))
        _CHILD_ENV["RIGCHECK_BLENDER"] = exe

    if a.single:
        rep = _single(a.single)
        if a.json:
            write_json(Path(a.json), {"report": rep})
        print(json.dumps(rep, ensure_ascii=False))
        return 0

    if a.staged:
        paths = staged_tests()
        if not paths:
            print("TESTRUN staged: 无需跑（staged 里没有对应的 test_*.py）")
            return 0
    elif a.files:
        def _locate(f):
            name = f if f.endswith(".py") else f + ".py"
            for d in (ROOT, ROOT / "tests"):
                if (d / name).exists():
                    return d / name
            return ROOT / name
        paths = [_locate(f) for f in a.files]
        missing = [f for f, path in zip(a.files, paths) if not path.is_file()]
        if missing:
            print(f"TESTRUN 拒绝：测试文件不存在：{'、'.join(missing)}", file=sys.stderr)
            return 2
    else:
        inventory = ci_regression.discover(ROOT)
        if a.shard or a.native_blender:
            try:
                if a.native_blender:
                    groups, native = ci_regression.lane_plan(ROOT, inventory)
                    inventory = groups[a.shard - 1] if a.shard else native
                else:
                    inventory = ci_regression.plan(ROOT, inventory)[a.shard - 1]
            except (OSError, KeyError, TypeError, ValueError) as e:
                print(f"TESTRUN 分片计划不可用：{e}", file=sys.stderr)
                return 2
        paths = [ROOT / p for p in inventory]
    if a.list:
        print("\n".join(p.name for p in paths), f"\n共 {len(paths)} 个")
        return 0

    repo_facts_meta = None
    if not a.no_repo_facts:
        try:
            repo_facts_meta = _prepare_repo_facts(ROOT)
            atexit.register(lambda p=repo_facts_meta["path"]: Path(p).unlink(missing_ok=True))
        except Exception as e:  # noqa: BLE001 - 快照失败只降级，不阻断测试执行
            print(f"TESTRUN RepoFacts 构建失败，本轮 Worker 不用共享快照：{e}", file=sys.stderr)

    base = {"slow": list(DEFAULT_SLOW), "known_fail": list(DEFAULT_KNOWN)}
    if BASELINE.exists():
        base.update(read_json(BASELINE))
    slow = set(base.get("slow") or [])
    known = set(base.get("known_fail") or [])
    if a.fast or a.quick:
        paths = [p for p in paths if p.name not in slow]
    heavy_skipped = []
    if a.quick:
        heavy = set(base.get("heavy") or DEFAULT_HEAVY) | LIVE_TREE_TESTS
        heavy_skipped = [p for p in paths if p.name in heavy]
        paths = [p for p in paths if p.name not in heavy]
    wallclock_skipped = []
    if a.jobs > 1:
        wallclock_skipped = [p for p in paths if p.name in WALLCLOCK_TESTS]
        paths = [p for p in paths if p.name not in WALLCLOCK_TESTS]
    report, tally = [], {}
    started = time.monotonic()

    def _one(p, submitted=None):
        to = SLOW_TIMEOUT.get(p.name, a.timeout)
        t0 = time.monotonic()
        rep = (_run_script(p, to) if is_script_style(p) else _run_isolated(p, to))
        rep["_secs"] = round(time.monotonic() - t0, 2)
        if submitted is not None:
            rep["_queue_s"] = round(max(0.0, t0 - submitted), 2)
        if rep.get("status") == "TIMEOUT":
            _enrich_timeout(rep, to)
        return rep

    deadline = (time.time() + a.budget) if a.budget > 0 else None
    if a.jobs > 1:
        # 每个测试都是独立子进程 + 唯一 mkstemp（见 _run_isolated），并行不需要锁。
        submitted = time.monotonic()
        order = _parallel_order(paths)
        by_id = {id(p): i for i, p in enumerate(paths)}
        with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
            futures = [(by_id[id(p)], ex.submit(_one, p, submitted)) for p in order]
            report = [None] * len(paths)
            for idx, fut in futures:
                report[idx] = fut.result()
    else:
        for p in paths:
            if deadline and time.time() > deadline:
                report.append({"file": p.name, "status": "SKIP", "n": 0, "why": "budget"})
                continue
            report.append(_one(p))

    # 并行下的 TIMEOUT 多半是抢核：90s 墙钟对本来 20–30s 的测试，4 并发也会破。
    # 直接记 TIMEOUT 等于把「机器忙」写进账里，久了这一栏就没人再看（12-13 实测 6 条，
    # 其中 test_deliver_rc 单跑 16s / test_riglib_single_def 26s，全是被 4 路并发拖过线）。
    # 处理：每个 TIMEOUT 串行复核一次（预算 3×），过了记 PASS_RETRY 并保留单跑秒数；
    # 复核仍超时才留 TIMEOUT。两种结果在汇总里分开，不合并成一个绿。
    retried = []
    if a.jobs > 1 and not a.no_retry_timeouts:
        for rep, p in zip(report, paths):
            if rep.get("status") != "TIMEOUT":
                continue
            to = SLOW_TIMEOUT.get(p.name, a.timeout) * 3
            t0 = time.monotonic()
            again = (_run_script(p, to) if is_script_style(p) else _run_isolated(p, to))
            secs = round(time.monotonic() - t0, 2)
            if again.get("status") in ("PASS", "PASS_INLINE"):
                rep.update(again)
                rep["status"] = "PASS_RETRY"
                rep["_secs"] = secs
                rep.pop("diag", None)
                rep["why"] = f"并行 >{SLOW_TIMEOUT.get(p.name, a.timeout)}s，单跑 {secs}s 过"
                retried.append(rep)
            else:
                if again.get("diag"):
                    rep["diag"] = again["diag"]
                rep["why"] = (f"并行超时 → 单跑复核仍 {again.get('status')}（{secs}s）")
                rep["_secs"] = secs
                _enrich_timeout(rep, to)
                retried.append(rep)

    for p, rep in zip(paths, report):
        rep["path"] = (p.relative_to(ROOT) if p.is_relative_to(ROOT) else p).as_posix()
        r = rep.get("status", "ERROR")
        if a.known_fails and r in ("FAIL", "ERROR") and p.name in known:
            r = "KNOWN"
        rep["status"] = r
        tally[r] = tally.get(r, 0) + 1
        if r in ("FAIL", "ERROR", "TIMEOUT"):
            det = rep.get("detail") or rep.get("why") or ""
            # 以前整段 str(detail) 截 110 字：unittest 的 detail 是
            # `[('test_x (test_mod.Cls.test_x)', 'ImportError: can…')]`，
            # 光测试名就 90 字，消息只剩「ImportError: can」——12-12 CI 上就这么没法查。
            # 逐条摊平：类名只留最后一段，消息给 180 字。
            if isinstance(det, list):
                det = "；".join(f"{str(t).split(' ')[0].rsplit('.', 1)[-1]}: {str(m)[:180]}"
                                for t, m in det) if all(isinstance(x, (tuple, list)) for x in det) \
                    else "；".join(str(x)[:180] for x in det)
            print(f"{r:7s} {p.name}  {str(det)[:400]}")
    total = sum(tally.values())
    print(f"\nTESTRUN {total} 文件 | " + " ".join(f"{k}={v}" for k, v in sorted(tally.items())))
    # SKIP 必须点名。2026-12-11 实测：7 个 needs-bpy 的测试在本机 testrun 里**永不被覆盖**，
    # 而汇总只印一个 `SKIP=7`，没人知道是哪 7 个、也没人知道它们从没跑过——
    # 其中 test_repose 一跑就是 rc=2（unittest.main() 吃 blender argv，一个都没跑），
    # test_bind_views_iso 的两个测试类原先还定义在 __main__ 之后。缺失不可见 = 假绿。
    skips = [r for r in report if r.get("status") == "SKIP"]
    if skips:
        by_why = {}
        for r in skips:
            by_why.setdefault(r.get("why") or "?", []).append(r["file"])
        for why, files in sorted(by_why.items()):
            print(f"SKIP({why}) {len(files)} 个：{' '.join(sorted(files))}")
        if "needs bpy" in by_why:
            print("  ↑ 这批在本机 testrun 里不被覆盖（要 bpy）。验法：")
            print("    blender -b --factory-startup --python-exit-code 1 --python <该文件>")
    # ENV 也必须点名（12-12 补）：`ENV=2` 只说明「两个文件没跑」，不说是谁、缺什么。
    # ENV 是覆盖缺口，不是绿——不点名就等于把「没测」藏进数字里。
    stale_known = sorted(n for n in known
                         if any(r.get("file") == n and r.get("status") == "PASS" for r in report))
    if stale_known:
        print(f"KNOWN_FAIL 基线已过期（实测 PASS，可移出）：{' '.join(stale_known)}")
    envs = [r for r in report if r.get("status") == "ENV"]
    if envs:
        by_why = {}
        for r in envs:
            by_why.setdefault((r.get("why") or "?").split("；")[0][:60], []).append(r["file"])
        for why, files in sorted(by_why.items()):
            print(f"ENV({why}) {len(files)} 个：{' '.join(sorted(files))}")
    partial = [r for r in report if r.get("skipped")]
    if partial:
        print("部分跳过（仍 PASS，但含未跑用例）：" + "；".join(
            f"{r['file']} {len(r['skipped'])} 条" for r in partial))
    budgeted = [r for r in report if r.get("why") == "budget"]
    if budgeted:
        print(f"预算耗尽：{len(budgeted)} 个未跑（--budget {a.budget:g}s）")
    if heavy_skipped:
        print(f"HEAVY 未跑：{len(heavy_skipped)} 个（--quick；默认层与 CI 照跑，占全量约 66% 耗时）")
        live = [p.name for p in heavy_skipped if p.name in LIVE_TREE_TESTS]
        if live:
            print("全树验收未跑（--quick）：", "、".join(live))
    if retried:
        _over = [r for r in retried if r.get("status") == "PASS_RETRY"]
        _still = [r for r in retried if r.get("status") == "TIMEOUT"]
        if _over:
            print(f"TIMEOUT 复核：{len(_over)} 个单跑过 → PASS_RETRY"
                  f"（{' '.join(sorted(r['file'] for r in _over))}；并行抢核，非真超时）")
        if _still:
            print(f"TIMEOUT 复核仍超时：{len(_still)} 个"
                  f"（{' '.join(sorted(r['file'] for r in _still))}）")
    timeout_rows = [r for r in report
                    if r.get("status") == "TIMEOUT" and isinstance(r.get("diag"), dict)
                    and r["diag"].get("phase")]
    for r in timeout_rows:
        d = r["diag"]
        print(f"TIMEOUT 诊断 {r['file']}：wall={d.get('wall_s', '?')}s "
              f"timeout={d.get('timeout_s', '?')}s queue={d.get('queue_s', 0)}s "
              f"last_phase={d.get('phase')} since_last={d.get('since_last_event_s', '?')}s "
              f"suspect={d.get('suspected_bottleneck')}")
        if d.get("stack_excerpt"):
            print("  栈尾：" + " | ".join(d["stack_excerpt"][:3]))
    if wallclock_skipped:
        print(f"WALLCLOCK 未跑：{len(wallclock_skipped)} 个（{', '.join(p.name for p in wallclock_skipped)}；"
              "断言墙钟耗时，--jobs>1 抢核必然红，串行照跑）")
    slowest = sorted((r for r in report if r.get("_secs")), key=lambda r: -r["_secs"])[:5]
    if slowest and (a.jobs > 1 or a.budget):
        print("最慢 5 个：" + "  ".join(f"{r['file']} {r['_secs']}s" for r in slowest))
    new_notest = unbaselined_notest(report)
    if new_notest:
        print("NOTEST 新增（这些 test_*.py 一条判据都没有，等于没测）：")
        for n in new_notest:
            print(f"  - {n}：加 assert/check，或改名（它不是测试）")
    if a.json:
        payload = {"tally": tally, "report": report, "notest_new": new_notest}
        if repo_facts_meta:
            payload["repo_facts"] = {k: v for k, v in repo_facts_meta.items() if k != "path"}
        if a.shard:
            payload.update(shard=a.shard, count=ci_regression.SHARDS, expected=inventory,
                           elapsed_s=round(time.monotonic() - started, 2))
        if native_version:
            payload.update(lane="native-blender", blender_version=native_version, expected=inventory)
        write_json(Path(a.json), payload, indent=1)
        if native_version:
            errors = ci_regression.native_errors(payload)
            if errors:
                print("\n".join(errors), file=sys.stderr)
                return 1
    if tally.get("FAIL") or tally.get("ERROR") or new_notest:
        return 1
    # 「没跑成」不是通过：预算耗尽是没跑完（R19-F4 老账），
    # 缺 bpy 是环境限制（本机永远跑不了，另有 Blender 容器），其余 SKIP 原因一律按没打判据算。
    unjudged = [r for r in report
                if r.get("status") == "SKIP" and "bpy" not in str(r.get("why") or "")]
    if tally.get("TIMEOUT"):
        print("· 有测试超时 → rc=2（没判成，不是通过）")
    if tally.get("TIMEOUT") or budgeted or unjudged:
        if unjudged:
            print(f"· 有 {len(unjudged)} 个测试没打判据（SKIP 原因非 bpy）："
                  + " ".join(sorted(r["file"] for r in unjudged))[:160] + "  → rc=2（没判成，不是通过）")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
