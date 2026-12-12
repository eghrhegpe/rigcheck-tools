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
import re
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


# ── 第二轮：运行时形状（2026-12-12 10:5x） ─────────────────────────────────

ABS_PREFIXES = ("/Users/", "/home/", "/mnt/", "C:\\", "D:\\", "/private/")


def abs_path_literal(p: Path):
    tree = _scan_file(p)
    if tree is None:
        return []
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            v = n.value
            if len(v) > 6 and any(v.startswith(a) or f" {a}" in v[:40] for a in ABS_PREFIXES):
                out.append((str(p), getattr(n, "lineno", 0), f"绝对路径字面量 {v[:40]}…"))
    return out


def open_without_with(p: Path):
    tree = _scan_file(p)
    if tree is None:
        return []
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open":
            ctx = parents.get(n)
            # Path(...).open() / with open(...) : 前者 fun c 不是 Name；后者父链里有 withitem
            in_with = False
            q = n
            for _ in range(6):
                q = parents.get(q)
                if q is None:
                    break
                if isinstance(q, (ast.With, ast.AsyncWith)):
                    in_with = True
                    break
                if isinstance(q, ast.Assign):
                    # fp = open(...) 允许（后面可能 close），继续往上找 with
                    continue
            if not in_with:
                out.append((str(p), n.lineno, "open() 不在 with 里（泄漏/不关）"))
    return out


def except_return_none(p: Path):
    tree = _scan_file(p)
    if tree is None:
        return []
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.ExceptHandler):
            body = [b for b in n.body if not isinstance(b, ast.Expr)]
            if len(body) == 1 and isinstance(body[0], ast.Return):
                v = body[0].value
                is_none = v is None or (isinstance(v, ast.Constant) and v.value is None)
                if is_none:
                    out.append((str(p), n.lineno, "except → return None（失败被伪装成「没数据」）"))
    return out


RNG_NAMES = ("random", "uniform", "randint", "rand", "randn", "choice", "shuffle", "permutation")


def unseeded_random(p: Path):
    src = p.read_text(encoding="utf-8", errors="replace")
    # 三种「已定种」写法都要认：seed(...)、default_rng(<常量>)、Random(<常量>)。
    # 2026-12-12 实测教训：只认 `seed(` 会把 `np.random.default_rng(2026)` 全报成未定种
    # （hello-3dneko 的 11 条命中全属此类 → 精度 0/11，等于用错尺子量了一遍）。
    if re.search(r"\bseed\s*\(", src):
        return []
    if re.search(r"default_rng\s*\(\s*[^)\s]", src):
        return []
    if re.search(r"\bRandom\s*\(\s*[^)\s]", src):
        return []
    if re.search(r"\bRandomState\s*\(\s*[^)\s]", src):
        return []
    # rng 由调用方注入（`rng=None` 参数）时，本文件无从判定——为避免误报，直接跳过整文件。
    if re.search(r"\brng\s*=\s*None\b|rng\s*:\s*[^=]+=\s*None|, rng=None", src):
        return []
    tree = _scan_file(p)
    if tree is None:
        return []
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in RNG_NAMES:
            base = n.func.value
            base_name = getattr(base, "id", None) or getattr(base, "attr", "")
            if base_name in ("random", "np", "numpy", "rng", "prng"):
                out.append((str(p), n.lineno, f"{base_name}.{n.func.attr}() 而全文件无 seed("))
    return out


DETECTORS = [
    ("mutable-default", mutable_default),
    ("bare-except", bare_except),
    ("assert-in-lib", assert_in_lib),
    ("shell-true", shell_true),
    ("eval-exec", eval_exec),
    ("dup-dict-key", dup_dict_key),
    ("abs-path-literal", abs_path_literal),
    ("open-without-with", open_without_with),
    ("except-return-none", except_return_none),
    ("unseeded-random", unseeded_random),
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
