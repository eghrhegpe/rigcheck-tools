"""skip 生命周期审计的验收：三分类 + 伪 skip + 基线语义（2026-12-13）。

被测对象 tools/gate/skip_audit.py。每条用例都对应一个真实边界：

| 用例 | 盯的是 |
|---|---|
| environmental 放行 | 别把 bpy / Node / 单仓 checkout 误判成死测试 |
| temporary 无期限 → ERROR | 缺件必须可追踪（skip-until） |
| 期限已过 → WARNING | 超期要有人复查，不是硬红 |
| obsolete → ERROR | 依赖已永久消失，测试该删/迁/重写 |
| print+return → ERROR | 伪 skip 在报告里是"通过"，比 skip 更隐蔽 |
| 基线内不报 / 基线外必报 | 冻结只压存量，不放过新增 |
| **改文案不解除告警** | `# noqa` 式豁免不能靠改字符串绕过 |
"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.gate import skip_audit as S  # noqa: E402


def _tree(files: dict) -> Path:
    d = tempfile.mkdtemp()
    t = Path(d) / "tests"
    t.mkdir()
    for name, src in files.items():
        (t / name).write_text(src, encoding="utf-8")
    return Path(d)


HEAD = "import unittest\nclass T(unittest.TestCase):\n    def t(self):\n"


class Classify(unittest.TestCase):
    def test_environmental_reasons(self):
        for r in ("环境无 Node", "本机无 bpy", "工具仓不是 git 仓库",
                  "没有 outfits 元素", "单仓 checkout 没有技能包",
                  "requires real POSIX Flake8"):
            self.assertEqual(S.classify(r), "environmental", r)

    def test_temporary_reasons(self):
        for r in ("交付件不在盘", "缺真实件 x.glb", "账仓无 status.json",
                  "requires real POSIX Flake8 and still-missing fixture"):
            self.assertEqual(S.classify(r), "temporary", r)

    def test_obsolete_reasons(self):
        for r in ("parts 数据已迁走", "快照已清", "资产已删除"):
            self.assertEqual(S.classify(r), "obsolete", r)


class Verdicts(unittest.TestCase):
    def test_environmental_is_ok(self):
        root = _tree({"test_a.py": HEAD + '        self.skipTest("环境无 bpy")\n'})
        rows = S.scan(root)
        self.assertEqual([r["verdict"] for r in rows], ["ok"])

    def test_temporary_no_deadline_errors(self):
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")\n'})
        errors, _w = S.report(S.scan(root), {})
        self.assertEqual(len(errors), 1)
        self.assertIn("no-deadline", errors[0])

    def test_deadline_in_future_ok(self):
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")  # skip-until: 2099-01-01\n'})
        self.assertEqual([r["verdict"] for r in S.scan(root)], ["ok"])

    def test_deadline_passed_warns_not_errors(self):
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")  # skip-until: 2000-01-01\n'})
        errors, warns = S.report(S.scan(root), {})
        self.assertEqual(errors, [])
        self.assertEqual(len(warns), 1)

    def test_obsolete_errors(self):
        root = _tree({"test_a.py": HEAD + '        self.skipTest("parts 数据已迁走")\n'})
        errors, _ = S.report(S.scan(root), {})
        self.assertTrue(errors and "obsolete" in errors[0])

    def test_pseudo_skip_print_return(self):
        src = HEAD + '        print("[skip] 资产不在盘")\n        return\n'
        root = _tree({"test_a.py": src})
        rows = S.scan(root)
        self.assertEqual([r["verdict"] for r in rows], ["pseudo-skip"])
        errors, _ = S.report(rows, {})
        self.assertTrue(errors)


class CommandLine(unittest.TestCase):
    def test_check_option_audits_default_root_and_reports_real_debt(self):
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")\n'})
        out = io.StringIO()
        with patch.object(S, "HERE", root), contextlib.redirect_stdout(out):
            with patch("diagnostics.probes.provenance.report", return_value=0):
                self.assertEqual(S.main(["skip_audit.py", "--check"]), 1)
        self.assertIn("skip 总 1 处", out.getvalue())
        self.assertIn("no-deadline", out.getvalue())

    def test_missing_test_root_is_not_a_clean_scan(self):
        with tempfile.TemporaryDirectory() as td, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                S.main(["skip_audit.py", td])
            self.assertEqual(raised.exception.code, 2)


class Baseline(unittest.TestCase):
    def test_baseline_suppresses_existing_only(self):
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")\n'})
        rows = S.scan(root)
        base = S.freeze(rows, Path(tempfile.mkdtemp()) / "b.json")
        self.assertEqual(S.report(rows, base), ([], []))
        # 同一文件多塞一条同文案 → 只报新增那一条
        (root / "tests" / "test_a.py").write_text(
            HEAD + '        self.skipTest("交付件不在盘")\n        self.skipTest("交付件不在盘")\n',
            encoding="utf-8")
        errors, _ = S.report(S.scan(root), base)
        self.assertEqual(len(errors), 1)

    def test_rewording_does_not_clear_alert(self):
        """改 skip 文案不能让存量债"自动解除"——基线 key 含原因文本。"""
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")\n'})
        base = S.freeze(S.scan(root), Path(tempfile.mkdtemp()) / "b.json")
        (root / "tests" / "test_a.py").write_text(
            HEAD + '        self.skipTest("交付件暂时不在盘")\n', encoding="utf-8")
        errors, _ = S.report(S.scan(root), base)
        self.assertEqual(len(errors), 1, "改个说法就把债洗掉了")


if __name__ == "__main__":
    unittest.main()
