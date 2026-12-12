# -*- coding: utf-8 -*-
"""probe_catalog.py — 「摸牌」用的通用代码气味目录（2026-12-12，非门禁）。

为什么单开一个文件而不并进 toollint：这些判据**没有本仓口径**，也不该拦提交——
它们是横向对照用的探针：同一把尺子量两棵树，看谁在什么形状上更密，然后抽样定精度。
凡是抽样后确认有真 bug 的形状，才考虑升格成 toollint 的硬规则（并配负控）。

六种形状（都只看 AST，不看风格偏好）：
  1. mutable-default  def f(x=[])        共享可变默认值 → 跨调用串状态
  2. bare-except      except:            连 KeyboardInterrupt/SystemExit 一起吞
  3. assert-in-lib    非测试件里的 assert 校验 → python -O 下整条校验消失
  4. shell-true       subprocess(..., shell=True) → 注入面 + 转义坑
  5. eval-exec        eval(/exec(        动态执行
  6. dup-dict-key     字面量字典重复键 → 后值静默覆盖前值
"""
from __future__ import annotations

import ast
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache"}


def py_files(root: Path):
    for p in sorted(root.rglob("*.py")):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        yield p


def _scan_file(p: Path):
    try:
        tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return None
    return tree


def mutable_default(p: Path):
    tree = _scan_file(p)
    if tree is None:
        return []
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        args = n.args
        for d in list(args.defaults) + [d for d in args.kw_defaults if d is not None]:
            if isinstance(d, (ast.List, ast.Dict, ast.Set)) or (
                    isinstance(d, ast.Call) and getattr(d.func, "id", "") in ("list", "dict", "set")):
                out.append((str(p), getattr(d, "lineno", n.lineno), f"{n.name}(…) 默认值可变"))
    return out


def bare_except(p: Path):
    tree = _scan_file(p)
    if tree is None:
        return []
    return [(str(p), n.lineno, "except:（裸捕获，含 KeyboardInterrupt/SystemExit）")
            for n in ast.walk(tree)
            if isinstance(n, ast.ExceptHandler) and n.type is None]


def assert_in_lib(p: Path):
    if p.name.startswith("test_") or "tests" in p.parts:
        return []
    tree = _scan_file(p)
    if tree is None:
        return []
    return [(str(p), n.lineno, "assert 充当运行时校验（-O 下消失）")
            for n in ast.walk(tree) if isinstance(n, ast.Assert)]


def shell_true(p: Path):
    tree = _scan_file(p)
    if tree is None:
        return []
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            for kw in n.keywords:
                if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    out.append((str(p), n.lineno, "subprocess(..., shell=True)"))
    return out


def eval_exec(p: Path):
    tree = _scan_file(p)
    if tree is None:
        return []
    return [(str(p), n.lineno, f"{n.func.id}(...)")
            for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("eval", "exec")]


def dup_dict_key(p: Path):
    tree = _scan_file(p)
    if tree is None:
        return []
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            seen = {}
            for k in n.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, (str, int, float, bool)):
                    key = (type(k.value).__name__, k.value)
                    if key in seen:
                        out.append((str(p), k.lineno, f"重复键 {k.value!r}（前值在第 {seen[key]} 行被静默覆盖）"))
                    else:
                        seen[key] = k.lineno
    return out


DETECTORS = [
    ("mutable-default", mutable_default),
    ("bare-except", bare_except),
    ("assert-in-lib", assert_in_lib),
    ("shell-true", shell_true),
    ("eval-exec", eval_exec),
    ("dup-dict-key", dup_dict_key),
]


def scan(root: Path, base: Path | None = None):
    """返回 {detector: [(相对路径, 行, 说明)]}；base 给了就把路径相对化。"""
    base = base or root
    res = {name: [] for name, _ in DETECTORS}
    n_files = 0
    for p in py_files(root):
        n_files += 1
        for name, fn in DETECTORS:
            for f, ln, why in fn(p):
                try:
                    rel = Path(f).relative_to(base).as_posix()
                except ValueError:
                    rel = f
                res[name].append((rel, ln, why))
    res["_files"] = n_files
    return res


def _cli(argv):
    import sys
    if len(argv) < 2:
        print("用法：probe_catalog.py <目录> [--top N]")
        return 2
    root = Path(argv[1]).resolve()
    top = 5
    if "--top" in argv:
        top = int(argv[argv.index("--top") + 1])
    res = scan(root, base=root)
    print(f"[catalog] {root}  {res['_files']} 个 .py")
    for name, _fn in DETECTORS:
        hits = res[name]
        print(f"  {name:16s}{len(hits):4d}")
        for f, ln, why in hits[:top]:
            print(f"      - {f}:{ln}  {why}")
    return 0


if __name__ == "__main__":
    import sys as _s
    _s.exit(_cli(_s.argv))
