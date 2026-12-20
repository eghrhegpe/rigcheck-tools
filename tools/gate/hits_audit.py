# -*- coding: utf-8 -*-
"""tools/gate/hits_audit.py — 计数口径的机械自证（不靠人读文档）

同一列（covered）两次出现「定义 ≠ 想证明的事实」：先被 grid 卡死、再被 legacy 灌满。
靠人工逐条推理太慢。这里把「谁能写、写时带不带路径证据、读时信不信自称」全部枚举成断言。

A1 唯一写入口：台账文件名只允许在 shot.py 出现（别处出现 = 旁路写入/旁路读）
A2 写入口声明路径：所有 record_hit( 调用点所在代码块必须出现 rendered_by=
A2b 声明必须与分支一致（渲染路径证据，而非意图）：写 rendered_by="spec" 的调用点，
    所在函数必须出现 spec 引擎符号（ENGINE / shot_engine.py）且不得出现 shot_turnaround；
    写 "legacy" 的必须出现 shot_turnaround
A3 读入口不许信自称：hits_summary 必须读 rendered_by
A4 台账自洽：covered=true 且 rendered_by 存在但 ≠ spec → FAIL
A5 空 rendered_by 旧行允许存在，但必须打印 provisional 数量
A6 phase 边界：post-switch 的行必须带路径证据（rendered_by 非空），否则切换后的行
   无法回滚定位，也分不清「切换前旧行」与「切换后写失败」
A9 epoch 名副其实：epoch=e1 的行不许 grid_emitted=true（e1 定义=无 grid 期）。
   tools/viewer/sheet.py 一接上、第一行带 grid 的 covered 写进来就 FAIL —— e2 的开辟从「人记得改
   常量」变成「机制拦住」，否则 e1 的定义会被悄悄破坏而 A8 只查字段存在不查语义
A8 epoch 显式化：post-switch 行必须带 epoch 字段（否则攒量期跨变更点无法分组，
   20 次可能混着「无 grid」与「有 grid」两种口径）
A7 计数等式：审计**独立重算**各桶（covered/partial/legacy/bare/unmarked），
   与 shot.hits_summary 的输出逐项比对；并要求 runs == 五桶之和。计数必须能被等式验证，
   不能只靠人读（同一原则：views_emitted 数文件、equation 数桶）

自带负向样本（--selftest）：干净台账 PASS 只证明「没坏」，不证明「能抓坏」。三条 fixture
分别构造 A4/A2/A1 的脏样本，审计必须报 FAIL —— 否则审计本身就是装饰。
"""
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from proc_io import write_json  # noqa: E402
from rigcheck_util import get_roots  # noqa: E402

HIT_FILE = "shot_spec_hits.jsonl"
SPEC_ENGINE_SYMS = ("ENGINE", "shot_engine.py")
LEGACY_SYM = "shot_turnaround"


# 这些文件的工作就是**点名**读数路径（豁免名单 / 基线声明），不是把台账路径当 API 用。
# 2026-12-12：reports_root_baseline.py 承载「绝对路径豁免」名单，被 A1 误报。
_ALLOW_HIT_FILE = {"tools/viewer/shot_root.py", "shot.py", "reports_root_baseline.py"}


def _py_files(root: Path):
    """扫描规范脚本（根级 + 族目录 + 分层）；旧 root.glob 在分类后只看到 10 件、审计失明。"""
    root = Path(root)
    try:
        import registry
        files = registry.script_paths(root)
    except Exception:  # noqa: BLE001
        files = sorted(root.glob("*.py"))
    for p in sorted(files):
        if p.name == Path(__file__).name:      # 本文件里出现这些字符串是在描述它们
            continue
        yield p, p.read_text(encoding="utf-8", errors="replace")


def _enclosing(text: str, lineno: int) -> str:
    lines = text.splitlines()
    start = 0
    for i in range(lineno - 1, -1, -1):
        if lines[i].startswith("def ") or lines[i].startswith("class "):
            start = i
            break
    end = len(lines)
    for j in range(lineno, len(lines)):
        if (lines[j].startswith("def ") or lines[j].startswith("class ")) and j > start:
            end = j
            break
    return "\n".join(lines[start:end])


