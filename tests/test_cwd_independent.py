"""检查 tests/ 里"靠 cwd 找文件"的写法（2026-12-13，§31.26 的普遍性风险）。

为什么值得单测：`test_shot_contract` 从主仓根跑时，`Path("configs/shot_cluster.json")`
直接 FileNotFoundError；紧接着 `p = Path(n); if not p.exists(): continue` 全部为假，
循环整个跳过——测试报"通过"，实际一个文件都没查。**崩看得见，空转看不见**。
selftest 的 cwd 是主仓根，而多数人本地从 `_rigcheck` 跑，两边不一致时这种假绿只会在
selftest 里出现，最容易被当成"偶发"。

本判据只扫 `tests/`（生产代码里 `Path(".work/x")` 这类 CLI 默认输出目录是合理的）。
需要"故意用相对字符串"做被测输入时，在该行写 `# noqa: cwd-relative` 自证。
"""
import ast
import os
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parents[1]          # _rigcheck
TESTS = HERE / "tests"
NOQA = "cwd-relative"


def _is_absolute_or_fake(v: str) -> bool:
    """绝对路径（/ ~）、Windows 盘符（C:/ X:\\）、URL、以及纯文件名（无分隔符）都不算风险。"""
    if not v or v.startswith(("/", "~")):
        return True
    if len(v) > 1 and v[1] == ":" and v[0].isalpha():
        return True
    if "://" in v:
        return True
    return "/" not in v and "\\" not in v


def scan(root: Path = TESTS) -> list:
    hits = []
    for f in sorted(root.glob("*.py")):
        src = f.read_text(encoding="utf-8", errors="replace")
        lines = src.splitlines()
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):      # ast.walk 会吐 Module/Name 等非调用节点
                continue
            fn = getattr(node.func, "id", None)
            if fn not in ("Path", "open") or not node.args:
                continue
            a = node.args[0]
            if not (isinstance(a, ast.Constant) and isinstance(a.value, str)):
                continue
            v = a.value
            if _is_absolute_or_fake(v):
                continue
            ln = node.lineno
            if 0 < ln <= len(lines) and NOQA in lines[ln - 1]:
                continue
            hits.append((f.name, ln, fn, v))
    return hits


class CwdIndependent(unittest.TestCase):
    def test_no_relative_path_literals_in_tests(self):
        hits = scan()
        self.assertEqual(hits, [], "tests/ 里有靠 cwd 找文件的写法（从别的 cwd 跑会崩或静默空转）：\n"
                         + "\n".join(f"  {n}:{ln}  {fn}({v!r})" for n, ln, fn, v in hits)
                         + "\n改用 Path(__file__).resolve().parents[N] 定位；"
                           f"确实要相对输入时在该行写 `# noqa: {NOQA}`")

    def test_scan_actually_catches_a_bad_case(self):
        """尺子自证：造一个相对字面量必须被抓到，否则本判据其实是空转。"""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "zz_bad.py"
            p.write_text('from pathlib import Path\nX = Path("configs/x.json")\n', encoding="utf-8")
            hits = scan(Path(d))
        self.assertEqual(len(hits), 1, hits)
        self.assertEqual(hits[0][3], "configs/x.json")

    def test_noqa_line_is_respected(self):
        """自证机制也要自证：写了 noqa 的行不该报。"""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "zz_noqa.py"
            p.write_text('from pathlib import Path\nX = Path("reports/x")  # noqa: cwd-relative\n',
                         encoding="utf-8")
            self.assertEqual(scan(Path(d)), [])


if __name__ == "__main__":
    unittest.main()
