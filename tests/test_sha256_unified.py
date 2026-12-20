# -*- coding: utf-8 -*-
"""test_sha256_unified.py — 文件 sha256「单一实现」守卫（2026-12-19）。

唯一实现：`paths_hash.file_digest / sha256_file / sha16_file / sha256_of / sha1_of / md5_of`。
哈希类脚本不许再各写各的：

  A. 薄封装 —— 函数体（去掉 docstring）只剩 `return <文件摘要调用>`（参数原样转发、切片、
     `or ""` 容忍包装）。薄封装会让口径重新分叉（short 截几位、缺件返回 None 还是抛错），
     调用方也会继续依赖本地别名而不是 paths_hash。

  B. 自写文件摘要 —— `hashlib.sha256(f.read_bytes())` 整读内存，或
     `h = hashlib.sha256(); for chunk in iter(lambda: f.read(...), b""): h.update(chunk)`
     手写分块。大 .blend/.glb 整块进内存，块大小 / 异常口径也各写各的。

  C. 绕过摘要 API 直接 import/call hashlib —— 内存字节走 `paths_hash.bytes_digest`，
     文本走 `paths_hash.text_digest`（编码/errors/截断口径只留一份）。
     活跃代码里除 `paths_hash.py` 外不许再出现 `hashlib`（含嵌在字符串里的 Blender 脚本）。

豁免（写清理由，不是漏网）：
  - tests/：测试自带独立 oracle（拿 hashlib 整读做对照）是刻意的，不算重复实现。
  - probes/、probe*、archive*：冻结的历史对照实验 / 档案，改了反而毁证据。
  - paths_hash.py：唯一实现本体。
  - shot/shot_meta.py::sha8：公共抬头 API，契约是「读不到给空串」（容忍语义），5 个模块共用。

末尾有负控（合成违规样例必须被抓），防止守卫被"改松"后静默失效。
"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SHA_NAMES = {
    "file_digest", "sha256_file", "sha16_file", "sha256_of",
    "sha1_of", "md5_of",
}
HASHLIB_ALGOS = {"sha256", "sha1", "md5"}
SKIP_DIRS = {".git", "__pycache__", "archive", "probes", "probe", "reports", "tests", ".gate_cache", "node_modules"}
ALLOW = {
    ("shot/shot_meta.py", "sha8"),   # 容忍语义公共 API：读不到给空串（旧路径 shim）
    ("core/shot_meta.py", "sha8"),   # 2026-12-20 下沉 core 后唯一实现；与上一行同一 API
}
SHA_SOURCE_MODULES = {"paths_hash", "rigcheck_util"}
_HASHLIB_STR = re.compile(r"hashlib\s*\.|__import__\(\s*[\"']hashlib")

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def _skip(rel: Path) -> bool:
    if any(part in SKIP_DIRS or part.startswith("archive") for part in rel.parts):
        return True
    return rel.name.startswith("probe")   # 冻结的对照实验（与 test_proc_io_git 同一豁免）


def _unwrap_thin(expr: ast.AST) -> ast.AST:
    """剥掉切片 (`f(p)[:16]`) 与 `or ""` 容忍包装，返回最内层表达式。"""
    while True:
        if isinstance(expr, ast.Subscript):
            expr = expr.value
        elif isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
            vals = [v for v in expr.values
                    if not (isinstance(v, ast.Constant) and isinstance(v.value, str))]
            if len(vals) == len(expr.values) or not vals:
                return expr
            expr = vals[-1]
        else:
            return expr


def _local_sha_names(tree: ast.AST) -> set:
    """本文件里指向文件摘要函数的本地名字（`from paths_hash import sha256_file as X` 等）。"""
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module in SHA_SOURCE_MODULES:
            for a in n.names:
                if a.name in SHA_NAMES:
                    names.add(a.asname or a.name)
    return names


def _hashlib_names(tree: ast.AST):
    """返回 (模块别名集合, 直接导入的算法名集合)。"""
    mods, algos = {"hashlib"}, set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name == "hashlib":
                    mods.add(a.asname or "hashlib")
        elif isinstance(n, ast.ImportFrom) and n.module == "hashlib":
            for a in n.names:
                if a.name in HASHLIB_ALGOS:
                    algos.add(a.asname or a.name)
    return mods, algos


def _body_without_docstring(node: ast.FunctionDef):
    body = list(node.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    return body


def _is_hashlib_algo_call(call: ast.Call, mods: set, algos: set):
    """call 是否 `hashlib.<algo>(...)` / `<alias>.<algo>(...)` / 直接导入的 `<algo>(...)`。"""
    f = call.func
    if isinstance(f, ast.Attribute) and f.attr in HASHLIB_ALGOS \
            and isinstance(f.value, ast.Name) and f.value.id in mods:
        return f.attr
    if isinstance(f, ast.Name) and f.id in algos:
        return f.id
    return None


def _contains_read(call: ast.Call) -> bool:
    for sub in ast.walk(call):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) \
                and sub.func.attr in ("read", "read_bytes"):
            return True
    return False


def _find_violations(src: str, rel: str):
    """返回违规描述列表（空 = 干净）。"""
    tree = ast.parse(src)
    local_names = _local_sha_names(tree)
    mods, algos = _hashlib_names(tree)
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        if (rel.replace("\\", "/"), node.name) in ALLOW:
            continue
        body = _body_without_docstring(node)
        # A. 薄封装：单条 return，值本身就是文件摘要调用（允许切片/or ""）
        if len(body) == 1 and isinstance(body[0], ast.Return) and body[0].value is not None:
            base = _unwrap_thin(body[0].value)
            if isinstance(base, ast.Call):
                f = base.func
                hit = (isinstance(f, ast.Name) and f.id in local_names) \
                    or (isinstance(f, ast.Attribute) and f.attr in SHA_NAMES) \
                    or (_is_hashlib_algo_call(base, mods, algos) and _contains_read(base))
                if hit:
                    bad.append(f"{rel}:{node.lineno} {node.name} 薄封装文件摘要 → 直接调 paths_hash")
        # B. 自写文件摘要：整读内存再 hashlib / 手写分块 update 循环
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Call):
                continue
            algo = _is_hashlib_algo_call(sub, mods, algos)
            if not algo:
                continue
            if sub.args and _contains_read(sub):
                bad.append(f"{rel}:{sub.lineno} {node.name} hashlib.{algo}(…read…) 整读内存 → paths_hash")
            elif not sub.args:
                # 手写分块：for chunk in iter(lambda: f.read(...), b""): h.update(chunk)
                for loop in ast.walk(node):
                    if not isinstance(loop, ast.For):
                        continue
                    iter_ok = any(isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                                  and c.func.id == "iter" for c in ast.walk(loop.iter)) \
                        and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                                and c.func.attr == "read" for c in ast.walk(loop.iter))
                    upd_ok = any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                                 and c.func.attr == "update" for c in ast.walk(loop))
                    if iter_ok and upd_ok:
                        bad.append(f"{rel}:{sub.lineno} {node.name} hashlib.{algo}() 手写分块循环 → paths_hash")
                        break
    # C. 直接 import / 调用 hashlib（含嵌在字符串里的脚本）：统一走 paths_hash.bytes_digest/text_digest
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] == "hashlib":
                    bad.append(f"{rel}:{node.lineno} 直接 import hashlib → paths_hash.bytes_digest/text_digest")
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "hashlib":
            bad.append(f"{rel}:{node.lineno} 直接 from hashlib import → paths_hash.bytes_digest/text_digest")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and _HASHLIB_STR.search(node.value):
            bad.append(f"{rel}:{node.lineno} 字符串内嵌 hashlib 摘要 → paths_hash.bytes_digest/text_digest")
    return bad


def main():
    files = sorted(p for p in ROOT.rglob("*.py") if p.name != "paths_hash.py")
    n = 0
    for p in files:
        rel = p.relative_to(ROOT)
        if _skip(rel):
            continue
        n += 1
        try:
            src = p.read_text(encoding="utf-8")
            FAILS.extend(_find_violations(src, str(rel)))
        except (SyntaxError, UnicodeDecodeError):
            continue
    check("扫描到的活跃 .py 数 > 100", n > 100, True)


main()

# ---------------- 负控：下面这些合成样例必须全部被抓到 / 必须不误报 ----------------
NC = [
    ("纯别名薄封装", "from paths_hash import sha256_file\ndef sha(p):\n    return sha256_file(p)\n", "x/a.py", 1),
    ("切片薄封装", "from paths_hash import sha256_file as _f\ndef file_sha(path, short=16):\n    return _f(path)[:short]\n", "x/a.py", 1),
    ("or '' 薄封装", "from rigcheck_util import sha256_of\ndef _sha16(p):\n    return sha256_of(p, short=16) or ''\n", "x/a.py", 1),
    ("属性调用薄封装", "import paths_hash\ndef sha(p):\n    return paths_hash.sha16_file(p)\n", "x/a.py", 1),
    ("整读 hashlib（C+B 两条都报）", "import hashlib\nfrom pathlib import Path\ndef f(p):\n    return hashlib.sha256(Path(p).read_bytes()).hexdigest()\n", "x/a.py", 2),
    ("手写分块（C+B 两条都报）", "import hashlib\ndef f(p):\n    h = hashlib.sha256()\n    with open(p, 'rb') as fh:\n        for c in iter(lambda: fh.read(1 << 20), b''):\n            h.update(c)\n    return h.hexdigest()\n", "x/a.py", 2),
    ("字典里调用不算薄封装", "from paths_hash import sha256_file\ndef info(p):\n    return {'sha': sha256_file(p), 'n': 1}\n", "x/a.py", 0),
    ("统一走 bytes_digest 不算违规", "from paths_hash import bytes_digest\ndef h(b):\n    return bytes_digest(b)\n", "x/a.py", 0),
    ("豁免：shot_meta.sha8", "from paths_hash import sha256_of as _s\ndef sha8(path) -> str:\n    return _s(path, short=8) or ''\n", "shot/shot_meta.py", 0),
    ("豁免路径只对指定文件生效", "from paths_hash import sha256_of as _s\ndef sha8(path) -> str:\n    return _s(path, short=8) or ''\n", "other/shot_meta.py", 1),
    ("直接 import hashlib", "import hashlib\nimport json\n", "x/a.py", 1),
    ("多模块 import 列表里的 hashlib", "import os, sys, hashlib\n", "x/a.py", 1),
    ("from hashlib import sha256", "from hashlib import sha256\n", "x/a.py", 1),
    ("字符串里的 Blender 脚本用 hashlib", 'SCRIPT = """import hashlib\nhashlib.sha256(b"x")\n"""\n', "x/a.py", 1),
    ("字符串里提 hashlib 但没调用不算", "MSG = '哈希统一走 paths_hash，别用 hashlib 了'\n", "x/a.py", 0),
]
for label, src, rel, want in NC:
    got = len(_find_violations(src, rel))
    check("负控：" + label, got, want)

if FAILS:
    print("FAIL %d 项：" % len(FAILS))
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("OK 文件摘要单一实现守卫：无薄封装 / 无自写文件分块循环 / 无直接 hashlib（含 %d 条负控）" % len(NC))