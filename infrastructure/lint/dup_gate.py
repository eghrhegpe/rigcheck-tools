#!/usr/bin/env python3
"""dup_gate.py — 同名模块双份账（棘轮：只减不增）。

为什么要有这道闸：2026-12-12 判据账本连红两轮，根因不是阈值，而是
`uv_verdict.py` / `anim_min.py` / `part_peek.py` 这类文件**根上一份、族目录一份**
同时存在于提交树里：本地工作树只看得见新的那份，CI 检出两版都在，账本数字对不上。
更根本的风险是「import 到底用了哪一份」——两份内容一旦分叉，测试绿的和线上跑的不是同一段代码。

口径：
  pair  —— 同一 basename 出现在 >1 个路径（排除 `__init__.py`）
  same  —— 这些副本内容完全相同（只是搬运残留，可删）
  diff  —— 内容不同（真分叉：必须人工决定留哪份）
  thin  —— 薄兼容转发件（2026-12-20 补）：无 def/class、≤80 行、只做符号转发或
            `sys.modules[__name__]` 模块别名，且带「兼容/转发/别名」自述。它只是旧
            路径的入口，不是第二份实现——同一 basename 只留 1 份实现时不算 pair；
            真正的两份实现（哪怕很短）仍照常计入。
`--check` 只在 pair 数或 diff 数**变大**时判红（棘轮），shrink 只提示。

用法：
  python3 dup_gate.py                 # 打印现状
  python3 dup_gate.py --check         # 门禁（rc=1 表示变差）
  python3 dup_gate.py --write         # 按当前提交树重写基线
  python3 dup_gate.py --diff          # 只列内容分叉的对（人要看的就是这些）
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, run_capture, write_json, git_argv  # noqa: E402
import ast
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

HERE = TOOL_REPO_ROOT
BASE = HERE / "baselines" / "dup_gate.json"
SKIP_DIRS = {".git", "vendor", "node_modules", "reports", "__pycache__"}


def _blobs(root: Path) -> dict:
    """→ {relpath: blob_sha}，只取提交树。读 index 会被兄弟会话的暂存重命名污染。"""
    try:
        out = run_capture(git_argv(str(root), "ls-tree", "-r", "HEAD"),
                          text=False, check=True).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return {}
    blobs = {}
    for line in out.splitlines():
        meta, _, name = line.partition("\t")
        parts = meta.split()
        if len(parts) != 3 or not name.endswith(".py"):
            continue
        # `archive/` 是坟场：死工具的冻结快照与活件同名是**必然**，不是风险。
        # 那里没人编辑，不存在「两份都在改」；算进来只会逼人删档案或调基线。
        if name.startswith("archive/"):
            continue
        if set(Path(name).parts) & SKIP_DIRS:
            continue
        blobs[name] = parts[2]
    return blobs


def _blob_texts(root: Path, paths: list) -> dict:
    """一次 `git cat-file --batch` 取回候选对的源码（逐件 `git show` 在百件级会慢到秒级）。"""
    if not paths:
        return {}
    payload = "".join("HEAD:%s\n" % p for p in paths).encode("utf-8")
    try:
        out = run_capture(git_argv(str(root), "cat-file", "--batch"), text=False,
                          check=True, input=payload).stdout
    except (OSError, subprocess.SubprocessError, TypeError):
        return {}
    texts, i = {}, 0
    for p in paths:
        j = out.find(b"\n", i)
        if j < 0:
            break
        hdr = out[i:j].split()
        if len(hdr) < 3 or hdr[1] == b"missing":
            i = j + 1
            continue
        size = int(hdr[2])
        texts[p] = out[j + 1:j + 1 + size].decode("utf-8", "replace")
        i = j + 1 + size + 1
    return texts


def _is_thin_reexport(src: str) -> bool:
    """兼容转发垫片：无任何 def/class、≤80 行、只做符号转发/模块别名，且自述为兼容件。

    判定要挡住「两份真实现」：只要定义了函数/类就不算垫片；常量各写一份（无转发 import）
    也不算。只剩 sys.path 引导 + from … import … 或 importlib.import_module + sys.modules 替换。
    """
    if not src or len(src.splitlines()) > 80:
        return False
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return False
    doc = ""
    body = tree.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        doc = body[0].value.value
    forwards = any(
        isinstance(n, ast.ImportFrom) and n.module
        and any(a.name not in ("annotations",) for a in n.names)
        for n in body)
    alias = "import_module(" in src or "sys.modules[__name__]" in src
    self_described = any(w in doc for w in ("兼容", "转发", "别名", "re-export"))
    return (forwards or alias) and (self_described or alias)


def survey(root: Path = HERE) -> dict:
    """→ {"pairs": {basename: [paths…]}, "same": n, "diff": {basename: [paths…]}, "count": n}"""
    blobs = _blobs(root)
    by = defaultdict(list)
    for name in blobs:
        base = name.rsplit("/", 1)[-1]
        if base == "__init__.py":
            continue
        by[base].append(name)
    groups = {k: sorted(v) for k, v in by.items() if len(v) > 1}
    texts = _blob_texts(root, [p for v in groups.values() for p in v])
    pairs = {}
    for k, v in groups.items():
        # 薄兼容转发件不是第二份实现：只留 1 份实现（+ 任意个转发件）时整组收口，不计 pair。
        impl = [p for p in v if not _is_thin_reexport(texts.get(p, ""))]
        if len(impl) <= 1:
            continue
        pairs[k] = impl
    diff = {k: v for k, v in pairs.items() if len({blobs[p] for p in v}) > 1}
    return {"pairs": pairs, "same": len(pairs) - len(diff), "diff": diff, "count": len(pairs)}


def _importers(root: Path, stem: str, fam: str = "") -> list:
    """谁在**裸名** import 这个词干（`from tools.weight import x` 不算：那是包路径）。

    用 `git grep -l` 一次查全树：逐文件 `git show` 在 1500 个 py 上是分钟级（实测卡死）。
    """
    try:
        out = run_capture(git_argv(str(root), "grep", "-l", "-E", rf"^(from|import)[ \t]+{re.escape(stem)}([ \t]|$)", "HEAD", "--", "*.py"), text=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    names = [n.split(":", 1)[1] for n in out.decode("utf-8", "replace").splitlines() if ":" in n]
    # 族内互引不算「还需要根件」：族文件自带引导，把族目录插在 sys.path 最前
    return [n for n in names
            if n.rsplit("/", 1)[-1] != stem + ".py" and not (fam and n.startswith(fam + "/"))]


def fixable(root: Path = HERE) -> list:
    """可安全删除的根重复件：族那份带「族目录引导」且根件无人裸名 import。"""
    blobs = _blobs(root)
    by = defaultdict(list)
    for name in blobs:
        base = name.rsplit("/", 1)[-1]
        if base == "__init__.py":
            continue
        by[base].append(name)
    out = []
    for base, paths in by.items():
        roots = [p for p in paths if "/" not in p]
        fams = [p for p in paths if "/" in p]
        if len(roots) != 1 or not fams:
            continue
        fam_src = run_capture(git_argv(str(root), "show", "HEAD:" + fams[0]),
                              text=False).stdout.decode("utf-8", "replace")
        if "族目录引导" not in fam_src:
            continue
        if _importers(root, base[:-3], fams[0].split("/")[0]):
            continue
        # 只看**盘上还在**的根件：survey 的口径是 HEAD，删掉但未提交时下一轮 --fix
        # 会把同一批「已经不存在」的件再报一遍（实测 r1..r4 恒「删了 13 个」，
        # 永不收敛 → 被误读成 fix 坏了）。删完提交，HEAD 才跟上。
        if not (root / roots[0]).exists():
            continue
        out.append((roots[0], fams[0]))
    return sorted(out)


def compare(base: dict, cur: dict) -> list:
    """→ 变差条目（空 = 通过）。只比计数：棘轮不需要知道是哪一对。"""
    worse = []
    if cur["count"] > base.get("count", 0):
        worse.append("同名模块对 %d → %d" % (base.get("count", 0), cur["count"]))
    if len(cur["diff"]) > base.get("diff", 0):
        worse.append("内容分叉对 %d → %d" % (base.get("diff", 0), len(cur["diff"])))
        for k in sorted(cur["diff"])[:6]:
            worse.append("  分叉 " + k + " ← " + " | ".join(cur["diff"][k]))
    return worse


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = HERE
    for i, a in enumerate(argv):
        if a == "--root" and i + 1 < len(argv):
            root = Path(argv[i + 1])
    cur = survey(root)
    payload = {"count": cur["count"], "same": cur["same"], "diff": len(cur["diff"]),
               "diff_names": sorted(cur["diff"])}
    if "--write" in argv:
        write_json(BASE, payload, indent=1, newline=True)
        print("基线已写：同名对 %d（分叉 %d）" % (cur["count"], len(cur["diff"])))
        return 0
    if "--fix" in argv:
        # 链式：A 的根件被 B 的根件 import，删掉 B 之后 A 才可删。跑到不动点为止。
        total, names = 0, set()
        for _ in range(6):
            plan = [(r, f) for r, f in fixable(root) if r not in names]
            if not plan:
                break
            for r, f in plan:
                (Path(root) / r).unlink(missing_ok=True)
                names.add(r)
                print("删 %-32s（族内真源 %s）" % (r, f))
            total += len(plan)
        print("删了 %d 个根重复件；记得 python3 dup_gate.py --write 后提交" % total)
        return 0
    if "--diff" in argv:
        for k in sorted(cur["diff"]):
            print("%-26s %s" % (k, " | ".join(cur["diff"][k])))
        print("分叉 %d / 同名对 %d" % (len(cur["diff"]), cur["count"]))
        return 0
    if "--check" in argv:
        if not BASE.is_file():
            print("没有基线，先 --write")
            return 1
        base = read_json(BASE)
        worse = compare(base, cur)
        for line in worse:
            print("  " + line)
        print("同名模块账：基线 %d 对（分叉 %d）/ 现算 %d 对（分叉 %d）→ %s"
              % (base.get("count", 0), base.get("diff", 0), cur["count"], len(cur["diff"]),
                 "变差" if worse else "未变差"))
        return 1 if worse else 0
    print("同名对 %d（内容相同 %d / 分叉 %d）" % (cur["count"], cur["same"], len(cur["diff"])))
    for k in sorted(cur["diff"])[:10]:
        print("  分叉 %-24s %s" % (k, " | ".join(cur["diff"][k])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
