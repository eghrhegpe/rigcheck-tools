# -*- coding: utf-8 -*-
"""test_doctor_readonly.py — 体检不许改账（R44 / 一棵树一本账）

**它钉什么**：
  ① `backup_manifest` 把「本机整区不在」（如公开 clone 没有 `.work/`）归为**缺区**，
     不计丢件、dry-run 不改盘；「目录在、件没了」仍是 `[丢件]` + rc=1；
  ② `cmd_status(..., write=False)` 不落 status.json，`write=True` 才写；
  ③ doctor 暴露 `--write`，且默认只读（help 文案写明）。

背景（2026-12-05 实测）：`doctor --public` 不是只读——第一跑把
`_rigcheck/reports/backup_manifest.sha256` 里 260 行 `.work/…` 指纹全删（本机没有
`.work`，它算成「丢件」后按盘面重写），同时 `status.json` 重排 10,833 行。
于是一棵树每体一次检就自己长出两处未提交改动，几台机器各生一本账——正是六仓分治
想消掉的旧病。首跑还会红一次（清单刚被它写），第二次才绿，等于体检自带一次假红。

跑法：`python _rigcheck/test_doctor_readonly.py`（或 `run.py selftest --only doctor_readonly`）
"""
import argparse
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PY = sys.executable
sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio, sha256_of   # noqa: E402
ensure_utf8_stdio()


def _manifest_line(root: Path, rel: str) -> str:
    return f"{sha256_of(str(root / rel), full=True)}  {rel}\n"


class TestBackupZone(unittest.TestCase):
    """缺区 vs 丢件：整区不在是「本机没这块」，不是「件丢了」。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "作品-甲").mkdir()
        (self.root / "作品-甲" / "模型.blend").write_bytes(b"BLEND-A")
        rep = self.root / "_rigcheck" / "reports"
        rep.mkdir(parents=True)
        self.man = rep / "backup_manifest.sha256"
        # 旧清单：一条在盘、一条在整区不存在的 .work 里
        self.man.write_text(
            _manifest_line(self.root, "作品-甲/模型.blend")
            + "0" * 64 + "  .work/石山/旧.blend\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, argv):
        import backup_manifest
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = backup_manifest.main(argv, root=str(self.root))
        return rc, buf.getvalue()

    def test_dry_run_缺区不写盘(self):
        before = self.man.read_bytes()
        rc, out = self._run(["--dry-run"])
        self.assertEqual(rc, 0, out)
        self.assertIn("[缺区] .work", out)
        self.assertNotIn("[丢件]", out)
        self.assertEqual(self.man.read_bytes(), before, "--dry-run 不许改盘")

    def test_重算后缺区不进清单(self):
        rc, out = self._run([])
        self.assertEqual(rc, 0, out)
        body = self.man.read_text(encoding="utf-8")
        self.assertNotIn(".work", body)
        self.assertEqual(len(body.strip().splitlines()), 1)

    def test_便携运行时自带模型不进资产备份(self):
        rel = ".rigcheck-runtime/blender-example/demo.blend"
        model = self.root / rel
        model.parent.mkdir(parents=True)
        model.write_bytes(b"third-party example")
        with self.man.open("a", encoding="utf-8") as f:
            f.write(_manifest_line(self.root, rel))
        rc, out = self._run([])
        self.assertEqual(rc, 0, out)
        self.assertIn(f"[规则排除] {rel}", out)
        body = self.man.read_text(encoding="utf-8")
        self.assertNotIn(rel, body)
        self.assertIn("作品-甲/模型.blend", body)

    def test_目录在件没了仍是丢件(self):
        (self.root / "作品-乙").mkdir()
        (self.root / "作品-乙" / "模型.blend").write_bytes(b"BLEND-B")
        with open(self.man, "a", encoding="utf-8") as f:
            f.write(_manifest_line(self.root, "作品-乙/模型.blend"))
        (self.root / "作品-乙" / "模型.blend").unlink()
        rc, out = self._run(["--dry-run"])
        self.assertEqual(rc, 1, out)
        self.assertIn("[丢件] 作品-乙/模型.blend", out)


class TestStatusWriteGate(unittest.TestCase):
    """status 的落盘要能被关掉：体检默认不写。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        d = self.root / "作品-丙"
        (d / "绑定成品").mkdir(parents=True)
        (d / "绑定成品" / "x.blend").write_bytes(b"BLEND")

    def tearDown(self):
        self._tmp.cleanup()

    def _status(self, write):
        import run
        prev = run.REPORTS
        run.REPORTS = self.root / "_rigcheck" / "reports"   # 别真写工具仓
        try:
            a = argparse.Namespace(path=str(self.root), layer="auto", binding_root="",
                                   json=None, verbose=False)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = run.cmd_status(a, json_out=None, write=write)
            return rc, buf.getvalue()
        finally:
            run.REPORTS = prev

    def test_默认不写(self):
        rc, out = self._status(False)
        self.assertFalse((self.root / "_rigcheck" / "reports" / "status.json").exists(), out)

    def test_write_True_才写(self):
        rc, out = self._status(True)
        self.assertTrue((self.root / "_rigcheck" / "reports" / "status.json").is_file(), out)


class TestDoctorContract(unittest.TestCase):
    """doctor 的默认语义要写在 --help 里，别只活在 docstring。"""

    def test_help_有_write_且写明默认只读(self):
        p = subprocess.run([PY, str(HERE / "run.py"), "doctor", "--help"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--write", p.stdout)
        self.assertIn("只读", p.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=1)
