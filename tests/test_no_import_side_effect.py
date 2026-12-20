# -*- coding: utf-8 -*-
"""test_no_import_side_effect.py — 被 import 的模块，import 期不许干活（§三十一）。

判据（2026-12-12 普查口径）：只数**真 I/O / 子进程**（read/write/mkdir/glob/run…），
不数 `Path(__file__)`、`sys.path.insert` 这类自举——它们不产生外部可见状态。
首测：238 个被 import 的文件里 2 个违规（part_features 写文件、viewer_serve 读自身算 sha）。
"""
import ast
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
sys.path.insert(0, str(TOOL))
import registry

IO_CALLS = {
    "read_text", "read_bytes", "write_text", "write_bytes", "mkdir", "glob", "rglob", "open",
    "run", "Popen", "check_output", "load", "dump", "loads", "dumps", "iterdir", "listdir",
    "scandir", "unlink", "rename", "copy", "copyfile", "makedirs", "urlopen", "system", "popen",
}
# 允许：读自身算指纹（确定性、只读、不产生外部状态）；见 docs §三十一.4
ALLOW = {("viewer_serve.py", "open")}
# 目录化后模块分布到 anim/、tools/ 等族目录；只扫顶层会漏掉它们。
SKIP_DIRS = {".git", "__pycache__", "reports", "archive", "_archive", "baselines", "tests",
             ".work", "papers", "legacy", "docs", ".venv", "venv", "node_modules"}


def _top_level_exec(tree):
    out = []
    for n in tree.body:
        if isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
            continue
        if isinstance(n, ast.If) and "__main__" in ast.dump(n.test):
            continue
        out.append(n)
    return out


def offenders(root=TOOL):
    root = Path(root)
    # 先只 parse 顶层文件，再沿 import 懒加载被引用的族目录模块。
    # 全量 rglob+parse 实测 17s；懒加载约 2.5s，且覆盖目录化后真正被 import 的模块。
    by_stem = {}
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for name in names:
            if name.endswith(".py"):
                fp = Path(d, name)
                by_stem.setdefault(fp.stem, []).append(fp)
    queue = list(root.glob("*.py"))
    seen, trees, imported = set(), {}, set()
    while queue:
        p = queue.pop()
        if p in seen:
            continue
        seen.add(p)
        try:
            t = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError):
            continue
        trees[p] = t
        refs = set()
        for n in ast.walk(t):
            if isinstance(n, ast.Import):
                for al in n.names:
                    refs.update(al.name.split("."))
            elif isinstance(n, ast.ImportFrom):
                if n.module:
                    refs.update(n.module.split("."))
                for al in n.names:
                    refs.add(al.name)
        for name in refs:
            for cand in by_stem.get(name, ()):
                imported.add(name)
                if cand not in seen:
                    queue.append(cand)
    bad = []
    for p, t in trees.items():
        if p.stem not in imported:
            continue
        for n in _top_level_exec(t):
            for c in ast.walk(n):
                if isinstance(c, ast.Call):
                    f = c.func
                    nm = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
                    if nm in IO_CALLS:
                        bad.append((p.relative_to(root).as_posix(), n.lineno, nm))
                        break
    return [(f, l, nm) for f, l, nm in bad if (f, nm) not in ALLOW]


class NoImportSideEffect(unittest.TestCase):
    def test_no_io_at_import(self):
        bad = offenders()
        self.assertEqual(bad, [], f"import 期真 I/O：{bad}")

    def test_part_features_import_is_pure(self):
        """反例钉死：part_features 曾被 breadth_ab / weight_rebind import 就跑一遍导出。"""
        src = registry.find_script(TOOL, "part_features.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        io = [c for n in _top_level_exec(tree) for c in ast.walk(n) if isinstance(c, ast.Call)
              and (getattr(c.func, "attr", None) or getattr(c.func, "id", "")) in IO_CALLS]
        self.assertEqual(io, [], "part_features 模块级又有 I/O 了")
        self.assertIn("def main(", src)

    def test_metric_sees_a_planted_violation(self):
        """负控：临时树里造一个「被 import 且在 import 期写文件」的模块，判据必须抓到。"""
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "lib_ok.py").write_text("def f():\n    return 1\n", encoding="utf-8")
            (d / "lib_bad.py").write_text(
                "from pathlib import Path\nPath('x.txt').write_text('boom')\n\ndef g():\n    return 2\n",
                encoding="utf-8")
            (d / "user.py").write_text("import lib_bad\nimport lib_ok\n", encoding="utf-8")
            bad = offenders(d)
            self.assertEqual([b[0] for b in bad], ["lib_bad.py"])

    def test_nested_planted_violation_is_seen(self):
        """目录化后的子目录模块也必须被扫到：`from pkg import lib` 的坏导入不能漏。"""
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "pkg"
            d.mkdir()
            (d / "__init__.py").write_text("", encoding="utf-8")
            (d / "lib_bad2.py").write_text(
                "from pathlib import Path\nPath('y.txt').write_text('boom')\n"
                "def g():\n    return 2\n", encoding="utf-8")
            (Path(td) / "user.py").write_text("from pkg import lib_bad2\n", encoding="utf-8")
            bad = offenders(Path(td))
            self.assertEqual([b[0] for b in bad], ["pkg/lib_bad2.py"])


if __name__ == "__main__":
    unittest.main()
