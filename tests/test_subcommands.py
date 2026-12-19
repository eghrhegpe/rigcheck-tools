# -*- coding: utf-8 -*-
"""test_subcommands.py — 子命令表与台账 entry 的一致性（2026-12-11，缺陷登记 D-04）

钉住四件事：

1. **表是从 AST 读出来的，且认得连字符**：`rebuild-lian` 必须在内。旧正则
   `[A-Za-z0-9_]+` 把它漏掉，于是「台账写了 rebuild-lian」反而被判红——
   判据错的时候，正确数据会以「违规」的样子出现。
2. **子命令 → 处理函数 一一对上**：`gate → cmd_gate`。只数名字不够——名字在、
   分派指针空（`set_defaults` 漏了）的 parser 是一条死命令。
3. **台账 397 条 entry 全部合法**：只允许 专用子命令名 / `raw` / `None`。
   这条是 D-04 的写入端闸：手改 `rigcheck_tools.py` 写了 `"main"` 这类假值，
   跑一次 selftest 就红，不用等 toollint 那 40 秒。
4. **假值必须被拒**：`"main"` / `"-"` / `""` / `"none"` 都不是合法入口，且报错要
   说清楚该怎么改（否则下一次还是照抄）。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import rigcheck_tools as RT
from infrastructure.registry import subcommands as S

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


# ── 1. 表本身
t = S.table()
nm = S.names()
ok("子命令数 > 90", len(t) > 90, str(len(t)))
ok("rebuild-lian 在表里（旧正则漏的就是它）", "rebuild-lian" in nm)
ok("raw 是合法子命令（手写分派）", "raw" in nm)
ok("gate → cmd_gate", t.get("gate") == "cmd_gate", str(t.get("gate")))
ok("每个子命令都有处理函数", all(v for v in t.values()))
ok("表与 names 同源", nm == frozenset(t) | S.SPAWN)
ok("默认扫描 cli_parser.py 单源", S.DEFAULT_SOURCE.name == "cli_parser.py" and S.DEFAULT_SOURCE.is_file())

# ── 1b. 新单源与 build_parser 的真实 parser / 处理函数一一对上（CLI 拆分回归）
import run  # noqa: E402
_ap = run.build_parser()
_sub_action = next(x for x in _ap._actions if x.__class__.__name__ == "_SubParsersAction")
ok("parser 子命令集合与表一致", set(_sub_action.choices) == set(t),
   f"parser={len(_sub_action.choices)} table={len(t)}")
_bad_func = []
for _name, _sp in _sub_action.choices.items():
    _fn = _sp.get_default("func")
    if _fn is None or getattr(_fn, "__name__", None) != t.get(_name):
        _bad_func.append(f"{_name}->{getattr(_fn, '__name__', None)}!={t.get(_name)}")
ok("parser func 与表一致且绑定到 run 的真实处理函数",
   not _bad_func and all(getattr(run, v, None) is not None for v in t.values()),
   "；".join(_bad_func[:4]))

# ── 2. 校验函数
ok("None 合法（run.py 不直接调）", S.check(None)[0])
ok("专用子命令合法", S.check("gate")[0])
ok("raw 合法", S.check("raw")[0])
for fake in ("main", "-", "", "none", "run"):
    good, why = S.check(fake)
    ok(f"假值 {fake!r} 必须被拒", not good, why)
ok("非 str/None 被拒", not S.check(3)[0])
ok("报错说清楚了合法形态", "不是 run.py 子命令" in S.check("main")[1])

# ── 3. 全量台账（D-04 写入端闸）
bad = []
for name, meta in RT.TOOLS.items():
    good, why = S.check(meta.get("entry"))
    if not good:
        bad.append(f"{name}={meta.get('entry')!r}")
ok("台账 entry 全部合法", not bad, "；".join(bad[:6]))

# 反向：raw 只该给「真能直跑」的 runner
kinds, unknown = {}, []
for name, meta in RT.TOOLS.items():
    try:
        kinds[name] = RT.runner_kind(meta)
    except ValueError:
        unknown.append(f"{name}={meta.get('runner')!r}")
ok("台账 runner 全部合法", not unknown, "；".join(unknown))
wrong_raw = [k for k, m in RT.TOOLS.items()
             if m.get("entry") == "raw" and kinds.get(k) not in
             ("python", *RT.BLENDER_KINDS)]
ok("raw 只挂在可直跑的 runner 上", not wrong_raw, "；".join(wrong_raw[:6]))

print("%d/%d" % (N[0] - len(FAIL), N[0]))
for f in FAIL:
    print("FAIL", f)
sys.exit(1 if FAIL else 0)
