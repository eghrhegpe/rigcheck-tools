# -*- coding: utf-8 -*-
"""test_status_refresh_rc.py — 「刷新失败」只认 rc≥2，rc=1（有红）是刷新成功

背景（2026-12-06，docs/1049 §六）：viewer_serve 原来把 `run.py status` 的
`returncode != 0` 当作刷新失败，而 run.py 的退出码语义是 `1 if red else 0`
——status.json 明明写成功了，只要仓里有一件红资产，控制台每次刷新都标
stale「回旧读数」，人看到的就是"数据不可信"。真失败（崩、超时）才是 stale。
"""
import importlib.util
import re
import sys
from pathlib import Path
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

FAIL, N = [], [0]


def ok(name, cond):
    N[0] += 1
    if not cond:
        FAIL.append(name)


spec = importlib.util.spec_from_file_location("vs", HERE / "tools" / "viewer" / "viewer_serve.py")
vs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vs)

ok("rc=0 全绿 → 不算失败", vs._refresh_failed(0) is False)
ok("rc=1 有红但已写出 → 不算失败", vs._refresh_failed(1) is False)
ok("rc=2 python 异常 → 失败", vs._refresh_failed(2) is True)
ok("rc=1 不产生 stale（反向：返回值必须是 bool）", isinstance(vs._refresh_failed(1), bool))
ok("信号杀（负 rc）算失败", vs._refresh_failed(-9) is True)
ok("超时假值 rc=124 算失败", vs._refresh_failed(124) is True)

src = (HERE / "tools" / "viewer" / "viewer_serve.py").read_text(encoding="utf-8")
ok("stale 判定走 _refresh_failed（旧写法已消失）",
   "_refresh_failed(st_run.returncode)" in src
   and not re.search(r"d_stale\s*=\s*st_run\.returncode\s*!=\s*0", src))
ok("rc=1 有可读日志（不再静默）", "rc=1（有红资产）" in src)
# 缩进不再是契约：邻居重排过这段（嵌套加深），只认「超时 → d_stale=True」这个语义
ok("timeout 仍算 stale",
   "st_run = _run([PY, os.path.join(HERE, \"run.py\"), \"status\"], 120)" in src
   and bool(re.search(r"except subprocess\.TimeoutExpired:\s*\n\s*d_stale = True", src)))

if FAIL:
    print("FAIL %d/%d:" % (len(FAIL), N[0]))
    for f in FAIL:
        print("  -", f)
    sys.exit(1)
print("PASS %d 项" % N[0])

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
