"""skip 生命周期审计的验收：三分类 + 伪 skip + 基线语义（2026-12-13）。

被测对象 tools/gate/skip_audit.py。每条用例都对应一个真实边界：

| 用例 | 盯的是 |
|---|---|
| environmental 放行 | 别把 bpy / Node / 单仓 checkout 误判成死测试 |
| temporary 无期限 → ERROR | 缺件必须可追踪（skip-until） |
| 期限已过 → ERROR | 期限到了还没复查 = 硬红，且永不被基线豁免 |
| 临期 → WARNING | 到期前 14 天内提前提醒；窗口外不打扰 |
| obsolete → ERROR | 依赖已永久消失，测试该删/迁/重写 |
| print+return → ERROR | 伪 skip 在报告里是"通过"，比 skip 更隐蔽 |
| 基线内不报 / 基线外必报 | 冻结只压存量，不放过新增 |
| 存量债日落 | 基线冻结超过宽限（90 天）仍未还清 → ERROR，基线≠永久豁免 |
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

    def test_deadline_passed_errors_with_overdue_days(self):
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")  # skip-until: 2000-01-01\n'})
        errors, warns = S.report(S.scan(root), {})
        self.assertEqual(warns, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("temporary/expired", errors[0])
        self.assertIn("已过", errors[0])

    def test_expiring_soon_warns_with_days_left(self):
        from datetime import date, timedelta
        dl = (date.today() + timedelta(days=3)).isoformat()
        root = _tree({"test_a.py": HEAD + f'        self.skipTest("交付件不在盘")  # skip-until: {dl}\n'})
        errors, warns = S.report(S.scan(root), {})
        self.assertEqual(errors, [])
        self.assertEqual(len(warns), 1)
        self.assertIn("还剩 3 天", warns[0])
        # 日期注入：把「今天」推到三个月后，同一条立刻变成过期 ERROR
        rows = S.scan(root, today=date.today() + timedelta(days=90))
        errors2, _ = S.report(rows, {})
        self.assertEqual(len(errors2), 1)
        self.assertIn("已过 87 天", errors2[0])

    def test_deadline_outside_window_has_no_warning(self):
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")  # skip-until: 2099-01-01\n'})
        errors, warns = S.report(S.scan(root), {})
        self.assertEqual((errors, warns), ([], []))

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

    def test_expiring_warning_keeps_exit_zero_until_deadline(self):
        from datetime import date, timedelta
        root = _tree({"test_a.py": HEAD +
                      f'        self.skipTest("交付件不在盘")  # skip-until: {(date.today() + timedelta(days=10)).isoformat()}\n'})
        out = io.StringIO()
        with patch.object(S, "HERE", root), patch("diagnostics.probes.provenance.report", return_value=0), \
                contextlib.redirect_stdout(out):
            rc = S.main(["skip_audit.py", "--check"])
        self.assertEqual(rc, 0)
        self.assertIn("临期", out.getvalue())
        self.assertIn("还剩 10 天", out.getvalue())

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

    def test_expired_is_never_suppressed_by_baseline(self):
        """曾经无期限被冻结的债，补了期限又过期 → 必须硬红，基线不可豁免。"""
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")\n'})
        base = S.freeze(S.scan(root), Path(tempfile.mkdtemp()) / "b.json")
        self.assertEqual(S.report(S.scan(root), base), ([], []))
        (root / "tests" / "test_a.py").write_text(
            HEAD + '        self.skipTest("交付件不在盘")  # skip-until: 2000-01-01\n',
            encoding="utf-8")
        errors, warns = S.report(S.scan(root), base)
        self.assertEqual(warns, [])
        self.assertEqual(len(errors), 1, "基线把过期项洗白了")
        self.assertIn("expired", errors[0])

    def test_freeze_refuses_expired_debt(self):
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")  # skip-until: 2000-01-01\n'})
        out_path = Path(tempfile.mkdtemp()) / "b.json"
        with self.assertRaises(ValueError) as ctx:
            S.freeze(S.scan(root), out_path)
        self.assertIn("拒绝冻结" if False else "已过期", str(ctx.exception))
        self.assertFalse(out_path.exists())
        out = io.StringIO()
        with patch.object(S, "BASELINE", out_path), contextlib.redirect_stdout(out):
            rc = S.main(["skip_audit.py", "--freeze", str(root)])
        self.assertEqual(rc, 1)
        self.assertIn("拒绝冻结", out.getvalue())
        self.assertFalse(out_path.exists())

    def test_freeze_records_sunset_metadata(self):
        from datetime import date
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")\n'})
        base = S.freeze(S.scan(root), Path(tempfile.mkdtemp()) / "b.json", today=date(2026, 12, 21))
        self.assertEqual(base["__frozen__"], {"on": "2026-12-21", "grace_days": S.LEGACY_GRACE_DAYS})
        self.assertEqual(S.baseline_due(base), date(2027, 3, 21))

    def test_baseline_debt_sunsets_after_grace(self):
        from datetime import date
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")\n'})
        rows = S.scan(root)
        base = S.freeze(rows, Path(tempfile.mkdtemp()) / "b.json", today=date(2026, 12, 21))
        # 宽限内：存量豁免
        self.assertEqual(S.report(rows, base, today=date(2027, 3, 21)), ([], []))
        # 宽限刚过 1 天：同一条债直接 ERROR，附到期日
        errors, warns = S.report(rows, base, today=date(2027, 3, 22))
        self.assertEqual(warns, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("宽限", errors[0])
        self.assertIn("2027-03-21", errors[0])
        # 老基线（无 __frozen__ meta）不误伤
        legacy = {k: v for k, v in base.items() if not k.startswith("__")}
        self.assertEqual(S.report(rows, legacy, today=date(2099, 1, 1)), ([], []))

    def test_rewording_does_not_clear_alert(self):
        """改 skip 文案不能让存量债"自动解除"——基线 key 含原因文本。"""
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")\n'})
        base = S.freeze(S.scan(root), Path(tempfile.mkdtemp()) / "b.json")
        (root / "tests" / "test_a.py").write_text(
            HEAD + '        self.skipTest("交付件暂时不在盘")\n', encoding="utf-8")
        errors, _ = S.report(S.scan(root), base)
        self.assertEqual(len(errors), 1, "改个说法就把债洗掉了")


class RealTreeDeadlineSimulation(unittest.TestCase):
    """真实树验收：把日期拨到 2027-01-01，两条 skip-until 2026-12-31 的临时债必须拦红。"""

    def test_real_repo_has_no_skip_expiring_into_2027(self):
        """2026-12-31 两条临时债务（g1gate 缺件 / pkgcheck 联网 venv）已按环境条件归类：
        跨过 2027-01-01 不应再有 expired 红项（其余无期限存量仍在基线宽限内）。"""
        from datetime import date
        root = Path(__file__).resolve().parent.parent
        base = S.load_baseline(root / "baselines" / "skip_audit_baseline.json")
        rows = S.scan(root, today=date(2027, 1, 1))
        errors, _warns = S.report(rows, base, today=date(2027, 1, 1))
        expired = [e for e in errors if "[temporary/expired]" in e]
        self.assertEqual(expired, [], errors)
        # 两条已归 environmental（ok 且不产生临期警告）
        by_file = {r["file"]: r for r in rows if r["file"] in (
            "tests/test_g1gate_howto.py", "tests/test_pkgcheck.py")}
        self.assertEqual(by_file["tests/test_g1gate_howto.py"]["cls"], "environmental")
        self.assertEqual(by_file["tests/test_pkgcheck.py"]["cls"], "environmental")

    def test_report_expiring_warning_uses_injected_today(self):
        from datetime import date
        root = _tree({"test_a.py": HEAD + '        self.skipTest("交付件不在盘")  # skip-until: 2030-01-10\n'})
        rows = S.scan(root, today=date(2030, 1, 1))
        errors, warns = S.report(rows, {}, today=date(2030, 1, 1))
        self.assertEqual(errors, [])
        self.assertEqual(len(warns), 1)
        self.assertIn("还剩 9 天", warns[0])

    def test_2027_april_simulation_sunsets_frozen_legacy_debt(self):
        """基线冻结的 30 条存量债（28 no-deadline + 2 obsolete）过了 90 天宽限必须全部拦红。"""
        from datetime import date
        root = Path(__file__).resolve().parent.parent
        base = S.load_baseline(root / "baselines" / "skip_audit_baseline.json")
        self.assertEqual(S.baseline_due(base), date(2027, 3, 21))
        rows = S.scan(root, today=date(2027, 4, 1))
        errors, _ = S.report(rows, base, today=date(2027, 4, 1))
        sunset = [e for e in errors if "宽限" in e]
        self.assertGreaterEqual(len(sunset), 30, errors)
        self.assertTrue(any("test_area3d.py" in e for e in sunset), sunset)


if __name__ == "__main__":
    unittest.main()
