"""Assetgate 只认本轮贴图审计；历史基线不被检查操作覆盖。"""
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import run as R  # noqa: E402
from tex import tex_audit as T  # noqa: E402


class TextureReceipt(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.assets = self.root / "rigcheck-assets"
        self.assets.mkdir()
        self.baseline = self.root / "reports" / "texture" / "textures.json"
        self.baseline.parent.mkdir(parents=True)
        self.writes = []
        self.snapshot = ""

    def receipt(self, codes=(), root=None, scope="full"):
        return {"rev": T.REV, "root": R.repo_rel(root or self.assets), "scope": scope,
                "assets": [{"asset": "A", "outfits": [{"outfit": "B", "red": [
                    {"code": c} for c in codes], "status": "RED" if codes else "OK"}]}],
                "summary": {"outfits": 1, "RED": int(bool(codes))}}

    def save_history(self, report):
        self.snapshot = json.dumps(report)
        self.baseline.write_text(self.snapshot, encoding="utf-8")

    def gate(self, rc, report=None):
        def invoke(argv, **_):
            if Path(argv[1]).name != "tex_audit.py":
                return subprocess.CompletedProcess(argv, 0, "", "")
            dest = Path(argv[argv.index("--json") + 1])
            self.writes.append(dest)
            if rc is None:
                raise subprocess.TimeoutExpired(argv, 900)
            if report is not None:
                dest.write_text(json.dumps(report) if isinstance(report, dict) else report, encoding="utf-8")
            return subprocess.CompletedProcess(argv, rc, "", "")
        buf = StringIO()
        with patch.object(R, "__file__", str(self.root / "run.py")), \
                patch.object(R, "run_capture", side_effect=invoke), redirect_stdout(buf):
            result = R.cmd_assetgate(SimpleNamespace(path=self.root))
        return result, buf.getvalue()

    def test_failed_or_missing_fresh_receipt_never_uses_history(self):
        self.save_history(self.receipt(["NO_TEXTURE"]))
        for code, report in ((2, None), (None, None), (-9, self.receipt()), (0, None), (0, "{"),
                             (0, {"assets": []}), (1, self.receipt())):
            with self.subTest(code=code, report=report):
                rc, msg = self.gate(code, report)
                self.assertEqual(rc, 1, msg)
                self.assertIn("未验证", msg)
                self.assertNotIn("Asset Gate: PASS", msg)
                self.assertEqual(self.baseline.read_text(encoding="utf-8"), self.snapshot)
        self.assertEqual(len(self.writes), len(set(self.writes)))
        self.assertNotIn(self.baseline, self.writes)

    def test_repeated_new_red_never_approves_itself(self):
        self.save_history(self.receipt(["NO_TEXTURE"]))
        for _ in range(2):
            rc, msg = self.gate(1, self.receipt(["NO_TEXTURE", "INCOMPLETE", "INCOMPLETE"]))
            self.assertEqual(rc, 1, msg)
            self.assertEqual(msg.count("A / B / INCOMPLETE"), 1)
            self.assertEqual(self.baseline.read_text(encoding="utf-8"), self.snapshot)

    def test_fresh_historical_reds_warn_without_blocking(self):
        self.save_history(self.receipt(["NO_TEXTURE"]))
        rc, msg = self.gate(1, self.receipt(["NO_TEXTURE"]))
        self.assertEqual(rc, 0, msg)
        self.assertIn("WARN texaudit: 既有红项 1 条", msg)
        self.assertEqual(self.baseline.read_text(encoding="utf-8"), self.snapshot)

    def test_report_provenance_cannot_waive_current_red(self):
        for historical in (self.receipt(["NO_TEXTURE"], root=self.root / "other" / "rigcheck-assets"),
                           self.receipt(["NO_TEXTURE"], scope="filtered")):
            self.save_history(historical)
            rc, msg = self.gate(1, self.receipt(["NO_TEXTURE"]))
            self.assertEqual(rc, 1, msg)
            self.assertIn("没有可用历史基线", msg)
            self.assertNotIn("新增红项", msg)
        rc, msg = self.gate(0, self.receipt(root=self.root / "other" / "rigcheck-assets"))
        self.assertEqual(rc, 1, msg)
        self.assertIn("未验证", msg)

    def test_clean_run_does_not_need_history(self):
        rc, msg = self.gate(0, self.receipt())
        self.assertEqual(rc, 0, msg)
        self.assertFalse(self.baseline.exists())

    def test_real_texaudit_second_run_cannot_admit_new_red(self):
        (self.assets / "A" / "B").mkdir(parents=True)
        initial = subprocess.run([sys.executable, str(HERE / R._script("tex_audit")), "--root", str(self.assets),
                                  "--quiet", "--json", str(self.baseline)], capture_output=True, timeout=15)
        self.assertEqual(initial.returncode, 1, initial.stderr)
        snapshot = self.baseline.read_bytes()
        self.assertEqual(json.loads(snapshot)["scope"], "full")
        capture = R.run_capture

        def launch(argv, **kw):
            if Path(argv[1]).name == "tex_audit.py":
                return capture([argv[0], str(HERE / R._script("tex_audit")), *argv[2:]], **kw)
            return subprocess.CompletedProcess(argv, 0, "", "")

        with patch.object(R, "__file__", str(self.root / "run.py")), patch.object(R, "run_capture", side_effect=launch):
            for outfit, expect in ((None, 0), ("C", 1), (None, 1)):
                if outfit:
                    (self.assets / "A" / outfit).mkdir()
                log = StringIO()
                with redirect_stdout(log):
                    self.assertEqual(R.cmd_assetgate(SimpleNamespace(path=self.root)), expect, log.getvalue())
                if expect:
                    self.assertIn("A / C / NO_TEXTURE", log.getvalue())
                self.assertEqual(self.baseline.read_bytes(), snapshot)


if __name__ == "__main__":
    unittest.main(verbosity=2)
