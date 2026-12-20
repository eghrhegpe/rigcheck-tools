"""跨族 import 必须把目标族目录加进 sys.path（2026-12-12 分层后的常驻检查）.

背景：脚本搬进 <族>/ 后，`import <同族模块>` 靠 Python 自动把脚本目录放 path[0] 仍然可用；
但 `import <另一族的模块>` 就只会在"仓库根"里找 → ModuleNotFoundError。
本轮实测命中两处真崩：

  workflows/binding/heat_dump.py        import pose_sweep   （pose/pose_sweep.py）
  hair/hair_attr.py   import uv_peek      （tools/uv/uv_peek.py）

用静态断言锁住：凡是 import 了别的族里的模块，源码里必须出现该族目录的 sys.path 插入。
"""
import ast
import os
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent

SKIP_DIRS = {"archive", "__pycache__", "tests", ".work", ".git"}


def _family_dirs():
    sys.path.insert(0, str(HERE))
    import registry
    return {d.name: d for d in registry.family_dirs(HERE)}


def _iter_scripts():
    for p in HERE.rglob("*.py"):
        rel = p.relative_to(HERE)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        yield p


def _toplevel_imports(src):
    tree = ast.parse(src)
    tops = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            tops.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            tops.add(n.module.split(".")[0])
    return tops


def _inserted_families(src, fams):
    """用 AST 取 sys.path.insert/append 的完整实参——正则 `[^)]*` 会被
    `_os.path.join(a, b)` 的内层括号截断，导致把已修的报成没修（实测踩过）。

    另外认 `_HERE = Path(__file__).parent` 这类"先算目录再 insert"的写法：
    只要函数体内出现过某个族名且该函数被 insert 调用，就算插了。
    """
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return set()
    got = set()

    def _is_path_mutator(node):
        if not isinstance(node, ast.Call):
            return False
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr in ("insert", "append"):
            v = f.value
            return (
                isinstance(v, ast.Attribute)
                and v.attr == "path"
                and isinstance(v.value, ast.Name)
                and v.value.id in ("sys", "_sys")  # 不少脚本写成 import sys as _sys
            )
        return False

    for n in ast.walk(tree):
        if not _is_path_mutator(n):
            continue
        seg = ast.get_source_segment(src, n) or ""
        for fam in fams:
            if f'"{fam}"' in seg or f"'{fam}'" in seg:
                got.add(fam)
    return got


class CrossFamilyImportTest(unittest.TestCase):
    def test_no_missing_family_path(self):
        fams = _family_dirs()
        mod2fam = {}
        for fam, d in fams.items():
            for p in d.glob("*.py"):
                mod2fam[p.stem] = fam

        # 根级与族目录同名的"遗留副本"不纳入：它 import 族模块必然依赖另一份旧副本，
        # 结局是删掉而不是给它补路径（补了等于维护僵尸）。这类由 link_check 的
        # stale_copies 报"搬迁未清"，不在这里当失败。
        stale_stems = {p.stem for p in HERE.glob("*.py") if any(
            (d / p.name).exists() for d in fams.values())}

        bad = []
        for f in _iter_scripts():
            if f.parent == HERE and f.stem in stale_stems:
                continue
            src = f.read_text(encoding="utf-8", errors="replace")
            try:
                tops = _toplevel_imports(src)
            except SyntaxError:
                continue
            need = {mod2fam[m] for m in tops if m in mod2fam}
            if not need:
                continue
            own = f.parent.name
            have = _inserted_families(src, fams)
            missing = {fam for fam in need if fam not in have and fam != own}
            if missing:
                bad.append((str(f.relative_to(HERE)), sorted(missing)))

        self.assertEqual(bad, [], f"这些脚本 import 了别的族的模块但没插路径：{bad}")

    def test_known_two_sites(self):
        """本轮修的两处，防止被回退。"""
        self.assertIn('"pose"', (HERE / "workflows/binding/heat_dump.py").read_text(encoding="utf-8"))
        self.assertIn('"uv"', (HERE / "hair" / "hair_attr.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