def audit(root=None, ledger=None):
    root = Path(root or HERE)
    fails, callers = [], []
    for p, text in _py_files(root):
        rel = p.relative_to(root).as_posix() if p.is_relative_to(root) else p.name
        if HIT_FILE in text and p.name not in _ALLOW_HIT_FILE and rel not in _ALLOW_HIT_FILE:
            fails.append("A1 台账路径出现在非 shot.py：%s" % rel)
        lines = text.splitlines()
        for i, line in enumerate(lines, 1):
            if "record_hit(" in line and "def record_hit" not in line:
                block = "\n".join(lines[i - 1:i + 3])
                callers.append((p.name, i, line.strip(), block, text))
    for name, i, _line, block, text in callers:
        if "rendered_by" not in block:
            fails.append("A2 %s:%d 调 record_hit 没传 rendered_by → 这行会自称 covered" % (name, i))
            continue
        if name.startswith("test_"):
            continue                           # 测试文件故意伪造台账，不是入口
        body = _enclosing(text, i)
        if re.search(r'rendered_by\s*=\s*["\']spec["\']', _line):
            if not any(sym in body for sym in SPEC_ENGINE_SYMS):
                fails.append("A2b %s:%d 声明 spec，但所在函数没有 spec 引擎符号" % (name, i))
            if LEGACY_SYM in body:
                fails.append("A2b %s:%d 声明 spec，但所在函数含 %s（有 fallback 分支）" % (name, i, LEGACY_SYM))
        if (re.search(r'rendered_by\s*=\s*["\']legacy["\']', _line)
                and LEGACY_SYM not in body and "_script(" not in body):
            fails.append("A2b %s:%d 声明 legacy，但所在函数没有 legacy 入口符号" % (name, i))

    shot_py = Path(root) / "tools/viewer/shot_root.py"   # 2026-12-13 改名（原 shot.py 与包同名互遮）
    if shot_py.exists():
        src = shot_py.read_text(encoding="utf-8", errors="replace")
        if "def hits_summary(" in src and "def cmd_hits(" in src:
            body = src[src.index("def hits_summary("):src.index("def cmd_hits(")]
            if "rendered_by" not in body:
                fails.append("A3 hits_summary 没读 rendered_by：又回到信任行内自称的 covered")

    path = Path(ledger or os.environ.get("RIGCHECK_SPEC_HITS") or (get_roots(tool_root=root).reports_root / HIT_FILE))
    counts, phases = {}, {}
    if path.exists():
        for ln in path.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                fails.append("A4 台账有解析不了的行：%s" % ln[:60])
                continue
            by = r.get("rendered_by") or ""
            counts[by or "(空)"] = counts.get(by or "(空)", 0) + 1
            ph = r.get("phase") or "(无)"
            phases[ph] = phases.get(ph, 0) + 1
            if (r.get("epoch") or "") == "e1" and r.get("grid_emitted") is True:
                fails.append("A9 epoch=e1 却 grid_emitted=true：e1 定义（无 grid）被破坏，需开 e2")
            if ph == "post-switch" and not (r.get("epoch") or ""):
                fails.append("A8 post-switch 行缺 epoch（攒量期变更点无法分组）")
            if ph == "post-switch" and not by:
                fails.append("A6 post-switch 行缺 rendered_by（回滚时无法分清旧行与写失败）")
            if r.get("covered") is True and by and by != "spec":
                fails.append("A4 covered=true 但 rendered_by=%r（%s）" % (by, r.get("source")))
            if by == "spec" and r.get("covered") is not True:
                exp, got = int(r.get("views_expect") or 0), int(r.get("views_emitted") or 0)
                if exp and got >= exp:
                    fails.append("A7 spec 渲染且方向齐却未标 covered（%s）" % r.get("source"))
    # A7：独立重算五桶，与 hits_summary 比对（不共享实现，避免同一个 bug 两次）
    if path.exists():
        try:
            sys.path.insert(0, str(root))
            if (Path(root) / "tools" / "viewer" / "shot_root.py").exists():
                from tools.viewer import shot_root as _S
            else:
                import shot as _S
            summ = _S.hits_summary()
        except Exception as e:                      # 台账在但 shot 不可用：报出来，不静默
            fails.append("A7 无法加载 shot.hits_summary：%s" % e)
            summ = {}
        if summ:
            buckets = {}
            for ln in path.read_text(encoding="utf-8").splitlines():
                if not ln.strip():
                    continue
                try:
                    r = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if r.get("rolled_back") is True:
                    continue
                t = r.get("tag") or "-"
                b = buckets.setdefault(t, {"covered": 0, "partial": 0, "legacy": 0,
                                           "bare": 0, "unmarked": 0})
                by = r.get("rendered_by") or ""
                if r.get("covered") is True and by == "spec":
                    b["covered"] += 1
                elif by == "spec" and int(r.get("views_expect") or 0) and \
                        int(r.get("views_emitted") or 0) < int(r.get("views_expect") or 0):
                    b["partial"] += 1
                elif r.get("spec_hit") is True and by == "legacy":
                    b["legacy"] += 1
                elif r.get("spec_hit") is False:
                    b["bare"] += 1
                else:
                    b["unmarked"] += 1
            for t, b in buckets.items():
                got = summ.get(t)
                if not got:
                    fails.append("A7 台账 tag=%r 在 hits 输出里缺席" % t)
                    continue
                for k, v in b.items():
                    if got.get(k) != v:
                        fails.append("A7 %s.%s 重算=%d / hits=%r" % (t, k, v, got.get(k)))
                if not got.get("equation_ok", True):
                    fails.append("A7 %s 计数等式不成立：%s" % (t, got.get("reasons")))
    return fails, callers, counts, phases

