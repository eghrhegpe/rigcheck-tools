# -*- coding: utf-8 -*-
"""run_runtime.py — `run.py` 公共执行/审计运行时。

从 run.py 抽出（2026-12-19，编排收敛）：子进程调用（run/run_py/run_blender）、
Blender 发现与崩溃护栏、公共摘要/格式化函数。领域命令模块与 run.py 都从这里取用，
run.py 只保留参数适配、统一退出码/熔断/调用审计的顶层壳。
"""
from __future__ import annotations
import os as _path_boot_os, sys as _path_boot_sys  # noqa: E402
_path_boot_sys.path.insert(0, _path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import os
import subprocess
import sys
import time
from pathlib import Path

HERE = TOOL_REPO_ROOT
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from proc_io import read_json, run_capture, py_argv  # noqa: E402
from paths_hash import sha16_file, get_roots, REPO_ROOT  # noqa: E402
ROOT = REPO_ROOT
from rigcheck_util import write_json  # noqa: E402

REPORTS = get_roots(tool_root=HERE).reports_root
from infrastructure.registry import blender_path  # noqa: E402
import registry  # noqa: E402
from rigcheck_tools import TOOLS  # noqa: E402


_UNSET = object()  # R8-F5：区分「调用方没传」与「显式传 None」


DIGEST = {m["file"]: m["digest"] for m in TOOLS.values() if m.get("digest")}


def _script(name: str) -> str:
    """台账键 → 文件名（等价旧字面量 "x.py"）。未知键 KeyError，逼登记。"""
    return TOOLS[name]["file"]


def _die(msg: str):
    """拒绝执行 = rc=2（输入缺 / 用法错 / 前置不满足）。

    为什么不是 `_die("…")`：那个的退出码是 1，与「判定不通过」同码，
    调用方无法区分「没跑成」和「跑了但没过」。docs/801 修过 5 处，这里是 run.py 内的同类收口。
    """
    print(f"× {msg}")
    raise SystemExit(2)


def _resolve_script(name: str):
    """按名找脚本：先根，再已分层子包；调用点保持旧名，避免静默断链。"""
    cand = HERE / name
    if cand.is_file():
        return cand
    for sub in ("weight", "skirt", "part", "split", "shell", "bone", "bind", "check", "shot"):
        cand = HERE / sub / name
        if cand.is_file():
            return cand
    return HERE / name


def find_blender() -> str:
    """资产命令与 devcheck 用同一选择器，进入 Blender 前拒绝旧版本。"""
    exe, why = blender_path.asset_runtime()
    if not exe:
        _die(why)
    return exe


def run(cmd: list[str], label: str, keep=None, verbose=False, env=None) -> subprocess.CompletedProcess:
    t0 = time.time()
    penv = None
    if env:
        import os as _os
        penv = dict(_os.environ)
        penv.update({str(k): str(v) for k, v in env.items()})
    p = run_capture(cmd, encoding="utf-8", errors="replace", env=penv)
    print(f"  [{label}] {time.time() - t0:5.1f}s  exit={p.returncode}")
    shown = 0
    if verbose:
        for ln in p.stdout.splitlines():
            print("    " + ln.rstrip())
    elif keep:
        for ln in p.stdout.splitlines():
            s = ln.rstrip()
            if s and any(k in s for k in keep):
                print("    " + s.strip())
                shown += 1
                if shown >= 14:
                    break
    # R8-F3：keep 是「人读 print 文案」当机器摘要用。探针改措辞 → 摘要静默吞成 0 行，
    # 这里至少喊一声；根治靠 R8-F2 的 JSON 通道，DIGEST 是过渡。
    # R38-F38：不再要求 rc==0——探针判 FAIL（rc=1）恰恰是最该让人看的场合，
    # 原条件把「措辞失效 + 判定不合格」同时发生的告警整个吞掉。
    if keep and not verbose and shown == 0 and p.stdout.strip():
        print("    注意： keep 关键词 0 命中但 stdout 非空——探针文案可能改了（DIGEST 需同步）")
    if p.returncode not in (0, 1):
        tail = (p.stderr or p.stdout).strip().splitlines()[-6:]
        print("    注意： " + "\n    注意： ".join(tail))
    return p


def run_py(script: str, args=(), label=None, verbose=False):
    """Python 脚本族公共执行器（147 B1：此前 [sys.executable, HERE/_script(x)] 样板 5 处散抄）。"""
    cmd = py_argv(HERE / _script(script), *[str(x) for x in args])
    return run(cmd, label or script, verbose=verbose)


def run_blender(script: str, args=(), blend=None, keep=_UNSET, label=None, verbose=False, env=None):
    """Blender -b 脚本族公共执行器（147 B1：此前 [find_blender(), "-b", …] 样板 4 处散抄）。

    blend=None = 无场景启动（脚本自己 open_mainfile）；keep 缺省取 DIGEST[script]，
    显式传 None = 不按关键词摘要（全靠 run 的 rc/stderr 通道）。
    """
    # 12-06：Blender 的 `--python` 脚本抛未捕获异常时，进程默认仍 exit 0——
    # 「脚本崩了但 rc=0」是假绿里最贵的一类（raw 第一跑就撞上：bone_extent 空场景 IndexError → rc=0）。
    # `--python-exit-code` 让异常改报 2；脚本自己 sys.exit(1) 表判定失败的不受影响。
    # blend 必须紧跟 -b：写成 "-b --python-exit-code 2 x.blend" 会让 Blender 认不出
    # 场景文件、静默起空场景（12-06 实测）；顺序由 blender_argv 统一保证
    cmd = blender_path.blender_argv(find_blender(), str(registry.find_script(HERE, script)), *args,
                                    blend=str(blend) if blend else None,
                                    exit_code="2", python_flag="--python")
    if keep is _UNSET:
        keep = DIGEST.get(script)
    return run(cmd, label or script, keep=keep, verbose=verbose, env=env)


def in_blender(blend: str, script: str, args: list[str] | None = None, verbose=False):
    """旧接口（147 B1 起委托 run_blender，签名不变）。"""
    return run_blender(script, args=args or [], blend=blend, verbose=verbose)


def _crash(step: str, p, rep=None) -> bool:
    """R21-F4 崩溃护栏公共判据（147 B1：deliver 4 段逐字护栏收敛）。
    rc≥2 或报告缺失 = 崩溃（脚本抛异常时子进程可能仍以 0/1 退出，
    「文件没产出」才是崩溃的可靠判据）。返回 True = 本轮无读数。"""
    if p.returncode < 2 and (rep is None or rep.exists()):
        return False
    extra = f"，报告{'在' if rep.exists() else '缺失'}" if rep is not None else ""
    print(f"  注意： {step}崩溃（rc={p.returncode}{extra}）——本轮无读数，不固化，退出码 2")
    return True


def parse_bind_records(recs: list[dict]) -> tuple[str, list[str]]:
    """check_bind.py --out 的 JSON → manifest 的 (verdict, notes) —— 绑定判据的唯一通道。

    R8-F2 开 JSON 通道，R31-F1 删掉旧的 stdout 正则回退：两份同构判据并存时，
    探针改文案只会让回退那份静默漂移，不会让它报错。
    """
    notes, verdict = [], "ok"
    for r in recs or []:
        name = str(r.get("mesh") or "?")
        verts = int(r.get("verts") or 0)
        weighted = int(r.get("weighted") or 0)
        status = str(r.get("status") or "")
        if status.startswith("SKIP"):
            notes.append(f"{name}: 跳过（场景道具，{verts} 顶点无顶点组）")
            continue
        notes.append(f"{name}: weighted {weighted}/{verts} {status}")
        if status == "NO_VGROUPS" or weighted < verts:
            verdict = "no-weights" if verdict == "ok" else verdict
        elif status in {"NO_ARMATURE_MODIFIER", "MODIFIER_TARGET_MISSING"}:
            verdict = "no-modifier" if verdict == "ok" else verdict
        elif status == "VGROUP_NAMES_NOT_BONES":
            verdict = "names-mismatch" if verdict == "ok" else verdict
    if not recs:
        return "-", ["未解析到网格记录"]
    return verdict, notes


def summarise_gate(path: Path) -> tuple[str, int, int]:
    recs = read_json(path).get("records", [])
    # R17 素材分区：glb_gate 目录模式会把生成源件标 counted=False——
    # 结构闸门判定只数交付区，素材读数仍在 records 里可查（看素材就指单件跑或 --all）。
    judged = [r for r in recs if r.get("counted", True)]
    fails = [r for r in judged if r.get("verdict") == "FAIL"]
    for r in fails:
        codes = "; ".join(f["code"] for f in r.get("findings", []) if f.get("level") == "FAIL")
        print(f"    FAIL {Path(r['file']).name}: {codes}")
    n_src = len(recs) - len(judged)
    if n_src:
        src_fail = sum(1 for r in recs if not r.get("counted", True) and r.get("verdict") == "FAIL")
        print(f"    素材 {n_src} 条不计判定（其中 FAIL {src_fail}）：生成源件读数见 gate.json records")
    return ("FAIL" if fails else "PASS"), len(judged) - len(fails), len(fails)


def hand_block_state(report, mode="warn", expect=5):
    """hand_accept 报告的阻断判定（纯函数，供单测）。

    语义与 hand_accept 一致：WARN/SKIP 不阻断，只有 FAIL 阻断，且仅在 mode="fail" 时才拦。
    返回 (state, why)：state ∈ PASS / PASS-WARN / FAIL / SKIP_OR_BROKEN。
    """
    if not report:
        return ("SKIP_OR_BROKEN", "没读到 hand_accept 报告")
    v = str(report.get("verdict") or "")
    if v not in ("PASS", "PASS-WARN", "FAIL"):
        return ("SKIP_OR_BROKEN", "判词缺失：%r" % v)
    reds = [r["row"] for side in (report.get("sides") or {}).values()
            for r in side.get("rows", []) if r.get("state") == "FAIL"]
    if v == "FAIL":
        return ("FAIL", "红格：%s" % ",".join(sorted(set(reds)) or ["-"]))
    if v == "PASS-WARN":
        warns = [r["row"] for side in (report.get("sides") or {}).values()
                 for r in side.get("rows", []) if r.get("state") == "WARN"]
        return ("PASS-WARN", "告警：%s（不阻断）" % ",".join(sorted(set(warns)) or ["-"]))
    return ("PASS", "五栏全过")
