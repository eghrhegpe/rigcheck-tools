# -*- coding: utf-8 -*-
"""subcommands.py — `run.py` 子命令表的**唯一实现**（2026-12-11，缺陷登记 D-04）

**为什么有这个文件**：同一件事此前有两份实现、两套模式，还不一样——

* `toollint.check_tools_registry()`：`re.findall(r'add_parser\\(\\s*"([A-Za-z0-9_]+)"')`
* `run.py` 的 skillxref：`re.findall(r'sub\\.add_parser\\("([a-z][a-z0-9_-]*)"')`

前者不认连字符，于是 `rebuild-lian` 这种真子命令被算成「不是子命令」；后者不认大写和
`add_parser` 前面不是 `sub.` 的写法。两份正则谁都可能把台账判红/判绿，而红绿本身是
「台账 entry 对不对」的唯一判据。**判据有两份，等于没有判据。**

**这里的口径**：读 `run.py` 的 AST，不读文本——

* `x = <any>.add_parser("name", ...)` → 变量 `x` 绑定子命令名 `name`
* `x.set_defaults(func=cmd_y)` → `name → cmd_y`
* 顺序按 `(lineno, col_offset)` 逐函数走，因为 `g`/`s`/`b` 这类变量名在各段代码里复用，
  全局一张表会被后写的覆盖前面（第一版就这么错了：98 个子命令只剩 86 个名字）

`raw` 是手写切参数的分派（`cmd_raw_cli`），不经 `add_parser`，但它确实是子命令，
所以 `SPAWN` 里显式补上——**补的是实现里真有的东西，不是补一个想让检查通过的名字**。
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import ast
from pathlib import Path

HERE = TOOL_REPO_ROOT
# CLI 声明单源：build_parser / _parse_* 已从 run.py 迁到 cli_parser.py（2026-12-19）。
DEFAULT_SOURCE = HERE / "infrastructure" / "registry" / "cli_parser.py"
SPAWN = frozenset({"raw"})     # 不经 add_parser 的真子命令（cmd_raw_cli）

_cache: dict[str, object] = {}


def table(run_py: str | Path | None = None) -> dict[str, str]:
    """{子命令名: 处理函数名}。默认扫描 cli_parser.py；文件改动（mtime/大小）自动失效。"""
    p = Path(run_py) if run_py else DEFAULT_SOURCE
    st = p.stat()
    key = str(p)
    cached = _cache.get(key)
    if cached and cached[0] == (st.st_mtime_ns, st.st_size):
        return dict(cached[1])

    tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
    out: dict[str, str] = {}
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
        local: dict[str, str] = {}
        nodes = [x for x in ast.walk(fn) if isinstance(x, (ast.Assign, ast.Expr))]
        nodes.sort(key=lambda x: (x.lineno, x.col_offset))      # 源码顺序，防变量名复用串台
        for node in nodes:
            call = getattr(node, "value", None)
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                continue
            attr = call.func.attr
            if attr == "add_parser" and isinstance(node, ast.Assign) and call.args:
                a0 = call.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            local[t.id] = a0.value
            elif attr == "set_defaults" and isinstance(call.func.value, ast.Name):
                sub = local.get(call.func.value.id)
                if not sub:
                    continue
                for kw in call.keywords:
                    if kw.arg != "func":
                        continue
                    if isinstance(kw.value, ast.Name):
                        out[sub] = kw.value.id
                    elif isinstance(kw.value, ast.Subscript):
                        # 处理函数从 commands 映射注入：func=commands["cmd_x"]
                        sl = kw.value.slice
                        if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                            out[sub] = sl.value
    _cache[key] = ((st.st_mtime_ns, st.st_size), dict(out))
    return out


def names(run_py: str | Path | None = None) -> frozenset[str]:
    """全部合法子命令名（含手写分派的 `raw`）。"""
    return frozenset(table(run_py)) | SPAWN


def check(entry, run_py: str | Path | None = None) -> tuple[bool, str]:
    """校验台账 `entry` 字段。三种合法值：专用子命令名 / `raw` / `None`。

    `None` 是「run.py 不直接调」，不是「还没写」——所以空串、`"-"`、`"main"` 全部不合法：
    它们让下游（code_index / script_inventory / refgraph）读到一个看起来有、实际不存在的入口。
    """
    if entry is None:
        return True, "None（run.py 不直接调）"
    if not isinstance(entry, str):
        return False, f"类型不是 str/None：{type(entry).__name__}"
    if entry in names(run_py):
        return True, f"子命令 {entry}"
    hint = "（历史上写作 'main'/'-'/'none' 的 36 条已在 2026-12-11 按此表校正）"
    return False, f"不是 run.py 子命令：{entry!r}{hint}"


def main(argv=None) -> int:
    """`python -m subcommands [--json]`：给人看的子命令表。"""
    argv = list(argv if argv is not None else [])
    t = table()
    if "--json" in argv:
        import json
        print(json.dumps(t, ensure_ascii=False, indent=1, sort_keys=True))
        return 0
    print(f"run.py 子命令 {len(t)} 个 + 手写分派 {sorted(SPAWN)}")
    for name in sorted(t):
        print(f"  {name:20s} → {t[name]}")
    return 0


if __name__ == "__main__":
    import os as _os
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    from rigcheck_util import ensure_utf8_stdio

    ensure_utf8_stdio()          # 直跑件打印 → 必须兜底，否则 Windows 控制台 cp936 当场 UnicodeEncodeError
    raise SystemExit(main())