def selftest() -> int:
    """三条脏样本，审计必须各自报 FAIL。"""
    bad = []
    td = Path(tempfile.mkdtemp())
    try:
        # F1：台账脏行 —— covered=true 配 legacy
        led = td / "h.jsonl"
        write_json(led, {'covered': True, 'rendered_by': 'legacy', 'source': 'a.glb'}, newline=True)
        fails = audit(root=td, ledger=led)[0]
        if not any(f.startswith("A4") for f in fails):
            bad.append("F1 台账 covered=true+legacy 没被 A4 抓到")

        # F2：调用点漏传 rendered_by（并放一个干净的 shot.py 免得 A1/A3 干扰）
        (td / "shot.py").write_text(
            "def hits_summary():\n    return rendered_by\n\n\ndef cmd_hits():\n    pass\n\n"
            "def record_hit(x):\n    pass\n", encoding="utf-8")
        (td / "writer.py").write_text(
            "def go(src):\n    record_hit(src, mode='fast')\n", encoding="utf-8")
        fails = audit(root=td, ledger=td / "none.jsonl")[0]
        if not any(f.startswith("A2 ") for f in fails):
            bad.append("F2 漏传 rendered_by 没被 A2 抓到")

        # F4：声明 spec 但函数里有 legacy fallback → A2b 必须抓到
        (td / "shot2.py").write_text(
            "ENGINE = 'e'\n\ndef cmd_render():\n"
            "    if False:\n        run('shot_turnaround.py')\n"
            "    record_hit(src, rendered_by='spec')\n", encoding="utf-8")
        fails = audit(root=td, ledger=td / "none.jsonl")[0]
        if not any("含 shot_turnaround" in f for f in fails):
            bad.append("F4 spec 声明配 legacy fallback 没被 A2b 抓到")

        # F5：post-switch 行缺路径证据 → A6 必须抓到
        led2 = td / "h2.jsonl"
        write_json(
            led2,
            {'phase': 'post-switch', 'rendered_by': '', 'covered': False, 'source': 'a.glb'},
            newline=True,
        )
        fails = audit(root=td, ledger=led2)[0]
        if not any(f.startswith("A6") for f in fails):
            bad.append("F5 post-switch 缺 rendered_by 没被 A6 抓到")

        # F6：方向齐、spec 渲染，却没标 covered → A7 必须抓到
        led3 = td / "h3.jsonl"
        write_json(
            led3,
            {'tag': 't', 'rendered_by': 'spec', 'views_expect': 4, 'views_emitted': 4, 'covered': False, 'source': 'a.glb'},
            newline=True,
        )
        fails = audit(root=td, ledger=led3)[0]
        if not any(f.startswith("A7") for f in fails):
            bad.append("F6 方向齐却 covered=false 没被 A7 抓到")

        # F7：e1 行带 grid → A9 必须抓到（e2 该开了）
        led4 = td / "h4.jsonl"
        write_json(
            led4,
            {'epoch': 'e1', 'grid_emitted': True, 'covered': True, 'rendered_by': 'spec', 'phase': 'post-switch', 'source': 'a.glb'},
            newline=True,
        )
        fails = audit(root=td, ledger=led4)[0]
        if not any(f.startswith("A9") for f in fails):
            bad.append("F7 e1 带 grid 没被 A9 抓到")

        # F3：旁路写台账路径
        (td / "other.py").write_text(
            "def dump(rows):\n    open('shot_spec_hits.jsonl', 'a')\n", encoding="utf-8")
        fails = audit(root=td, ledger=td / "none.jsonl")[0]
        if not any(f.startswith("A1") for f in fails):
            bad.append("F3 旁路写台账没被 A1 抓到")
    finally:
        import shutil
        shutil.rmtree(td, ignore_errors=True)
    if bad:
        print("SELFTEST_FAIL")
        for b in bad:
            print("  × " + b)
        return 1
    print("SELFTEST_PASS 七条脏样本各被对应断言抓到（A4 / A2 / A2b / A1 / A6 / A7 / A9）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--root", default="")
    ap.add_argument("--ledger", default="")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    fails, callers, counts, phases = audit(a.root or None, a.ledger or None)
    if not a.quiet:
        print("写入口（record_hit 调用点 %d 个）：" % len(callers))
        for name, i, line, _b, _t in callers:
            print("  · %s:%d %s" % (name, i, line[:90]))
        print("台账 rendered_by 分布：%s" % (counts or "（无台账）"))
        print("台账 phase 分布：%s" % (phases or "（无台账）"))
    if fails:
        print("\nAUDIT_FAIL")
        for f in fails:
            print("  × " + f)
        return 1
    print("AUDIT_PASS A1–A9 全部成立")
    return 0


if __name__ == "__main__":
    sys.exit(main())
